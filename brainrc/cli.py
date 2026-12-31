"""brainrc: sync this repo's skills, agents, commands, rules, and hooks into AI harnesses.

Sources are this repo ("core", versioned by VERSION) plus any packs listed in packs.toml /
packs.local.toml, by `path` or by `git` URL (docs/packs.md). The commands and their options are
built in `_parser`; `brainrc --help` and `brainrc <command> --help` print them.
"""

from __future__ import annotations

import argparse
import errno
import os
import shutil
import sys
from pathlib import Path

from . import adapters, capabilities, config, copies, gate, guard, guardlog, risk
from .config import (
    ConfigError,
    check_config,
    home_extensions_file,
    legacy_extensions,
    legacy_instructions,
    rendered_instructions,
    settings_home,
    tilde,
)
from .sources import (
    check_packs,
    collisions,
    core_version,
    duplicate_packs,
    render_instructions,
    sources,
)
from .importers import FORMATS as IMPORT_FORMATS, cmd_import
from .importers.markdown import globs as import_globs
from .init import cmd_init
from .newpack import TICKETS, cmd_new_pack
from . import newitem
from .uninstall import cmd_uninstall, finish_purge
from .packs import adopt_record, describe, fetch_pack, git_packs, pinned, printable, to_fetch
from . import update as pin_update
from . import index as pack_index
from .plan import (
    edited_stale_copies,
    hooks_copy_current,
    invalid_fragments,
    link_target,
    obsolete_renders,
    old_root,
    plan,
    rendered_agents,
    stale_hooks_copy,
    stale_renders,
)
from .mcp import check_servers, mcp_change, mcp_plan, record_owned, write_mcp
from .settings import FileChanged, conflict_reason, read_current, read_owned, settings_change, settings_owned
from .settings import write_settings
from .settings import record_owned as record_settings_owned
from .plugin import cmd_plugin
from .plugins import machine_findings, render_extensions
from .scope import cmd_scope
from .release import cmd_release, cmd_release_notes
from .tokens import cmd_tokens
from .packeval import CMD_ENV as EVAL_CMD_ENV, cmd_eval
from .validate import cmd_validate, pack_errors
from .doctor import cmd_doctor
from .manifest import checked_manifest, updated_manifest, write_manifest
from .moved import move_warnings
from .migrate import cmd_migrate
from .project import MANIFEST as PROJECT_MANIFEST, find_project, sync as project_sync
from . import frozen as frozen_install
from . import check as drift
from . import lock
from . import permissions
from . import mcp_pins
from .audit import cmd_audit
from .audit_facts import cmd_audit_facts


CHANGED_HINT = "(changed during apply; close Claude Code and re-run)"
EDITED_HINT = "(a copy edited since apply wrote it; left alone)"


def cmd_sync(apply: bool, only: list[str] | None = None, repair: bool = False, yes: bool = False) -> int:
    """status (apply=False) or apply; apply holds the settings home's apply.lock while it runs.
    `only` limits links, settings and MCP merges to those harnesses; the rest are left as they are.
    `repair` relinks links into a moved checkout or an old package path (see Link.state).
    `yes` accepts permissions the packs add without asking (brainrc/permissions.py)."""
    if only:
        try:
            unknown = config.check_only(only)
        except ConfigError as e:  # a broken harnesses.toml: the same error and exit as without --only
            print(f"ERROR {e}")
            return 1
        if unknown:
            print(f"ERROR {unknown}")
            return 2
    with config.only_harnesses(only):
        return _locked_sync(apply, repair, yes)


def _locked_sync(apply: bool, repair: bool = False, yes: bool = False) -> int:
    return _locked(lambda: _both_scopes(True, repair, yes)) if apply else _both_scopes(False, repair)


def _both_scopes(apply: bool, repair: bool = False, yes: bool = False) -> int:
    """User scope, then the project in the current directory, if it has a brainrc.toml."""
    code = _sync(apply, repair, yes=yes)
    root = find_project()
    return max(code, project_sync(root, apply, yes=yes)) if root else code


def _locked(run) -> int:
    """run() while holding the settings home's apply.lock, so apply and uninstall never overlap."""
    lock = settings_home() / "apply.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a", encoding="utf-8") as f:
        if not _try_lock(f):
            print(f"ERROR another brainrc apply is running (lock: {tilde(lock)})")
            print("\nNothing written. Let it finish, then re-run.")
            return 1
        return run()


def _try_lock(f) -> bool:
    """Exclusive and non-blocking. The OS releases it when the file closes or the process dies."""
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _copy_hooks(overrides: Path, copy_root: Path) -> None:
    """Replace copy_root with every overrides/<harness>/hooks dir: build beside it, then swap."""
    if hooks_copy_current(overrides, copy_root):
        return
    tmp = copy_root.with_name(f".{copy_root.name}.brainrc-tmp-{os.getpid()}")
    old = copy_root.with_name(f".{copy_root.name}.brainrc-old-{os.getpid()}")
    for stale in (tmp, old):
        shutil.rmtree(stale, ignore_errors=True)
    for hooks in sorted(overrides.glob("*/hooks")):
        shutil.copytree(hooks, tmp / hooks.parent.name / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
    if copy_root.exists():
        copy_root.rename(old)
    tmp.rename(copy_root)
    shutil.rmtree(old, ignore_errors=True)


def _old_roots(srcs, roots: list[Path]) -> tuple[list[Path], list[Path]]:
    """apply --repair: (source roots apply recorded before, roots whose stale links may be pruned).

    A recorded root is trusted: links into it are repaired, and stale ones pruned. A root inferred
    from a broken link (an install from before the manifest) only adds pruning, and only when it no
    longer exists and isn't ~, / or one of ~'s ancestors, so a live link of the user's is never
    taken for brainrc's. The broken link itself is repaired as a moved item either way."""
    manifest, warnings = checked_manifest()
    for w in warnings:
        print(f"WARN {w}")
    trusted = [Path(r) for r in manifest["roots"] if Path(r) not in roots]
    prune = list(trusted)
    home = Path.home()
    for link in plan(srcs)[0]:
        if link.state(roots, trusted) == "repair" and (root := old_root(link_target(link.dest), link.source, roots)):
            if not os.path.lexists(root) and root != home and root not in home.parents:
                prune.append(root)
    return trusted, list(dict.fromkeys(prune))


def _sync(
    apply: bool,
    repair: bool = False,
    relock: bool = True,
    moved: frozenset[str] = frozenset(),
    yes: bool = False,
    wrote: list | None = None,
) -> int:
    """moved: git packs `update` just refetched, which keep the commit they are at; every other
    git pack is held at the commit brainrc.lock pins (#288). relock=False: install --frozen has
    already put every pack at its locked commit, and the lock is left as it is. wrote: a list that
    gets True once apply starts writing; a failure before that wrote nothing (`add` undoes then)."""
    try:
        for w in check_config():
            print(f"WARN {w}")
        packs = git_packs()
        locked = lock.read(lock.user_lock_path())
        pins = {key: None if key in moved or not relock else pinned(locked, key, cfg) for key, cfg, _ in packs}
        pending = [(key, cfg, root) for key, cfg, root in packs if to_fetch(cfg, root, pins[key])]
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    if apply:
        for _key, cfg, root in packs:
            adopt_record(cfg, root)
    for key, cfg, root in pending:
        print(describe(key, cfg, pins[key]))
        if apply:
            try:
                fetch_pack(key, cfg, root, pins[key])
            except ConfigError as e:
                print(f"ERROR {e}")
                gone = (
                    (
                        f" If they're right, the locked commit may be gone from the remote: "
                        f"`{config.command('update ' + key)}` moves the pin."
                    )
                    if pins[key]
                    else ""
                )
                print(
                    f"\nNothing written. Check the pack's `git` and `ref`, then re-run, or set "
                    f"`enabled = false` for [{key}] in packs.local.toml.{gone}"
                )
                return 1
    try:
        srcs = sources()
        roots = [s.root for s in sources(include_disabled=True)]
        agents = rendered_agents(srcs)
        for name, h in config.load_harnesses(include_disabled=True).items():
            adapters.settings_format(name, h)  # the settings merges below depend on it
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    clashes = duplicate_packs(srcs) + collisions(srcs)
    if clashes:
        for c in clashes:
            print(f"ERROR {c}")
        print("\nNothing written. Rename one of each pair, then re-run.")
        return 1
    try:
        incompatible, warnings = check_packs(srcs)
    except ConfigError as e:
        incompatible, warnings = [str(e)], []
    for w in warnings:
        print(f"WARN {w}")
    if incompatible:
        for e in incompatible:
            print(f"ERROR {e}")
        print("\nNothing written. Update the pack or core (see CHANGELOG.md), or disable the pack.")
        return 1
    try:
        bad_packs = pack_errors(srcs)
        machine_errors, machine_warnings = machine_findings(srcs)
        extensions = render_extensions(srcs)
        guard_rules = guard.render(srcs)
    except ConfigError as e:  # a pack's validator that won't load or run, or brainrc.local.toml
        print(f"ERROR {e}\n\nNothing written. Fix the file named, or disable the pack.")
        return 1
    for w in machine_warnings:
        print(f"WARN {w}")
    if machine_errors:
        for e in machine_errors:
            print(f"ERROR {e}")
        print("\nNothing written. Fix [extensions] in brainrc.local.toml, then re-run.")
        return 1
    if bad_packs:
        for _, errors in bad_packs:
            for e in errors:
                print(f"ERROR {e}")
        runs = ", ".join(f"`{config.command(f'validate --pack {tilde(src.root)}')}`" for src, _ in bad_packs)
        print(f"\nNothing written. Fix the pack ({runs} lists every problem), then re-run.")
        return 1
    bad_fragments = invalid_fragments(srcs)
    if bad_fragments:
        for e in bad_fragments:
            print(f"ERROR {e}")
        print("\nNothing written. Fix the JSON, then re-run.")
        return 1
    bad_servers = check_servers(srcs)
    if bad_servers:
        for e in bad_servers:
            print(f"ERROR {e}")
        print("\nNothing written. Fix mcp/servers.toml, then re-run.")
        return 1
    try:
        new_lock = lock.user_lock(srcs)
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    perms = permissions.diff(locked, new_lock.get("packs", {}))
    if locked is None:
        permissions.first(
            new_lock.get("packs", {}),
            "first lock: recorded as the baseline" if apply else "no brainrc.lock yet: apply records these",
        )
    permissions.report(perms)
    if apply and not relock and permissions.widens(perms):
        print(
            f"\nNothing written. The packs would widen permissions that {lock.NAME} doesn't record "
            f"(PERMS above), and install --frozen installs only what it records. Run "
            f"`{config.command('apply')}` to review and accept them."
        )
        return 1
    if apply and permissions.widens(perms) and not permissions.confirm(perms, yes, ""):
        return 1
    claude_mcp = [sync for sync in mcp_plan(srcs) if sync.harness == "claude"]  # none under --only codex
    if apply and claude_mcp:  # a note, not a change: status stays "Everything in sync."
        mcp_pins.prune(claude_mcp[0].servers)
        mcp_pins.report_unpinned(claude_mcp[0].servers)

    # Rendered files, not links: an edited rule changes the instructions file and no link.
    renders = stale_renders(srcs, extensions, agents, guard_rules)
    for path, exists in renders:
        print(
            f"{'UPDATE' if exists else 'CREATE':9} {'':9} {tilde(path)}"
            + ("  (a rule or pack changed, or the file was edited, since the last apply)" if exists else "")
        )
    obsolete = obsolete_renders(extensions, agents, guard_rules)
    for path in obsolete:
        print(f"{'PRUNE':9} {'':9} {tilde(path)}")
    if apply:
        if wrote is not None:
            wrote.append(True)
        rendered = rendered_instructions()
        rendered.parent.mkdir(parents=True, exist_ok=True)
        rendered.write_text(render_instructions(srcs), encoding="utf-8")
        if extensions is not None:
            home_extensions_file().write_text(extensions, encoding="utf-8")
        if guard_rules is not None:
            guard.rules_file().write_text(guard_rules, encoding="utf-8")
        for path, text in agents.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for old in obsolete:  # extensions.md and guard rules no enabled pack needs, copies of removed agents
            old.unlink()
        if not config.installed() and legacy_extensions().is_file():  # left behind by the move to packs/
            legacy_extensions().unlink()
            for d in legacy_extensions().parents[:3]:  # references/, spec-agent/, skills/, if now empty
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
        if not config.installed() and legacy_instructions().is_file():
            legacy_instructions().unlink()
            if not any(legacy_instructions().parent.iterdir()):
                legacy_instructions().parent.rmdir()

    old, prune = _old_roots(srcs, roots) if repair else (None, None)
    links, stale, merges = plan(srcs, old_roots=prune)
    conflicts, changed, changes, repairable, edited = (
        0,
        0,
        len(pending) + len(perms) + len(renders) + len(obsolete),
        0,
        0,
    )
    for link in links:
        state = link.state(roots, old)
        if state == "ok":
            continue
        print(
            f"{state.upper():9} {link.harness:9} {tilde(link.dest)}" + (f"  {EDITED_HINT}" if state == "edited" else "")
        )
        if state in ("conflict", "edited"):
            conflicts += 1
            edited += state == "edited"
            repairable += state == "conflict" and link.state(roots, []) == "repair"
            continue
        changes += 1
        if apply:
            if link.copy:
                _copy_hooks(*link.copy)
            link.dest.parent.mkdir(parents=True, exist_ok=True)
            copies.place(link.harness, link.dest, link.source, adapters.get(link.harness).copied_file)
    for p in stale:
        changes += 1
        print(f"{'PRUNE':9} {'':9} {tilde(p)}")
        if apply:
            copies.remove(p)
    for p in edited_stale_copies(links):
        conflicts += 1
        edited += 1
        print(f"{'EDITED':9} {'':9} {tilde(p)}  {EDITED_HINT}")
    if apply:
        copies.tidy(config.in_scope)
    copy = stale_hooks_copy(links) if config.harness_scope() is None else None
    if copy:
        changes += 1
        print(f"{'PRUNE':9} {'':9} {tilde(copy)}")
        if apply:
            shutil.rmtree(copy)
    for m in merges:
        before = read_current(m.dest)
        state, merged = settings_change(m)
        owned = settings_owned(m) if state != "conflict" else None
        if state == "ok":
            if apply and owned != read_owned(m.dest):
                record_settings_owned(
                    m.dest,
                    owned,  # pyright: ignore[reportArgumentType] - typed in #486
                )  # e.g. an entry the user took out by hand
            continue
        print(
            f"{state.upper():9} {m.harness:9} {tilde(m.dest)}"
            + (f"  ({conflict_reason(m)}, fix by hand)" if state == "conflict" else "  (hooks)")
        )
        if state == "conflict":
            conflicts += 1
            continue
        changes += 1
        if apply:
            try:
                write_settings(m.dest, merged, before)  # pyright: ignore[reportArgumentType] - typed in #486
            except FileChanged:
                changed += 1
                print(f"{'CHANGED':9} {m.harness:9} {tilde(m.dest)}  {CHANGED_HINT}")
            else:
                record_settings_owned(m.dest, owned)  # pyright: ignore[reportArgumentType] - typed in #486
    for s in mcp_plan(srcs):
        before = read_current(s.dest)
        state, text, clashing, owned = mcp_change(s)
        for name in clashing:
            conflicts += 1
            print(
                f"{'CONFLICT':9} {s.harness:9} {tilde(s.dest)}  (your own MCP server `{name}`; "
                "rename it or remove it to let brainrc manage it)"
            )
        if state == "invalid":
            conflicts += 1
            print(f"{'CONFLICT':9} {s.harness:9} {tilde(s.dest)}  (can't parse it, fix by hand)")
        elif state == "merge":
            changes += 1
            print(f"{'MERGE':9} {s.harness:9} {tilde(s.dest)}  (mcp)")
            if apply:
                try:
                    write_mcp(s, text, owned, before)  # pyright: ignore[reportArgumentType] - typed in #486
                except FileChanged:
                    changed += 1
                    print(f"{'CHANGED':9} {s.harness:9} {tilde(s.dest)}  {CHANGED_HINT}")
        elif apply:
            record_owned(s, owned)  # e.g. adopt entries that already match after lost state

    managed = {n: h for n, h in config.load_harnesses().items() if config.in_scope(n)}
    for w in move_warnings(managed):
        print(f"WARN {w}")
    lock_code = _user_lock(new_lock, apply and relock)
    if apply:
        write_manifest(updated_manifest(managed, [s.root for s in srcs], config.harness_scope()))
    missing = {n: home for n, home in config.missing_harnesses().items() if config.in_scope(n)}
    if missing:
        names = ", ".join(f"{n} ({tilde(home)})" for n, home in missing.items())
        print(
            f"Skipped, not installed: {names}. To manage one anyway, set `enabled = true` "
            "for it in harnesses.local.toml."
        )
    if not apply:
        now = guard.current_mode()
        print(f"Guard mode: {now[0]} ({now[1]}).")  # "balanced (the default)" too (#454)
    if not changes and not conflicts:
        print("Everything in sync.")
    elif not apply and changes:
        print("\nDry run. Run `apply` to write.")
    if conflicts - edited:
        print(
            f"\n{conflicts - edited} conflict(s): existing files not managed by this repo. "
            "Move them into the repo (or delete them), then re-run."
        )
        if repairable:
            print(
                f"{repairable} of them are broken links to where an item used to be (a moved checkout?): "
                f"`{config.command('apply --repair')}` relinks them."
            )
    if edited:
        print(
            f"\n{edited} cop{'y' if edited == 1 else 'ies'} edited since apply wrote {'it' if edited == 1 else 'them'}, "
            "so left alone. Move the change into its source (or delete the copy), then re-run."
        )
    if changed:
        print(
            f"\n{changed} file(s) changed while apply ran, so they were left alone. "
            f"Close Claude Code (it rewrites {tilde(config.claude_json())} while running), then re-run."
        )
    return 1 if conflicts or changed or lock_code else 0


def _user_lock(new: dict, apply: bool) -> int:
    """apply writes the user scope's brainrc.lock. Its git packs are already at the commits it
    pins, or at the ones `update` moved them to, so no commit moves here."""
    if apply:
        lock.write(lock.user_lock_path(), new)
    return 0


def cmd_install(frozen: bool, scope: str | None = None, force: bool = False, yes: bool = False) -> int:
    """install = apply. install --frozen installs exactly what the lock records (brainrc/frozen.py):
    the project's when the current directory has one (or --scope project), else the user scope's."""
    if not frozen:
        return cmd_sync(apply=True, yes=yes)
    root = find_project()
    scope = scope or ("project" if root else "user")
    if scope == "project" and root is None:
        print(f"ERROR no {PROJECT_MANIFEST} here or above, up to the repo root")
        return 2
    if scope == "project":
        return _locked(lambda: frozen_install.project(root, force))  # pyright: ignore[reportArgumentType] - typed in #486
    return _locked(lambda: frozen_install.user(lambda: _sync(True, relock=False)))


def cmd_check(scope: str | None = None) -> int:
    """Exit 1 when the project's files or the packs drifted from brainrc.lock (brainrc/check.py).
    No network and no writes, so CI can run it on a fresh checkout."""
    root = find_project()
    scope = scope or ("project" if root else "user")
    if scope == "project" and root is None:
        print(f"ERROR no {PROJECT_MANIFEST} here or above, up to the repo root")
        return 2
    return drift.project(root) if scope == "project" else drift.user()  # pyright: ignore[reportArgumentType] - typed in #486


def cmd_update(names: list[str] | None = None, yes: bool = False) -> int:
    """Move git packs (all, or the ones named) to what their `ref` resolves to now: refetch, show
    the commits and installed files that change, then apply and relock (brainrc/update.py)."""

    def run() -> int:  # under apply.lock, so an apply can't put a clone back between fetch and relock
        moved = pin_update.fetch(names or [])
        if isinstance(moved, int):
            return moved
        code = _update_sync(*moved, yes)
        if code:  # refused or failed: the harnesses link into the clones, so put them back
            pin_update.restore(*moved)
        return code

    return _locked(run)


def cmd_add(wanted: str, where: str | None = None, yes: bool = False, no_verify: bool = False) -> int:
    """Add a pack from the index (brainrc/index.py): fetch its tag into a staging clone, check it,
    check its signature by tier, validate it, show what moves if it is already installed, then write packs.local.toml and
    apply. A refused or failed apply puts packs.local.toml and the old clone back."""

    def run() -> int:
        try:
            entry = pack_index.find(pack_index.load(where), wanted)
            cfg = pack_index.current(entry)
            old, locked_entry = pack_index.old_pin(entry, cfg)
            print(pack_index.describe(entry))
            staged = pack_index.stage(entry)
            print(pack_index.check_signature(entry, staged, skip=no_verify))
        except ConfigError as e:
            print(f"ERROR {e}")
            print("\nNothing added.")
            return 1
        if cmd_validate(str(staged), key=entry.name):
            print(f"\nNothing added: {entry.name} at {printable(entry.tag)} doesn't validate (ERROR above).")
            return 1
        new = pack_index.head(pack_index.clone_root(entry.cfg(), staged)) or "?"
        same = cfg is not None and cfg.get("ref") == entry.tag and old == new
        if same and cfg.get("enabled", True) is not False:  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
            print(f"{'CURRENT':9} {entry.name:9} {printable(entry.tag)} at {new[:12]}, already added")
            return 0
        if cfg is not None and not same:
            pin_update.report(
                "user", entry.name, entry.cfg(), staged, old, locked_entry, lock.user_pack_files, repointed=old is None
            )
            if not _confirm_move(entry, yes):
                return 1
        try:
            target, aside, before = pack_index.install(entry, staged)
        except (ConfigError, OSError) as e:
            print(f"ERROR {e}")
            print("\nNothing added.")
            return 1
        wrote: list = []
        code = _sync(True, moved=frozenset({entry.name}), yes=yes, wrote=wrote)
        if code and not wrote:
            pack_index.undo(target, aside, before)
            return code
        pack_index.finish(aside)
        if code:  # apply wrote, then stopped (a conflict, say): the add stands, apply finishes it
            print(
                f"\n{entry.name} is in {tilde(pack_index.packs_file())} at {printable(entry.tag)}, but apply "
                f"stopped (above). Fix that, then run `{config.command('apply')}`."
            )
            return code
        print(f"{'ADDED':9} {entry.name:9} {printable(entry.tag)} at {new[:12]}, in {tilde(pack_index.packs_file())}")
        return 0

    return _locked(run)


def _confirm_move(entry, yes: bool) -> bool:
    if yes:
        return True
    question = f"Move {entry.name} to {printable(entry.tag)} (changes above)?"
    if not permissions.interactive():
        print(f"\nNothing written. {question} There is no terminal to ask in; re-run with --yes.")
        return False
    try:
        answer = input(f"\n{question} [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() in ("y", "yes"):
        return True
    print("Nothing written.")
    return False


def _update_sync(user: frozenset[str], proj: frozenset[str], yes: bool) -> int:
    code = _sync(True, moved=user, yes=yes)
    root = find_project()
    return max(code, project_sync(root, True, moved=proj, yes=yes)) if root else code


def refuse_unmigrated() -> int | None:
    """status, apply and update stop here, writing nothing, while an old home is unmigrated."""
    old = config.unmigrated_home()
    if not old:
        return None
    kind, path = old
    if kind == "env":
        print(
            f"ERROR AICFG_HOME is no longer read: set BRAINRC_HOME={config.tilde(config.new_home())} "
            "and run brainrc migrate"
        )
    else:
        print(
            f"ERROR {config.tilde(path)} is no longer read: run brainrc migrate "
            f"to move it to {config.tilde(config.new_home())}"
        )
    return 1


def entry() -> None:
    """The `brainrc` console script of an installed package."""
    sys.exit(main(sys.argv))


def main(argv: list[str]) -> int:
    """Run one command. A reader that stops early (`brainrc doctor | head`) ends it quietly."""
    try:
        code = _dispatch(argv)
        sys.stdout.flush()  # inside the try: a closed pipe fails here, not at interpreter exit
        return code
    except OSError as e:
        # A closed pipe: BrokenPipeError, or EINVAL from Windows' flush.
        if not isinstance(e, BrokenPipeError) and e.errno != errno.EINVAL:
            raise
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # so the final flush can't fail
        return 0


SUMMARY = "Sync skills, agents, commands, rules, hooks and MCP servers into AI coding harnesses."

EPILOG = """\
Sources: this repo ("core") plus the packs in packs.toml / packs.local.toml (docs/packs.md).
Safety: brainrc never overwrites a file or a link it doesn't manage. Those are reported as
CONFLICT and left alone; settings and MCP files are merged and backed up first."""


class _Formatter(argparse.RawDescriptionHelpFormatter):
    """Keeps the epilog's line breaks, and leaves hidden commands out of the command list."""

    def _format_action(self, action):
        if isinstance(action, argparse._SubParsersAction):
            action._choices_actions = [a for a in action._choices_actions if a.help != argparse.SUPPRESS]
        return super()._format_action(action)


def _harness_list(value: str) -> list[str]:
    return [n.strip() for n in value.split(",") if n.strip()]


def _parser() -> argparse.ArgumentParser:
    prog = config.command("").strip()
    parser = argparse.ArgumentParser(prog=prog, description=SUMMARY, epilog=EPILOG, formatter_class=_Formatter)
    parser.add_argument("--version", action="store_true", help="print `brainrc <VERSION>` and exit")
    sub = parser.add_subparsers(dest="cmd", metavar="<command>", title="commands")

    def add(name: str, help: str, description: str | None = None, hidden: bool = False):
        return sub.add_parser(name, help=argparse.SUPPRESS if hidden else help, description=description or help)

    p = add(
        "init",
        "first run: pick the harnesses to manage, and adopt their existing instruction files",
        "Ask which installed harnesses brainrc should manage and write the answer to "
        "harnesses.local.toml. A harness instructions file you wrote (~/.claude/CLAUDE.md, "
        "~/.codex/AGENTS.md, ...) would be a CONFLICT for apply, so init copies its text into "
        "rules/adopted-<harness>.local.md, which every harness loads, and moves the original "
        "aside as <file>.bak-brainrc-<time>. It offers to import the CLAUDE.md, AGENTS.md, Cursor "
        "and Copilot files in the folder it runs from into a pack, asks for a starter profile, "
        "and shows the file, hook and token counts before it writes. It doesn't run apply.",
    )
    p.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="ask nothing: manage every installed harness and adopt every instruction file",
    )
    p.add_argument(
        "--harness",
        action="append",
        type=_harness_list,
        metavar="HARNESS",
        help="manage exactly these harnesses (repeat it, or separate names with commas); asks nothing",
    )
    p.add_argument("--no-adopt", action="store_true", help="leave instruction files where they are")
    which = p.add_mutually_exclusive_group()
    which.add_argument(
        "--profile",
        choices=("minimal", "recommended", "full"),
        help="what this machine installs, in brainrc.local.toml: minimal is rules only, "
        "recommended adds skills, agents, commands and hooks, full adds MCP servers",
    )
    which.add_argument(
        "--starter",
        choices=("minimal", "app", "infra"),
        help="a starter profile instead (init asks when it asks questions): minimal is "
        "rules only; app is recommended without the infrastructure domain skills; infra "
        "is full",
    )
    p.add_argument(
        "--import",
        dest="import_files",
        action="store_true",
        help="import the CLAUDE.md, AGENTS.md, Cursor, Copilot and Windsurf files and the Claude "
        "Code plugin in this folder into the pack `imported` without asking (init asks when it "
        "asks questions)",
    )
    p.add_argument("--dry-run", action="store_true", help="print what init would do, write nothing")
    p = add(
        "import",
        "turn CLAUDE.md, AGENTS.md and other tools' instruction files into a pack",
        "Read instruction files other tools load and write them as a pack: one rule per "
        "section, in order, each with a comment naming the file and lines it came from. A "
        "folder means the files in it brainrc can read. The pack goes to "
        "$BRAINRC_HOME/imported/<name> unless --to names a folder, and is checked as "
        "`validate --pack` would. A Claude Code plugin's skills, agents, commands, hooks and MCP "
        "servers move over with the pack's prefix. --enable adds it to packs.local.toml.",
    )
    p.add_argument("paths", nargs="+", metavar="PATH", help="files or folders to import, in order")
    p.add_argument("--to", metavar="DIR", help="where to write the pack (default: $BRAINRC_HOME/imported/<name>)")
    p.add_argument("--name", default="imported", help="the pack's name (default: imported)")
    p.add_argument(
        "--prefix", default="", help="the prefix for its skills, agents, commands and MCP servers (default: <name>-)"
    )
    p.add_argument(
        "--format", dest="fmt", choices=sorted(IMPORT_FORMATS), help="read every PATH as this format, whatever its name"
    )
    p.add_argument("--force", action="store_true", help="replace the folder if it already has files")
    p.add_argument("--enable", action="store_true", help="add the pack to packs.local.toml")
    p.add_argument("--dry-run", action="store_true", help="print the files it would write, write nothing")
    p = add(
        "new",
        "start a new pack, or a skill, agent, rule or command in one",
        "Write a new pack, "
        "or a new item in the pack you are in, from brainrc's templates. Run `new <kind> --help` "
        "for its options.",
    )
    kinds = p.add_subparsers(dest="kind", metavar="<kind>", title="kinds", required=True)
    p = kinds.add_parser(
        "pack",
        help="write a new pack that validates on its first run",
        description="Write a new pack: pack.toml, a README, an AGENTS.md for whoever edits it, "
        "a first rule, a facts skill, tripwires, tests, a CI workflow, a pre-commit config "
        "and a .gitignore. It asks for the name, prefix, harnesses and ticket system when "
        "stdin is a terminal and they aren't given, then checks the pack as "
        "`validate --pack` would.",
    )
    p.add_argument("name", nargs="?", metavar="NAME", help="the pack's name")
    p.add_argument("--to", metavar="DIR", help="where to write it (default: ./<name>)")
    p.add_argument("--prefix", default="", help="the prefix for its items (default: <name>-, or <owner>- with --id)")
    p.add_argument(
        "--id", dest="pack_id", default="", metavar="OWNER/PACK", help="the <owner>/<pack> ID it is published under"
    )
    p.add_argument("--description", default="", help="one line on what the pack is for")
    p.add_argument(
        "--harness",
        action="append",
        type=_harness_list,
        metavar="HARNESS",
        help="the harnesses you'll edit it with: claude adds a CLAUDE.md, gemini a GEMINI.md, "
        "each pointing at AGENTS.md (default: every enabled harness)",
    )
    p.add_argument(
        "--ticket", choices=list(TICKETS), help="the ticket system Gatework uses for its refs (default: none)"
    )
    p.add_argument(
        "--refs",
        type=_harness_list,
        metavar="REF,...",
        help="the ticket refs it handles, e.g. ACME-* (default: from the ticket system)",
    )
    p.add_argument("--host", default="", help="with --ticket jira: the Jira site, e.g. acme.atlassian.net")
    p.add_argument("--yes", "-y", action="store_true", help="ask nothing: take the defaults")
    p.add_argument("--force", action="store_true", help="replace an earlier pack in that folder; its .git stays")
    p.add_argument("--enable", action="store_true", help="add the pack to packs.local.toml")
    p.add_argument("--dry-run", action="store_true", help="print the files it would write, write nothing")
    item_help = {
        "skill": (
            "write skills/<prefix><name>/SKILL.md; --domain makes it a domain skill with a Domains row",
            "Write a skill in this pack: skills/<prefix><name>/SKILL.md with its name and description. "
            "--domain GLOB,... makes it a domain skill, with Validate (offline), Conventions, Review "
            "checklist and Never without approval sections, and adds a [[extensions.gatework.domains]] "
            "row for those files to pack.toml.",
        ),
        "agent": (
            "write agents/<prefix><name>.md with least-privilege tools and a handoff section",
            "Write an agent in this pack: agents/<prefix><name>.md with its name, description, tools "
            f"(default: {newitem.AGENT_TOOLS}, read only) and model (default {newitem.AGENT_MODEL}), "
            "and the handoff block it ends with.",
        ),
        "rule": (
            "write rules/NN-<name>.md after the pack's last rule, and report its token cost",
            "Write a rule in this pack: rules/NN-<name>.md, numbered after its last rule, with the "
            "frontmatter core's rules carry. Then report what the pack loads in every session "
            "against its max_always_tokens budget.",
        ),
        "command": (
            "write commands/<prefix><name>.md, or with --as-skill a user-invoked skill",
            "Write a command in this pack: commands/<prefix><name>.md with its description and "
            "$ARGUMENTS. Codex skips commands that use $ARGUMENTS, so when it manages Codex it "
            "offers the user-invoked skill form (--as-skill) instead.",
        ),
    }
    for kind, (short, long) in item_help.items():
        p = kinds.add_parser(
            kind,
            help=short,
            description=long + " Run inside the pack, or name it with "
            "--pack; the item is checked as `validate --pack` does.",
        )
        p.add_argument(
            "name",
            nargs="?",
            metavar="NAME",
            help=f"the {kind}'s name" + ("" if kind == "rule" else "; the pack's prefix is added when it's missing"),
        )
        p.add_argument(
            "--pack", metavar="DIR", help="the pack (default: the nearest folder from here up with a pack.toml)"
        )
        if kind != "rule":
            p.add_argument("--description", default="", help="what it does and when to use it")
        if kind == "skill":
            p.add_argument(
                "--domain",
                type=import_globs,
                metavar="GLOB,...",
                help="the files it is for, e.g. '*.proto,buf.yaml': a domain skill with a Domains row",
            )
        if kind == "agent":
            p.add_argument("--tools", help=f"its tools, comma-separated (default: {newitem.AGENT_TOOLS})")
            p.add_argument(
                "--model", help=f"haiku, sonnet, opus, inherit or a full ID (default: {newitem.AGENT_MODEL})"
            )
        if kind == "command":
            form = p.add_mutually_exclusive_group()
            form.add_argument(
                "--as-skill",
                dest="as_skill",
                action="store_const",
                const=True,
                help="write a user-invoked skill (disable-model-invocation: true), which Codex runs too",
            )
            form.add_argument(
                "--as-command",
                dest="as_skill",
                action="store_const",
                const=False,
                help="write commands/<prefix><name>.md without asking",
            )
            p.add_argument("--argument-hint", default="", help="what to type after the command, shown in the picker")
        p.add_argument("--yes", "-y", action="store_true", help="ask nothing: take the defaults")
        if kind != "rule":  # a rule is numbered after the last one, so it never replaces one
            p.add_argument("--force", action="store_true", help=f"replace a {kind} of that name")
        p.add_argument("--dry-run", action="store_true", help="print the files it would write, write nothing")
    repair_help = (
        "also relink broken links to where an item used to be: after moving the checkout, "
        "or a package upgrade to a new Python"
    )
    only_help = "only these harnesses (repeat it, or separate names with commas); the others are left as they are"
    yes_help = (
        "accept the hooks, MCP servers, tool grants and network domains the packs add "
        "(status lists them as PERMS +); without it apply asks, and refuses where it can't ask"
    )
    p = add("status", "show what apply would change (the default command; writes nothing)")
    p.add_argument("--only", action="append", type=_harness_list, metavar="HARNESS", help=only_help)
    p.add_argument("--repair", action="store_true", help=repair_help)
    p = add(
        "apply",
        "render rules and pack extensions, link items, merge settings and MCP servers",
        "Render rules and pack extensions to the settings home ($BRAINRC_HOME, default "
        "~/.config/brainrc), create or refresh the links in each harness, and merge hooks and "
        "MCP servers (mcp/servers.toml) into its settings files.",
    )
    p.add_argument("--only", action="append", type=_harness_list, metavar="HARNESS", help=only_help)
    p.add_argument("--repair", action="store_true", help=repair_help)
    p.add_argument("--yes", "-y", action="store_true", help=yes_help)
    p = add(
        "update",
        "move git packs to what their `ref` points at now, show what changes, then apply",
        "Refetch git packs (every one, or the ones named) at their `ref`, print the commits and "
        "installed files that change between the commit brainrc.lock pins and the new one, then "
        "apply and relock. apply and install keep each git pack at its locked commit, so this is "
        "the one way a pin moves, apart from editing `git` or `ref`. In a repo with brainrc.toml "
        "the project's packs of that name move too.",
    )
    p.add_argument("packs", nargs="*", metavar="PACK", help="the packs to move (default: every git pack)")
    p.add_argument("--yes", "-y", action="store_true", help=yes_help)
    index_help = (
        f"the index: a git URL, a folder or a packs.json file (default: ${pack_index.ENV}, "
        f"else {pack_index.DEFAULT_INDEX})"
    )
    p = add(
        "search",
        "list the packs in the pack index, or the ones matching words",
        "Read packs.json from the pack index and list each pack's name, tag and description, "
        "and why one can't be added (the pack API it needs). Words match name, id and "
        "description, all of them, ignoring case.",
    )
    p.add_argument("words", nargs="*", metavar="WORD", help="words every listed pack matches")
    p.add_argument("--index", metavar="WHERE", help=index_help)
    p = add(
        "add",
        "add a pack from the pack index at its tag, validated before it is linked",
        "Fetch the pack's tag from the pack index into a staging clone, check the commit the "
        "index records and the pack API the pack needs, check an official or verified pack's "
        "Sigstore signature with cosign (a community pack gets a warning), validate it as "
        "`validate --pack` does (its tests don't run), and show the commits and files that change "
        "when the pack is already installed. Then write [<name>] git, ref (the tag) and subdir "
        "to packs.local.toml and apply, which links it and records its commit in brainrc.lock. "
        "An apply that stops before writing puts both back.",
    )
    p.add_argument("pack", metavar="PACK", help="the pack's name or id in the index")
    p.add_argument("--index", metavar="WHERE", help=index_help)
    p.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="move an installed pack without asking, and accept the permissions it adds",
    )
    p.add_argument(
        "--no-verify",
        action="store_true",
        help="add an official or verified pack whose signature can't be checked (no cosign, "
        "or no bundle in the index), with a warning; a failed check still stops it",
    )
    p = add(
        "pin-mcp",
        "approve the tools of the MCP servers brainrc installs; Claude Code warns when one changes",
        "Start each stdio MCP server that apply installs for Claude Code (or the ones "
        "named), list its tools, print what changed since they were pinned, and on your yes record "
        "a hash of each tool definition in $BRAINRC_HOME/mcp-pins.json. A SessionStart hook in "
        "Claude Code then warns, in the session and to the model, when a pinned tool changes. "
        "HTTP servers aren't pinned. It runs the servers' own commands, which may download them.",
    )
    p.add_argument("servers", nargs="*", metavar="SERVER", help="the servers to pin (default: every one)")
    p.add_argument(
        "--yes", "-y", action="store_true", help="approve the new and changed tool definitions without asking"
    )
    p = add(
        "install",
        "apply; with --frozen, install exactly what brainrc.lock records",
        "Without --frozen, the same as apply. With --frozen, install exactly what brainrc.lock "
        "records: each git pack at its locked commit (never its ref), every file checked against "
        "its hash. Any difference between the config, the lock and the packs fails, names the "
        "item and writes nothing. In a repo with brainrc.toml it installs the project's lock; "
        "elsewhere the user scope's ($BRAINRC_HOME/brainrc.lock).",
    )
    p.add_argument("--frozen", action="store_true", help="install exactly what brainrc.lock records, or fail")
    p.add_argument("--yes", "-y", action="store_true", help=yes_help + " (not with --frozen: the lock is the approval)")
    p.add_argument(
        "--scope",
        choices=("user", "project"),
        help="which lock --frozen installs (default: the project's when there is one)",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="with --frozen in a project: overwrite files at the lock's paths that brainrc "
        "didn't write (by default they fail the install)",
    )
    p = add(
        "check",
        "exit 1 when the repo's agent files or the packs drifted from brainrc.lock (no network, writes nothing)",
        "Compare brainrc.toml with brainrc.lock, every pack this machine has with the hashes the lock "
        "records, and every file brainrc owns in the repo (and its block in AGENTS.md) with the lock. "
        "Each difference is named; any one exits 1. A git pack not fetched here is checked through "
        "the repo's files, and a moved tag is reported as MOVED without failing. In a repo with "
        "brainrc.toml it checks the project; elsewhere the user scope.",
    )
    p.add_argument(
        "--scope",
        choices=("user", "project"),
        help="which lock to check against (default: the project's when there is one)",
    )
    p = add(
        "audit",
        "list every skill, agent, rule, hook and MCP server each tool loads, with its "
        "source, commit and hash (no network, writes nothing)",
        "List, per harness, every skill, agent, command, rule, hook and MCP server brainrc puts "
        "there: the pack it came from, that pack's commit, the item's sha256, and whether it is "
        "installed now. Then each pack's permissions from brainrc.lock and each MCP server's tool "
        "pins. Paths under ~ are written with ~, and no URL keeps a user name or password.",
    )
    p.add_argument("--json", action="store_true", help="print it as JSON")
    p = add(
        "audit-facts",
        "check the claims in packs' facts with their read-only check commands, on demand",
        "Find each claim a pack's [[claims]] extractors match in its facts (a pattern plus a "
        "read-only check command, in pack.toml), run each check once, from the pack's root and "
        "never through a shell, and sort the claims into TRUE (exit 0), FALSE (an exit in "
        "false_exit, default 1) and UNVERIFIED (anything else). A check the guard would ask about, "
        "a pack guard rule matches, or one that writes is refused. Exits 1 when a claim is FALSE. "
        "Checks only enabled packs you trust (a default pack, --pack, or run_validator = true).",
    )
    p.add_argument("--pack", metavar="PATH", help="audit this pack instead of the enabled ones")
    p.add_argument("--list", action="store_true", help="list the claims and their commands without running any")
    p.add_argument("--json", action="store_true", help="print it as JSON")
    p = add(
        "uninstall",
        "remove everything apply put into the harnesses",
        "Remove the links brainrc made (broken ones too), its hooks in each settings file and "
        "the MCP servers it added, then the files and directories that leaves empty. Your own "
        "settings, hooks and servers stay, and an instructions file `init` moved aside is put "
        "back. It works after the checkout is moved or deleted.",
    )
    p.add_argument("--dry-run", action="store_true", help="print what uninstall would remove, write nothing")
    p.add_argument(
        "--purge",
        action="store_true",
        help="also delete the settings home ($BRAINRC_HOME): local config, rendered files and fetched git packs",
    )
    p = add(
        "scope",
        "show which packs apply in a directory, by their [scope] (writes nothing)",
        "List each enabled pack with APPLIES or SKIPPED for the directory you're in (or --cwd), and "
        "why: the git remote, directory, kube context, AWS profile or ticket ref that matched its "
        "[scope], or what it needs. A pack without [scope] applies everywhere.",
    )
    p.add_argument("--cwd", metavar="DIR", help="check this directory instead of the current one")
    p.add_argument(
        "--ticket",
        action="append",
        metavar="REF",
        help="a ticket ref the run is for (repeat it); the branch name's refs count too",
    )
    p.add_argument("--extensions", action="store_true", help="print extensions.md with only the packs that apply here")
    p.add_argument("--json", action="store_true", help="print it as JSON")
    p = add("validate", "check frontmatter, cross-references, packs and tripwires (CI runs it)")
    p.add_argument("--pack", metavar="DIR", help="check core plus this pack only")
    p.add_argument(
        "--fetch-defaults",
        action="store_true",
        help="with --pack: check it against core's default packs at the versions core pins, "
        "fetched into clones of their own (never the ones apply links)",
    )
    p.add_argument(
        "--local-tripwires",
        metavar="FILE",
        help="read local tripwire terms from FILE instead of tripwires.local.toml; it must "
        "exist and list a term (CI writes it from a secret)",
    )
    add("doctor", "diagnose this machine's install (read-only); exits 1 on any problem, each with its fix")
    p = add(
        "migrate",
        "move an old settings home (AICFG_HOME or ~/.config/ai-config) to "
        "BRAINRC_HOME, then apply; refuses a non-empty target",
    )
    p.add_argument("--dry-run", action="store_true", help="only print the move")
    p = add(
        "guard",
        "see what the guard hooks decided",
        "The guard hooks log each decision they make "
        "to guard-log.jsonl in the settings home: the rule, the decision, the tool and the words the "
        "rule matched, never the whole command. Run `guard <action> --help` for its options.",
    )
    actions = p.add_subparsers(dest="action", metavar="<action>", title="actions", required=True)
    p = actions.add_parser(
        "stats",
        help="count the guards' decisions by rule and tool",
        description="Count the guards' decisions (deny, ask, allow) in guard-log.jsonl "
        "by rule and by the tool that made the call, newest days first. Reads only.",
    )
    p.add_argument("--days", type=int, default=7, help="how many days back to count (default 7)")
    p.add_argument("--json", action="store_true", help="print the counts as JSON")
    p = actions.add_parser(
        "mode",
        help="show or switch the guard's mode (strict, balanced, trusted)",
        description="With no argument, print the guard's mode. With one, write it to "
        "guard.local.toml and guard-rules.json; the hooks use it from their next call, "
        "with no apply or reinstall. strict: every outward step asks. balanced (the "
        "default): tier 1 steps and your allows run with no prompt. trusted: balanced, plus "
        "tier 2 steps inside a Gatework run with a live gate approval. No mode loosens a "
        "deny or a hard stop, and the guard asks before a tool call switches it.",
    )
    p.add_argument("mode", nargs="?", choices=("strict", "balanced", "trusted"), help="the mode to switch to")
    p = add(
        "gate",
        "approve the outward steps of a Gatework run once",
        "Record the steps a person "
        "approved at a Gatework gate in the active run's state.json, signed with a key in the settings "
        "home. The guard hooks then let each step through once, exactly as written, for 24 hours. The "
        "guard always asks before this command runs.",
    )
    actions = p.add_subparsers(dest="action", metavar="<action>", title="actions", required=True)
    p = actions.add_parser(
        "approve",
        help="approve each step once",
        description="Approve each step once: one command per argument, quoted, exactly "
        "as the run will execute it. Replaces the run's last approval.",
    )
    p.add_argument("steps", nargs="+", metavar="step", help="a command, quoted, e.g. 'git push -u origin feat'")
    p = add(
        "risk",
        "grade a diff low, medium or high, and say why",
        "Read the diff from the merge "
        "base of --base to --head (the working tree and untracked files without --head) and grade "
        "it from one table of path classes: hooks, guard rules, install, CI and release, secrets "
        "and the pack schema are high; dependencies, code and any test code are medium; docs, "
        "examples and test data are low. A diff gets its highest class. Changing a pack's [guard] "
        "rules or adding a credential file makes it high; a large diff or one that removes or skips "
        "tests is at least medium. CODEOWNERS, the risk workflow and Gatework read the same table. "
        "Reads only.",
    )
    p.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="grade these paths instead of a diff, as a planned change would touch them",
    )
    p.add_argument("--base", metavar="REF", help="compare with this ref (default: origin/HEAD, else main)")
    p.add_argument("--head", metavar="REF", help="the change's last commit (default: the working tree)")
    p.add_argument("--json", action="store_true", help="print the verdict, or the table, as JSON")
    p.add_argument("--table", action="store_true", help="print the table of path classes instead")
    add("tokens", "estimate the context cost of every skill, agent and command")
    p = add(
        "eval",
        "run a pack's task cases with and without it, and compare success, tokens and cost",
        "Run each case in the pack's evals/tasks.toml on a model command twice: with the context "
        "core and your enabled packs load, then with the pack added. Prints each side's success, "
        "tokens and cost, and the deltas. Every case is two model calls per run.",
    )
    p.add_argument("--pack", required=True, metavar="DIR", help="the pack to measure")
    p.add_argument(
        "--cmd",
        dest="model_cmd",
        metavar="CMD",
        help=f"the model command; reads the prompt on stdin and runs in an empty temporary folder, so give "
        f"a script by absolute path (default: ${EVAL_CMD_ENV})",
    )
    p.add_argument("--runs", type=int, default=1, metavar="N", help="run every case N times (default: 1)")
    p.add_argument("--file", action="append", metavar="TOML", help="task cases to run instead of the pack's")
    p.add_argument("--json", action="store_true", help="print the report as JSON, for the pack registry")
    add("plugin", "write the plugin manifests and plugins/brainrc/", hidden=True)
    p = add("capabilities", "print the capability matrix from harnesses.toml", hidden=True)
    p.add_argument("--write", action="store_true", help=f"rewrite its table in {capabilities.PAGE}")
    p = add("release", "fold changelog.d/ into CHANGELOG.md, bump VERSION, rewrite the manifests", hidden=True)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="print the release, write nothing")
    group.add_argument("--notes", metavar="X.Y.Z", help="print that version's CHANGELOG.md section")
    return parser


def _dispatch(argv: list[str]) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv[1:])
    except SystemExit as e:  # --help exits 0, a usage error 2
        return e.code if isinstance(e.code, int) else 2
    if args.version:
        if args.cmd:
            parser.print_usage(sys.stderr)
            print(f"{parser.prog}: error: --version takes no command", file=sys.stderr)
            return 2
        print(f"brainrc {'.'.join(map(str, core_version()))}")
        return 0
    cmd = args.cmd or "status"
    if cmd == "migrate":
        return cmd_migrate(dry_run=args.dry_run)
    if cmd in ("init", "status", "apply", "update", "add", "install", "uninstall", "pin-mcp") and (
        code := refuse_unmigrated()
    ):
        return code
    if cmd == "uninstall":
        if args.dry_run:
            return cmd_uninstall(dry_run=True, purge=args.purge)
        if not settings_home().exists():  # nothing to lock against, and the lock would create it
            return cmd_uninstall(purge=args.purge)
        code = _locked(lambda: cmd_uninstall(purge=args.purge))
        return finish_purge() or code
    if cmd == "init":
        named = [n for names in args.harness or [] for n in names] if args.harness else None
        return cmd_init(
            yes=args.yes,
            harnesses=named,
            adopt=not args.no_adopt,
            dry_run=args.dry_run,
            profile=args.profile,
            starter=args.starter,
            import_files=args.import_files,
        )
    if cmd in ("status", "apply"):
        only = [n for names in getattr(args, "only", None) or [] for n in names]
        return cmd_sync(apply=cmd == "apply", only=only or None, repair=args.repair, yes=getattr(args, "yes", False))
    if cmd == "import":
        return cmd_import(
            args.paths,
            to=args.to,
            name=args.name,
            prefix=args.prefix,
            fmt=args.fmt,
            force=args.force,
            dry_run=args.dry_run,
            enable_pack=args.enable,
        )
    if cmd == "new" and args.kind != "pack":
        return newitem.cmd_new_item(
            args.kind,
            args.name,
            pack=args.pack,
            description=getattr(args, "description", ""),
            domain=getattr(args, "domain", None),
            tools=getattr(args, "tools", None),
            model=getattr(args, "model", None),
            as_skill=getattr(args, "as_skill", None),
            argument_hint=getattr(args, "argument_hint", ""),
            yes=args.yes,
            force=getattr(args, "force", False),
            dry_run=args.dry_run,
        )
    if cmd == "new":
        named = [n for names in args.harness for n in names] if args.harness else None
        return cmd_new_pack(
            args.name,
            to=args.to,
            prefix=args.prefix,
            pack_id=args.pack_id,
            description=args.description,
            harnesses=named,
            ticket=args.ticket,
            refs=args.refs,
            host=args.host,
            yes=args.yes,
            force=args.force,
            dry_run=args.dry_run,
            enable_pack=args.enable,
        )
    if cmd == "validate":
        if args.fetch_defaults and not args.pack:
            parser.print_usage(sys.stderr)
            print(f"{parser.prog}: error: --fetch-defaults needs --pack", file=sys.stderr)
            return 2
        return cmd_validate(args.pack, fetch_defaults=args.fetch_defaults, local_tripwires=args.local_tripwires)
    if cmd == "eval":
        return cmd_eval(args.pack, args.model_cmd, args.runs, args.json, args.file)
    if cmd == "plugin":
        return cmd_plugin()
    if cmd == "capabilities":
        return capabilities.cmd_capabilities(args.write)
    if cmd == "release":
        return cmd_release_notes(args.notes) if args.notes else cmd_release(dry_run=args.dry_run)
    if cmd == "doctor":
        return cmd_doctor()
    if cmd == "guard" and args.action == "mode":
        return guard.cmd_mode(args.mode)
    if cmd == "risk":
        return risk.cmd_risk(args.paths, args.base, args.head, args.json, args.table)
    if cmd == "guard":
        return guardlog.cmd_stats(args.days, args.json)
    if cmd == "gate":
        return gate.cmd_approve(args.steps)
    if cmd == "update":
        return cmd_update(args.packs, args.yes)
    if cmd == "search":
        return pack_index.cmd_search(args.words, args.index)
    if cmd == "add":
        return cmd_add(args.pack, args.index, args.yes, args.no_verify)
    if cmd == "check":
        return cmd_check(args.scope)
    if cmd == "audit":
        return cmd_audit(args.json)
    if cmd == "audit-facts":
        return cmd_audit_facts(args.pack, args.json, args.list)
    if cmd == "scope":
        return cmd_scope(args.cwd, args.ticket, args.extensions, args.json)
    if cmd == "pin-mcp":
        return _locked(lambda: mcp_pins.cmd_pin_mcp(args.servers, args.yes))
    if cmd == "install":
        if (args.scope or args.force) and not args.frozen:
            print(f"ERROR {'--scope' if args.scope else '--force'} needs --frozen", file=sys.stderr)
            return 2
        if args.yes and args.frozen:
            print(
                "ERROR --yes is for apply; install --frozen installs only what the lock already records",
                file=sys.stderr,
            )
            return 2
        return cmd_install(args.frozen, args.scope, args.force, args.yes)
    return cmd_tokens()
