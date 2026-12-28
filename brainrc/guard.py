"""Declarative guard rules (#141): a pack's [[guard.deny]] and [[guard.ask]] in pack.toml, evaluated
by core's Claude Code guard hook, so a pack gets its nested-shell unwrapping without a hook of its own.

    [[guard.deny]]
    match = "acme-deploy prod"          # a command: its program, then these words in order
    reason = "deploys to production"

    [[guard.ask]]
    tool = "mcp__acme-jira__*transition*"   # or an MCP tool, as a glob
    reason = "moves an Acme ticket"
    scope = { remotes = ["github.com/acme/*"] }   # optional: in place of the pack's [scope]

    [[guard.deny]]
    path = "~/.acme/credentials"        # or a path, or a host: deny only, compiled to the sandbox
    reason = "holds the Acme deploy key"
    scope = {}                          # sandbox settings apply everywhere, so the rule must too

`apply` renders every enabled pack's command and tool rules, each with its scope, into
$BRAINRC_HOME/guard-rules.json, which overrides/claude/hooks/guard_outward.py reads on each Bash
and MCP call. Cursor's, OpenCode's, Codex's and Antigravity's guards run that hook too (E11, #116),
each passing where the command runs.

A pack (or you, in guard.local.toml) may also declare [[guard.allow]] with a `match` or `tool`
(E34, #410): a command or tool it covers runs with no prompt. A deny beats an ask beats an allow, and
no allow covers a built-in hard stop (force pushes, pushes to the default branch, reset --hard,
terraform apply, kubectl and helm writes, publishing, secret reads, ...): validate refuses an allow
that would match one, and the hook never lets one through whatever the rules say.

guard.local.toml in the settings home is yours and never committed: `[guard] mode` ("strict",
"balanced", the default, or "trusted") and `log` (true), plus your own [[guard.allow]], [[guard.ask]]
and [[guard.deny]] rules, unscoped unless a rule says otherwise. apply renders them with the packs'.
`[sandbox] protect_gate_files = true` is opt-in: apply then also denies reads of gate.key and writes
of gate.key, gate-used.json, guard-rules.json and guard.local.toml in Claude Code's sandbox. Off, the
sandbox lists stay as they were.

`path` and `host` rules (#322) aren't for the hook: apply compiles them into the OS sandbox settings
of each harness whose adapter has one (its `sandbox`, brainrc/adapters/), where no command can talk
its way around them. Claude Code's sandbox.filesystem.denyRead and denyWrite take the paths, sandbox.network.deniedDomains the hosts.
A sandbox has no notion of where a command runs and can't ask, so these rules are deny-only and apply
everywhere: a pack with a [scope] gives each one `scope = {}`.
"""
from __future__ import annotations

import fnmatch
import functools
import importlib.util
import json
import re
import shlex
from pathlib import Path

from . import adapters, config
from .config import ConfigError
from . import scope as pack_scope
from .sources import Source, parse_constraint

ACTIONS = ("deny", "ask", "allow")
MODES = ("strict", "balanced", "trusted")  # the hooks' guard_common.MODES
DEFAULT_MODE = "balanced"
LOCAL_FILE = "guard.local.toml"
LOCAL_PACK = "local"  # the name guard.local.toml's rules carry in guard-rules.json and the log
# Commands an allow must never match: each stands for a hard stop the hook asks about in every mode
# (docs/guardrails.md). An allow whose `match` would match one of these fails validate.
HARD_STOPS = (
    "git push --force origin main", "git push origin main", "git push --force-with-lease origin feature",
    "git push origin +feature", "git push origin :feature", "git push --delete origin feature",
    "git push --tags origin", "git reset --hard origin/main", "git clean -fdx", "terraform apply",
    "terraform destroy", "tofu apply", "terragrunt apply", "terraform state rm x", "kubectl delete pod x",
    "kubectl apply -f deploy.yaml", "helm upgrade x chart", "helm uninstall x", "argocd app sync x",
    "flux reconcile kustomization x", "aws s3 rm s3://x/y", "aws ec2 terminate-instances --instance-ids i-1",
    "aws secretsmanager get-secret-value --secret-id x", "npm publish", "cargo publish", "twine upload dist/x",
    "docker push acme/app", "gh release create v1", "gh secret set X", "gh repo delete acme/app",
    "gh api -X DELETE repos/acme/app", "gh pr merge 1", "gh issue comment 1 --body x", "migrate up",
    "psql -c DROP", "rm -rf build", "cat .env", "reboot",
)
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "eval", "xargs", "python", "python3",
                    "node", "perl", "ruby"})
KINDS = ("match", "tool", "path", "host")  # what a rule is about: exactly one per rule
SANDBOX_KINDS = ("path", "host")
# Core files under $BRAINRC_HOME that `[sandbox] protect_gate_files` compiles into the sandbox.
# Pack path rules still skip core (`is_core`); these names are the only core paths that join.
GATE_DENY_READ = ("gate.key",)
GATE_DENY_WRITE = ("gate.key", "gate-used.json", "guard-rules.json", LOCAL_FILE)
VERSION = 1
HOST = re.compile(r"^(\*\.)?[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*$")
# The commands the hook looks past to find the program (its WRAPPERS); tests/test_guard_rules.py
# keeps the two in step.
WRAPPERS = frozenset({"sudo", "doas", "env", "nice", "timeout", "time", "exec", "command", "nohup"})


def rules_file() -> Path:
    return config.settings_home() / "guard-rules.json"


def _table(meta: dict) -> dict:
    g = meta.get("guard")
    return g if isinstance(g, dict) else {}


def words(match: str) -> list[str]:
    """`acme-deploy "prod eu"` -> ['acme-deploy', 'prod eu'], as a shell would split it."""
    return shlex.split(match)


def check(meta: dict, where: str) -> list[str]:
    """Errors in a pack's [guard] the schema can't express: each rule needs exactly one of `match`
    and `tool`, a match the shell can split, and a tool glob that names an MCP tool."""
    errors = []
    for action in ACTIONS:
        rules = _table(meta).get(action)
        for i, rule in enumerate(rules if isinstance(rules, list) else []):
            at = f"{where}: guard.{action}[{i}]"
            if not isinstance(rule, dict):
                continue  # the schema reports it
            has = [k for k in KINDS if k in rule]
            if len(has) != 1:
                errors.append(f"{at}: set `match` (a command), `tool` (an MCP tool), `path` or `host`, "
                              "one of them")
                continue
            if "match" in rule:
                errors += _match_errors(rule["match"], at)
                if action == "allow" and not _match_errors(rule["match"], at):
                    errors += _allow_errors(words(rule["match"]), at)
            if "tool" in rule and not (isinstance(rule["tool"], str) and rule["tool"].startswith("mcp__")):
                errors.append(f"{at}: `tool` must be a string that starts with mcp__ (e.g. mcp__acme-jira__*delete*)")
            elif "tool" in rule and action == "allow":
                errors += _tool_allow_errors(rule["tool"], at)
            if has[0] in SANDBOX_KINDS:
                errors += _sandbox_errors(rule, has[0], action, meta, at)
            errors += pack_scope.check(rule.get("scope"), f"{at}")
    return errors


SAMPLES_API = (1, 4, 0)  # the pack API that added `samples` and `near_misses` (#425)


def sample_findings(meta: dict, where: str) -> tuple[list[str], list[str]]:
    """(errors, warnings) for each command and tool rule's `samples` (what it must match) and
    `near_misses` (what it must not), each one simple command or one tool name, read as the hook
    reads it. A sample the rule doesn't decide as stated fails. A rule
    without them fails in a pack that requires pack API 1.4 or later, and warns in older ones."""
    errors, warnings = [], []
    required = _min_api(meta.get("requires_api")) >= SAMPLES_API
    for action in ACTIONS:
        rules = _table(meta).get(action)
        for i, rule in enumerate(rules if isinstance(rules, list) else []):
            at = f"{where}: guard.{action}[{i}]"
            if not isinstance(rule, dict) or [k for k in KINDS if k in rule] not in (["match"], ["tool"]):
                continue  # check() reports it; path and host rules go to the sandbox, which has no samples
            if "match" in rule and _match_errors(rule["match"], at):
                continue
            samples, near = rule.get("samples"), rule.get("near_misses")
            if not samples or not near:
                missing = " and ".join(f"`{k}`" for k, v in (("samples", samples), ("near_misses", near)) if not v)
                text = (f"{at}: add {missing}: one or more commands or tools the rule must match, and one or "
                        "more it must not (docs/packs.md#guard-rules)")
                (errors if required else warnings).append(text)
            for key, want in (("samples", True), ("near_misses", False)):
                for sample in (got if isinstance(got := rule.get(key), list) else []):
                    if isinstance(sample, str) and _rule_matches(rule, action, sample) is not want:
                        verb = "doesn't match" if want else "matches"
                        errors.append(f"{at}: `{key}` holds `{sample}`, which the rule {verb}")
    return errors, warnings


def _min_api(text) -> tuple[int, ...]:
    """The lowest pack API version a `requires_api` pin accepts, or (0, 0, 0)."""
    try:
        clauses = parse_constraint(str(text)) if text is not None else []
    except ValueError:
        return (0, 0, 0)
    return max((v for op, v in clauses if op in (">=", ">", "==")), default=(0, 0, 0))


def _rule_matches(rule: dict, action: str, sample: str) -> bool:
    """Whether a rule matches a sample as the hook decides it: a deny or ask's words in order after
    the program, an allow's word for word, a tool rule's glob."""
    hook = _hook()
    if "tool" in rule:
        return isinstance(rule["tool"], str) and hook.tool_matches(sample, rule["tool"])
    try:
        rule_words, command = words(rule["match"]), shlex.split(sample)
    except ValueError:
        return False
    return (hook.allow_matches if action == "allow" else hook.rule_matches)(rule_words, command)


def _match_errors(match, at: str) -> list[str]:
    if not isinstance(match, str):
        return [f"{at}: `match` must be a string, the command as you'd type it (e.g. \"acme-deploy prod\")"]
    try:
        found = words(match)
    except ValueError as e:
        return [f"{at}: `match` can't be split like a shell command ({e})"]
    if not found:
        return [f"{at}: `match` names no command"]
    if "/" in found[0] or "\\" in found[0]:
        name = found[0].replace("\\", "/").rsplit("/", 1)[-1]
        return [f"{at}: `match` must name the program alone (`{name}`), not a path; it then matches the "
                "program run from any directory"]
    if found[0] in WRAPPERS:
        return [f"{at}: `match` starts with `{found[0]}`; leave it out, since the guard looks past it to "
                "the command it runs"]
    return []


def _matches(rule_words: list[str], command: list[str]) -> bool:
    """The hook's allow_matches for a command with no wrapper: word n of the rule (a glob) matches
    word n of the command, the program by name."""
    if not command or len(command) < len(rule_words):
        return False
    if not fnmatch.fnmatchcase(command[0], rule_words[0].rsplit("/", 1)[-1]):
        return False
    return all(fnmatch.fnmatchcase(tok, w) for tok, w in zip(command[1:], rule_words[1:], strict=False))


def hard_stop(rule_words: list[str]) -> str | None:
    """A hard stop an allow with these words would match, or None: one of HARD_STOPS, or what the
    hook itself calls a hard stop in the command the words spell (each glob read as one word)."""
    if (stop := next((c for c in HARD_STOPS if _matches(rule_words, shlex.split(c))), None)):
        return stop
    hook = _hook()
    spelled = [re.sub(r"[*?]|\[[^\]]*\]", "x", w) for w in rule_words]
    tries = [spelled] + ([spelled + ["merge", "1"]] if spelled[:2] == ["gh", "pr"] else [])
    for words in tries:
        command = shlex.join(words)
        for f in hook.findings(command, Path.cwd()):
            if f.tier == hook.HARD and f.rule != "git-push":  # a push's tier depends on the repo
                return command
    return None


@functools.lru_cache(maxsize=1)
def _hook():
    """Core's guard hook as a module, so validate reads a command the way the hook does."""
    path = config.REPO / "overrides" / "claude" / "hooks" / "guard_outward.py"
    spec = importlib.util.spec_from_file_location("brainrc_guard_outward_rules", path)
    assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _allow_errors(rule_words: list[str], at: str) -> list[str]:
    program = rule_words[0].rsplit("/", 1)[-1]
    if set(program) & set("*?[]"):
        return [f"{at}: an allow must name its program exactly, not `{program}`, a glob"]
    hook = _hook()
    if program in SHELLS or hook.runner(program):
        return [f"{at}: an allow can't name `{' '.join(rule_words[:2])}`, which runs whatever it's given"]
    words = [program, *rule_words[1:]]
    found = hook.hole(words, {i for i, w in enumerate(words) if hook._glob(w)},
                      tail_open=hook._name(program) not in hook.TARGET_RUNNERS)
    if found:
        kind, i = found
        said = " ".join(rule_words[:i])
        word = rule_words[i] if i < len(rule_words) else "anything"
        return [{
            "exec": f"{at}: an allow can't name `{' '.join(rule_words[:i + 1])}`, which runs whatever it's given",
            "option": f"{at}: an allow can't pass `{word}` before what `{said}` runs: brainrc can't tell "
                      "what that option does there, so name the command without it",
            "slot": f"{at}: an allow must name what `{said}` runs exactly, not `{word}`, which could run "
                    "any file or program",
            "install": f"{at}: an allow must name the packages `{' '.join(rule_words[:i + 1])}` installs, "
                       "not a glob or nothing: their install scripts run as you",
        }[kind]]
    if (stop := hard_stop(rule_words)):
        return [f"{at}: this allow would match `{stop}`, a hard stop the guard always asks about; "
                "name the command more narrowly"]
    return []


def _tool_allow_errors(tool, at: str) -> list[str]:
    hook = _hook()
    if not hook.one_server(str(tool)):
        return [f"{at}: an allow's `tool` must name one MCP server exactly (mcp__acme-jira__get*), "
                "not a glob over servers"]
    if not hook.read_glob(str(tool)):
        return [f"{at}: `{tool}` covers no tools: a tool glob covers only reads (mcp__acme__get_*), "
                "so name each write tool exactly"]
    return []


def _sandbox_errors(rule: dict, kind: str, action: str, meta: dict, at: str) -> list[str]:
    """A path or host rule: deny-only, everywhere, and a value a sandbox setting takes."""
    errors = []
    if action != "deny":
        errors.append(f"{at}: a `{kind}` rule goes under [[guard.deny]]: it compiles to the sandbox, "
                      "which can refuse but not ask")
    value = rule[kind]
    if kind == "path" and not (isinstance(value, str) and (value.startswith("~/") or value.startswith("/"))
                               and value.strip("/~")):
        errors.append(f"{at}: `path` must be a string that starts with ~/ or / (e.g. \"~/.acme/credentials\")")
    if kind == "host" and not (isinstance(value, str) and HOST.fullmatch(value)):
        errors.append(f"{at}: `host` must be a domain name, optionally starting with *. (e.g. \"*.acme.example\"), "
                      "with no scheme, port or path")
    own = rule.get("scope")
    effective = own if isinstance(own, dict) else pack_scope.of(meta)
    if not pack_scope.unscoped(effective):
        errors.append(f"{at}: a `{kind}` rule compiles to sandbox settings, which apply everywhere; give it "
                      "`scope = {}` to say so, since the pack's [scope] can't hold there")
    return errors


def rules(srcs: list[Source]) -> list[dict]:
    """Every enabled pack's guard rules, in pack then file order, each carrying the scope it runs
    under: its own `scope`, else the pack's [scope], else None (everywhere). A malformed rule is
    left out here; validate names it."""
    found = []
    for src in srcs:
        if src.is_core:
            continue
        default_scope = pack_scope.of(src.meta)
        for action in ACTIONS:
            entries = _table(src.meta).get(action)
            for rule in entries if isinstance(entries, list) else []:
                if not isinstance(rule, dict) or not isinstance(rule.get("reason"), str):
                    continue
                if any(k in rule for k in SANDBOX_KINDS):
                    continue  # compiled to the sandbox (sandbox()), not checked by the hook
                if not check({"guard": {action: [rule]}}, ""):
                    own = rule.get("scope")
                    found.append({
                        "pack": src.name,
                        "action": action,
                        "match": words(rule["match"]) if "match" in rule else None,
                        "tool": rule.get("tool"),
                        "reason": rule["reason"],
                        "scope": own if isinstance(own, dict) else default_scope,
                    })
    return found


def local_file() -> Path:
    return config.settings_home() / LOCAL_FILE


def local() -> dict | None:
    """guard.local.toml as {"mode", "log", "rules", "protect_gate_files"}, or None when there is
    none. Raises ConfigError, naming the file, for a value or rule that's wrong: a broken file
    must stop apply, not loosen."""
    path = local_file()
    data = config._read_toml(path)
    if not path.is_file():
        return None
    where = config.tilde(path)
    table = data.get("guard", {})
    box = data.get("sandbox", {})
    extra = set(data) - {"guard", "sandbox"}
    unknown_guard = set(table if isinstance(table, dict) else {}) - {"mode", "log", *ACTIONS}
    unknown = extra or unknown_guard
    errors = [f"{where}: unknown key `{k}`; it holds [guard] mode, log and rules" for k in sorted(unknown)]
    if not isinstance(table, dict):
        raise ConfigError(f"{where}: `guard` must be a table")
    if not isinstance(box, dict):
        raise ConfigError(f"{where}: `sandbox` must be a table")
    unknown_box = set(box) - {"protect_gate_files"}
    if not extra:
        errors += [f"{where}: unknown key `{k}`; [sandbox] holds protect_gate_files"
                   for k in sorted(unknown_box)]
    protect = box.get("protect_gate_files", False)
    if not isinstance(protect, bool):
        errors.append(f"{where}: sandbox.protect_gate_files must be true or false")
    mode = table.get("mode", DEFAULT_MODE)
    if mode not in MODES:
        errors.append(f"{where}: guard.mode must be one of {', '.join(MODES)}, not {mode!r}")
    if not isinstance(table.get("log", True), bool):
        errors.append(f"{where}: guard.log must be true or false")
    for action in ACTIONS:
        entries = table.get(action, [])
        if not isinstance(entries, list) or not all(isinstance(r, dict) and isinstance(r.get("reason"), str)
                                                     for r in entries):
            errors.append(f"{where}: each [[guard.{action}]] needs a `reason` string")
        elif any(k in r for r in entries for k in SANDBOX_KINDS):
            errors.append(f"{where}: guard.{action}: `path` and `host` rules belong in a pack")
    if not errors:
        errors = check({"guard": {a: table.get(a, []) for a in ACTIONS}}, where)
    if errors:
        raise ConfigError("\n".join(errors))
    found = [{"pack": LOCAL_PACK, "action": action, "match": words(r["match"]) if "match" in r else None,
              "tool": r.get("tool"), "reason": r["reason"], "scope": r.get("scope")}
             for action in ACTIONS for r in table.get(action, [])]
    return {"mode": mode, "log": table.get("log", True), "rules": found, "protect_gate_files": protect}


def protect_gate_files() -> bool:
    """True when guard.local.toml opts in to sandbox protection of core gate files."""
    mine = local()
    return bool(mine and mine["protect_gate_files"])


def _add_sandbox(out: dict[str, dict[str, list[str]]], targets: dict, kind: str, value: str) -> None:
    for section, key in targets.get(kind, []):
        found = out.setdefault(section, {}).setdefault(key, [])
        if value not in found:
            found.append(value)


def _core_gate_paths() -> tuple[list[str], list[str]]:
    home = config.settings_home()
    return ([config.tilde(home / name) for name in GATE_DENY_READ],
            [config.tilde(home / name) for name in GATE_DENY_WRITE])


def render(srcs: list[Source]) -> str | None:
    """guard-rules.json's text, or None when no enabled pack has a rule and there's no
    guard.local.toml (apply then removes it; the hooks' defaults are balanced mode, logging on).
    Raises ConfigError for a broken guard.local.toml."""
    mine = local()
    found = rules(srcs) + (mine["rules"] if mine else [])
    if not found and mine is None:
        return None
    return json.dumps({"version": VERSION, "generated_by": "brainrc apply from each pack's pack.toml and "
                       f"{LOCAL_FILE}", "mode": mine["mode"] if mine else DEFAULT_MODE,
                       "log": mine["log"] if mine else True, "rules": found}, indent=2) + "\n"


def sandbox(srcs: list[Source], harness: str) -> dict:
    """The sandbox lists every enabled pack's path and host rules compile to in harness's settings
    file: {"filesystem": {"denyRead": [...], ...}, "network": {...}}; {} when the harness has no
    sandbox or no pack has such a rule. A malformed rule is left out here; validate names it.
    When `[sandbox] protect_gate_files` is on, core gate files join those lists. Core is still
    skipped for every other rule (`is_core`)."""
    targets = adapters.get(harness).sandbox
    out: dict[str, dict[str, list[str]]] = {}
    for src in srcs if targets else []:
        if src.is_core:
            continue
        entries = _table(src.meta).get("deny")
        for rule in entries if isinstance(entries, list) else []:
            kind = next((k for k in SANDBOX_KINDS if isinstance(rule, dict) and k in rule), None)
            alone = {"guard": {"deny": [rule]}, "scope": src.meta.get("scope")}  # the pack's scope counts
            if kind is None or not isinstance(rule.get("reason"), str) or check(alone, ""):
                continue
            _add_sandbox(out, targets, kind, rule[kind])
    if targets and protect_gate_files():
        reads, writes = _core_gate_paths()
        for path in reads:
            for section, key in targets.get("path", []):
                if key == "denyRead":
                    found = out.setdefault(section, {}).setdefault(key, [])
                    if path not in found:
                        found.append(path)
        for path in writes:
            for section, key in targets.get("path", []):
                if key == "denyWrite":
                    found = out.setdefault(section, {}).setdefault(key, [])
                    if path not in found:
                        found.append(path)
    return out


MODE_NOTES = {
    "strict": "every outward step asks; no allows",
    "balanced": "tier 1 steps (an own-branch push, a draft PR) and your allows run with no prompt",
    "trusted": "balanced, plus tier 2 steps inside a Gatework run with a live gate approval",
}


def current_mode() -> tuple[str, str]:
    """(mode, where it comes from) as the hooks read it: guard-rules.json, else the default."""
    try:
        data = json.loads(rules_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_MODE, "the default"
    except (OSError, ValueError):
        return "strict", f"{config.tilde(rules_file())} can't be read, so the hooks fall back to strict"
    mode = data.get("mode") if isinstance(data, dict) else None
    return (mode, config.tilde(local_file()) if local_file().is_file() else "the default") \
        if mode in MODES else (DEFAULT_MODE, "the default")


def _set_mode_text(text: str, mode: str) -> str:
    """guard.local.toml's text with [guard] mode set, the rest kept as written."""
    lines = text.splitlines()
    table = None
    for i, line in enumerate(lines):
        head = line.strip()
        if head.startswith("["):
            table = head
        elif table == "[guard]" and re.match(r"\s*mode\s*=", line):
            lines[i] = f'mode = "{mode}"'
            return "\n".join(lines) + "\n"
    at = next((i for i, line in enumerate(lines) if line.strip() == "[guard]"), None)
    if at is None:
        return "\n".join(["[guard]", f'mode = "{mode}"', *([""] + lines if lines else [])]) + "\n"
    lines.insert(at + 1, f'mode = "{mode}"')
    return "\n".join(lines) + "\n"


def cmd_mode(mode: str | None) -> int:
    """`brainrc guard mode [MODE]`: print the guard's mode, or set it in guard.local.toml and
    guard-rules.json at once, so the hooks use it from their next call with no apply or reinstall."""
    if mode is None:
        now, source = current_mode()
        print(f"Guard mode: {now} ({source}): {MODE_NOTES[now]}.")
        return 0
    if mode not in MODES:
        print(f"ERROR guard mode must be one of {', '.join(MODES)}, not {mode!r}")
        return 1
    path, was = local_file(), current_mode()[0]
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_set_mode_text(old or "", mode), encoding="utf-8")
    try:
        mine = local()
    except ConfigError as e:
        path.write_text(old, encoding="utf-8") if old is not None else path.unlink()
        print(f"ERROR {e}\n\nNothing changed. Fix the file named, then re-run.")
        return 1
    try:
        data = json.loads(rules_file().read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else None
    except (OSError, ValueError):
        data = None
    if data is None:  # no packs' rules yet: the file apply would write from guard.local.toml alone
        data = {"version": VERSION, "generated_by": f"brainrc apply from each pack's pack.toml and {LOCAL_FILE}",
                "log": mine["log"], "rules": mine["rules"]}  # pyright: ignore[reportOptionalSubscript] - typed in #486
    data["mode"] = mode
    rules_file().write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Guard mode: {mode} (was {was}): {MODE_NOTES[mode]}. The hooks use it from their next call.")
    return 0
