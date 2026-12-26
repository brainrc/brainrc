"""Validator plugins (#172): checks and renders a pack ships as its own Python.

pack.toml `validator = "<file>.py"` names a module in the pack's root. It is the pack's code running
inside brainrc, so core loads it only for a default pack, for the pack `validate --pack` checks,
and for a pack whose packs.toml entry sets `run_validator = true`. Every name is optional:

  NAMESPACE          its table under any pack's [extensions] (default: the pack's name)
  LEGACY_KEYS        top-level [extensions] keys it still reads, with a warning until REMOVED_IN
  LEGACY_NAMESPACES  older table names it still reads, the same way
  check_extensions(table, where, skill_names, agent_names) -> errors in one pack's table
  warn_extensions(table, where) -> warnings for one pack's table (deprecated names, say)
  check(me, srcs)    -> errors across every source (validate); `me` is the plugin's own pack
  doctor(me)         -> [(FAIL | WARN, what is wrong, how to fix it)]
  render_extensions(tables) -> the text apply writes to $BRAINRC_HOME/extensions.md, from
                        [(pack name, its table)] for every other enabled pack
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from types import ModuleType

from . import scope
from .config import PROFILE_FILE, ConfigError, _layered, local_dir, machine_extensions, tilde
from .sources import Source, frontmatter, installed_items, item_name, items, skills

_LOADED: dict[tuple[str, int], ModuleType] = {}


def trusted(src: Source) -> bool:
    """A default pack (core's packs.toml names it), the pack `validate --pack` checks (no packs.toml
    key), or one the user opted in."""
    if src.default or not src.key:
        return True
    return bool(_layered("packs").get(src.key, {}).get("run_validator"))


def load(src: Source) -> ModuleType | None:
    """src's validator module, or None when it has none or isn't trusted."""
    name = src.meta.get("validator")
    if name is None or src.is_core or not trusted(src):
        return None
    path = (src.root / str(name)).resolve()
    if path.suffix != ".py" or not path.is_relative_to(src.root.resolve()) or not path.is_file():
        raise ConfigError(f"{src.name}:pack.toml: `validator` must name a .py file in the pack ({name})")
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _LOADED:
        module_name = "brainrc_validator_" + hashlib.sha256(str(path).encode()).hexdigest()[:12]
        spec = importlib.util.spec_from_file_location(module_name, path)
        assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
        module = importlib.util.module_from_spec(spec)
        dont_write, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # never write into a pack
        try:
            spec.loader.exec_module(module)
        except Exception as e:  # noqa: BLE001  (any error in a pack's code is the pack's)
            raise ConfigError(f"{src.name}:{name}: validator failed to load ({type(e).__name__}: {e})") from None
        finally:
            sys.dont_write_bytecode = dont_write
        _LOADED[key] = module
    return _LOADED[key]


def _call(me: Source, mod: ModuleType, fn: str, *args):
    """mod.fn(*args); an error in the pack's code becomes a ConfigError naming the pack."""
    try:
        return getattr(mod, fn)(*args)
    except Exception as e:  # noqa: BLE001
        raise ConfigError(f"{me.name}:{me.meta.get('validator')}: {fn} failed ({type(e).__name__}: {e})") from None


def validators(srcs: list[Source]) -> list[tuple[Source, ModuleType]]:
    return [(src, mod) for src in srcs if (mod := load(src))]


def namespace(me: Source, mod: ModuleType) -> str:
    return getattr(mod, "NAMESPACE", me.name)


def extensions(src: Source) -> dict:
    """src's [extensions], or {} when pack.toml's `extensions` isn't a table (validate reports it)."""
    ext = src.meta.get("extensions", {})
    return ext if isinstance(ext, dict) else {}


def table(src: Source, me: Source, mod: ModuleType) -> dict:
    """src's [extensions] for this plugin: legacy top-level keys, then older tables, then its own."""
    ext = extensions(src)
    found = {k: v for k, v in ext.items() if k in getattr(mod, "LEGACY_KEYS", ())}
    for ns in (*getattr(mod, "LEGACY_NAMESPACES", ()), namespace(me, mod)):
        if isinstance(ext.get(ns), dict):
            found.update(ext[ns])
    return found


def extension_errors(
    src: Source, plugins: list[tuple[Source, ModuleType]], skill_names: set[str], agent_names: set[str]
) -> list[str]:
    errors = []
    for me, mod in plugins:
        if hasattr(mod, "check_extensions") and (t := table(src, me, mod)):
            errors += _call(me, mod, "check_extensions", t, f"{src.name}:pack.toml", skill_names, agent_names)
    return errors


def extension_warnings(srcs: list[Source], plugins: list[tuple[Source, ModuleType]]) -> list[str]:
    """Old extension forms, tables no enabled pack reads, and validators core won't run."""
    owners = {namespace(me, mod): (me, mod) for me, mod in plugins}
    legacy = {k: (me, mod) for me, mod in plugins for k in getattr(mod, "LEGACY_KEYS", ())}
    old_ns = {ns: (me, mod) for me, mod in plugins for ns in getattr(mod, "LEGACY_NAMESPACES", ())}
    warnings = []
    for src in srcs:
        where = f"{src.name}:pack.toml"
        for key in extensions(src):
            if key in owners:
                continue
            if found := legacy.get(key) or old_ns.get(key):
                ns, until = namespace(*found), getattr(found[1], "REMOVED_IN", "a later release")
                old = f"[extensions] `{key}`" if key in legacy else f"[extensions.{key}]"
                warnings.append(f"{where}: {old} is deprecated; move it under [extensions.{ns}] (read until {until})")
            else:
                warnings.append(f"{where}: no enabled pack reads [extensions] `{key}`")
        warnings += [
            w
            for me, mod in plugins
            if hasattr(mod, "warn_extensions")
            for w in _call(me, mod, "warn_extensions", table(src, me, mod), where)
        ]
        if src.meta.get("validator") and not src.is_core and not trusted(src):
            warnings.append(
                f"{where}: ships a validator that brainrc doesn't run; set "
                f"`run_validator = true` for [{src.key}] in packs.local.toml if you trust it"
            )
    return warnings


def plugin_errors(srcs: list[Source], plugins: list[tuple[Source, ModuleType]]) -> list[str]:
    return [e for me, mod in plugins if hasattr(mod, "check") for e in _call(me, mod, "check", me, srcs)]


def plugin_findings(plugins: list[tuple[Source, ModuleType]]) -> list[tuple[str, str, str]]:
    return [f for me, mod in plugins if hasattr(mod, "doctor") for f in _call(me, mod, "doctor", me)]


def render_extensions(srcs: list[Source], here: scope.Context | None = None) -> str | None:
    """$BRAINRC_HOME/extensions.md from the first plugin that renders it, or None when none does.

    With `here`, only the packs whose [scope] applies there (`brainrc scope --extensions`): what a
    run in that directory should see. Without it (apply), every enabled pack, then a section that
    says where each scoped pack applies."""
    for me, mod in validators(srcs):
        if hasattr(mod, "render_extensions"):
            others = [s for s in srcs if not s.is_core and s is not me]
            if here is not None:
                others = [s for s in others if scope.applies(scope.of(s.meta), here)]
            text = _call(me, mod, "render_extensions", [(s.name, table(s, me, mod)) for s in others])
            if not isinstance(text, str):
                raise ConfigError(
                    f"{me.name}:{me.meta.get('validator')}: render_extensions returned "
                    f"{type(text).__name__}, not the text of extensions.md"
                )
            text += roles_section(others) + machine_section(me, mod)
            return text if here is not None else text + scope_section(others)
    return None


def machine_table(me: Source, mod: ModuleType) -> dict:
    """This machine's table for the plugin (#144): brainrc.local.toml's older namespaces it still
    reads, then its own, as table() reads a pack's."""
    ext, found = machine_extensions(), {}
    for ns in (*getattr(mod, "LEGACY_NAMESPACES", ()), namespace(me, mod)):
        found.update(ext.get(ns, {}))
    return found


def machine_section(me: Source, mod: ModuleType) -> str:
    """This machine's table from brainrc.local.toml, after every pack's."""
    own = machine_table(me, mod)
    if not own:
        return ""
    return (
        "\n".join(
            [
                "",
                "## This machine",
                "",
                f"From brainrc.local.toml's [extensions.{namespace(me, mod)}]: this machine's "
                "settings, which come after every pack's.",
                "",
                "```json",
                json.dumps(own, indent=2, sort_keys=True, default=str),
                "```",
            ]
        )
        + "\n"
    )


def machine_findings(srcs: list[Source]) -> tuple[list[str], list[str]]:
    """(errors, warnings) in brainrc.local.toml's [extensions]: each table is checked by the pack
    that owns its namespace, as a pack's is; an older namespace warns to move it, and a table no
    enabled pack reads warns."""
    ext = machine_extensions()
    if not ext:
        return [], []
    where = tilde(local_dir() / PROFILE_FILE)
    plugins = validators(srcs)
    owners = {namespace(me, mod): (me, mod) for me, mod in plugins}
    old_ns = {ns: (me, mod) for me, mod in plugins for ns in getattr(mod, "LEGACY_NAMESPACES", ())}
    skill_names = {p.name for s in srcs for p in skills(s)}
    agent_names = {f.stem for s in srcs for f in items(s, "agents")}
    errors, warnings = [], []
    for ns in ext:
        if ns in owners:
            continue
        if found := old_ns.get(ns):
            until = getattr(found[1], "REMOVED_IN", "a later release")
            warnings.append(
                f"{where}: [extensions.{ns}] is deprecated; move it under "
                f"[extensions.{namespace(*found)}] (read until {until})"
            )
        else:
            warnings.append(f"{where}: no enabled pack reads [extensions.{ns}]")
    for me, mod in plugins:
        if t := machine_table(me, mod):
            if hasattr(mod, "check_extensions"):
                errors += _call(me, mod, "check_extensions", t, where, skill_names, agent_names)
            if hasattr(mod, "warn_extensions"):
                warnings += _call(me, mod, "warn_extensions", t, where)
    return errors, warnings


def roles_section(srcs: list[Source]) -> str:
    """The agents other packs add (#143), each with the file that holds its instructions, so a
    harness that installs no agents can still run one as a role in the one-session fallback."""
    rows = []
    for src in srcs:
        for path in installed_items(src, "agents"):
            desc = " ".join(frontmatter(path).get("description", "").split())
            rows.append(f"- `{item_name(path)}` ({src.name}): {desc or 'no description'} File: `{path.resolve()}`")
    if not rows:
        return ""
    return (
        "\n".join(
            [
                "",
                "## Pack roles",
                "",
                "Agents that packs add. Each adds to Gatework's own roles and never replaces one. "
                "Where the harness doesn't install agents, read the role's instructions from its "
                "file.",
                "",
                *rows,
            ]
        )
        + "\n"
    )


def scope_section(srcs: list[Source]) -> str:
    """Where each scoped pack applies, for a reader of extensions.md that can't run `brainrc scope`."""
    scoped = [s for s in srcs if not scope.unscoped(scope.of(s.meta))]
    if not scoped:
        return ""
    lines = [
        "",
        "## Scope",
        "",
        "These packs apply only where their [scope] matches; elsewhere, skip their extensions "
        "above (their deliver checks, domains, intake context, ticket connector and pack "
        "roles). "
        "`brainrc scope --extensions` prints this file for the directory you're in.",
        "",
    ]
    lines += [f"- `{s.name}`: {scope.describe(scope.of(s.meta))}" for s in scoped]
    return "\n".join(lines) + "\n"
