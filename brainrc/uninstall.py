"""uninstall: take out everything apply put into the harnesses, and nothing else.

Removes the links brainrc made (dangling ones too), its hook groups in each settings file, the
MCP servers it added, and the files and directories that leaves empty. Harness paths come from
the manifest apply wrote (#126) as well as harnesses.toml, and a link counts as brainrc's when it
points into any source root the manifest ever recorded, so uninstall still works after the
checkout or a pack is moved or deleted. Manifest entries too broad to trust are ignored. An
instructions file `init` moved aside is put back. `--purge` also deletes the settings home (local
config, rendered files and fetched git packs), but only when it holds nothing brainrc didn't make.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path
from collections.abc import Callable

from . import adapters, config, copies
from .config import (
    KINDS,
    ConfigError,
    expand,
    former_hooks_dirs,
    former_plugin_paths,
    harness_home,
    hooks_copy_root,
    home_extensions_file,
    load_harnesses,
    rendered_instructions,
    settings_home,
    tilde,
)
from .manifest import checked_manifest, manifest_file
from .mcp import McpSync, _owned_file, _read_record, mcp_change, mcp_files, record_owned, write_mcp
from .plan import SettingsMerge, _managed_target, link_target, rendered_dirs
from .settings import FileChanged, conflict_reason, read_current, settings_change, write_settings
from .settings import record_owned as record_settings_owned
from .sources import sources

BACKUP = r"\.bak-brainrc-\d{8}T\d{6}Z"


@dataclass
class Step:
    action: str  # REMOVE, RESTORE, UNMERGE, DELETE, SETASIDE, FORGET, RMDIR, PURGE
    harness: str
    path: Path
    run: Callable[[], None]
    note: str = ""
    removes: set[Path] = field(default_factory=set)  # paths gone afterwards, for the empty-dir check
    backup: bool = True  # DELETE: keep the file as a backup; off when its folder goes too


# What brainrc keeps in the settings home. --purge deletes these and nothing else.
SETTINGS_HOME_ENTRIES = re.compile(
    r".*\.local\.(toml|md)|rules|packs|instructions\.md|extensions\.md|harnesses\.json|"
    r"\.harnesses\.json\.tmp|mcp-owned\.json|guard-rules\.json|settings-owned\.json|copies\.json|\.copies\.json\.brainrc-tmp-\d+|apply\.lock|active-run|guard-log\.jsonl(\.1)?|gate\.key|gate-used\.json|opencode|hooks|"
    r"\.?brainrc\.lock(\.tmp)?|project-packs|project-state"
)


def _harness_configs(manifest: dict, warnings: list[str]) -> list[tuple[str, dict]]:
    """Every harness config to clean: what apply recorded, what harnesses.toml says now, and its
    default paths (an apply run without CLAUDE_CONFIG_DIR and the like put things there)."""
    configs = list(manifest["harnesses"].items())
    try:
        configs += list(load_harnesses(include_disabled=True).items())
        configs += list(load_harnesses(include_disabled=True, defaults=True).items())
    except ConfigError as e:
        warnings.append(f"{e} (using the paths apply recorded in {tilde(manifest_file())})")
    return configs


def _roots(manifest: dict) -> list[Path]:
    roots = [Path(r) for r in manifest["roots"]] + [config.REPO]
    try:
        roots += [s.root for s in sources(include_disabled=True)]
    except ConfigError:
        pass
    return list(dict.fromkeys(roots))


def _symlinks_in(d: Path) -> list[Path]:
    return sorted(p for p in d.iterdir() if p.is_symlink()) if d.is_dir() and not d.is_symlink() else []


def _link_candidates(h: dict) -> list[Path]:
    """Paths in this harness where apply may have put a link."""
    found = [p for kind in KINDS if kind in h for p in _symlinks_in(expand(h[kind]))]
    if "instructions" in h:
        found.append(expand(h["instructions"]))
    if "plugin" in h:
        found += [expand(p) for p in [h["plugin"], *former_plugin_paths(h["plugin"])]]
    if "hooks_dir" in h:  # core's hooks dir, each pack's sibling, and the pre-rename names
        found += _symlinks_in(expand(h["hooks_dir"]).parent)
    return found


def _init_backup(path: Path) -> Path | None:
    """The newest copy of path that `brainrc init` moved aside."""
    pattern = re.compile(re.escape(path.name) + BACKUP)
    backups = (
        sorted(p for p in path.parent.glob(f"{path.name}.bak-brainrc-*") if pattern.fullmatch(p.name))
        if path.parent.is_dir()
        else []
    )
    return backups[-1] if backups else None


def _fragment_extras(name: str) -> dict:
    """The keys besides hooks that core's fragment adds to a settings file (Cursor's version)."""
    try:
        fragment = json.loads((config.REPO / "overrides" / name / "settings.fragment.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in fragment.items() if k != "hooks"} if isinstance(fragment, dict) else {}


def _delete_step(name: str, dest: Path, note: str, forget: Callable[[], None]) -> Step:
    """Delete a file that holds nothing of the user's: set aside as a backup, like apply does, unless
    the folder it sits in goes too (a folder apply made for it, like ~/.copilot/hooks)."""
    step = Step("DELETE", name, dest, lambda: None, note, {dest})

    def run() -> None:
        _set_aside(dest) if step.backup else dest.unlink()
        forget()

    step.run = run
    return step


def _set_aside(path: Path) -> None:
    """Delete a file that holds nothing of the user's, keeping it as a backup like apply does."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    os.replace(path, path.with_name(f"{path.name}.bak-brainrc-{stamp}"))  # rename's POSIX behaviour, on Windows too


# What a step of this run left in a file, so a later step on the same file builds on it: Gemini
# CLI's settings.json holds both its hooks and its MCP servers.
_wrote: dict[Path, str | None] = {}


def _rebased(dest: Path, before: str | None) -> str | None:
    """The text a step builds on: before, or what an earlier step of this run wrote over it."""
    now = read_current(dest)
    return now if now != before and _wrote.get(dest.resolve(), before) == now else before


def _settle(dest: Path, emptied: bool) -> None:
    """A rebased step with nothing left to take out, or that leaves the file empty (set aside)."""
    if emptied:
        _set_aside(dest)
    _wrote.pop(dest.resolve(), None)


def _settings_steps(name: str, h: dict, problems: list[str], lenient: bool = False) -> list[Step]:
    dest = expand(h["settings"])
    if not dest.is_file():
        return []
    markers = set()
    if "hooks_dir" in h:
        markers = {h["hooks_dir"], *former_hooks_dirs(h["hooks_dir"])}
    try:
        fmt = adapters.settings_format(name, h)
    except ConfigError as e:  # a typo in harnesses.local.toml mustn't stop the rest of uninstall
        problems.append(f"{tilde(dest)}: {e}, so brainrc's hooks may still be in it; fix it, then re-run")
        return []
    m = SettingsMerge(name, dest, [], markers, fmt, lenient=lenient)
    state, merged = settings_change(m)
    if state == "conflict":
        problems.append(
            f"{tilde(dest)}: {conflict_reason(m)}, so brainrc's hooks are still in it; fix it by hand, then re-run"
        )
        return []
    if state == "ok":
        return []
    before = read_current(dest)
    if not merged or merged == _fragment_extras(name):
        return [_delete_step(name, dest, "only brainrc's hooks were in it", lambda: record_settings_owned(dest, {}))]

    def unmerge() -> None:
        base, new = _rebased(dest, before), merged
        if base != before:  # this run took MCP servers out of it first (one file, Gemini CLI's)
            state, new = settings_change(m)
            if state != "merge" or not new or new == _fragment_extras(name):
                _settle(dest, state == "merge")
                record_settings_owned(dest, {})
                return
        write_settings(dest, new, base)
        record_settings_owned(dest, {})
        _wrote[dest.resolve()] = read_current(dest)

    return [Step("UNMERGE", name, dest, unmerge, "hooks")]


def _mcp_steps(name: str, h: dict, problems: list[str], lenient: bool = False) -> list[Step]:
    return [s for dest in mcp_files(name, h) for s in _mcp_file_steps(name, dest, problems)]


def _mcp_file_steps(name: str, dest: Path, problems: list[str]) -> list[Step]:
    if not adapters.get(name).writes_mcp or not dest.is_file():
        return []
    m = McpSync(name, dest, {})
    state, text, _, _ = mcp_change(m)
    if state == "invalid":
        problems.append(
            f"{tilde(dest)}: can't parse it, so brainrc's MCP servers are still in it; fix it by hand, then re-run"
        )
        return []
    if state == "ok":
        return []
    before = read_current(dest)
    if text.strip() in ("", "{}"):  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
        return [_delete_step(name, dest, "only brainrc's MCP servers were in it", lambda: record_owned(m, []))]

    def unmerge() -> None:
        base, new = _rebased(dest, before), text
        if base != before:  # this run took brainrc's hooks out of it first (one file, Gemini CLI's)
            state, new, _, _ = mcp_change(m)
            if state != "merge" or new.strip() in ("", "{}"):  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
                _settle(dest, state == "merge")
                record_owned(m, [])
                return
        write_mcp(m, new, [], base)  # pyright: ignore[reportArgumentType] - typed in #486
        _wrote[dest.resolve()] = read_current(dest)

    return [Step("UNMERGE", name, dest, unmerge, "mcp")]


def _generated() -> list[Path]:
    """What apply generates in the settings home; local config and fetched packs stay."""
    return [
        p
        for p in (rendered_instructions(), home_extensions_file(), manifest_file(), settings_home() / "brainrc.lock")
        if p.is_file()
    ] + [d for d in (*rendered_dirs(), hooks_copy_root()) if d.is_dir()]


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        config.rmtree(path)
    else:
        path.unlink()


def _empty_after(d: Path, gone: set[Path]) -> bool:
    """True if d holds nothing once every path in gone is removed. A folder of the user's, even an
    empty one, keeps it."""
    return d.is_dir() and not d.is_symlink() and all(p in gone for p in d.iterdir())


def _empty_dirs(starts: list[tuple[str, Path, Path]], gone: set[Path]) -> list[Step]:
    """Directories left empty, from each removed path up to (never including) its stop dir."""
    steps, seen = [], set()
    for harness, path, stop in starts:
        d = path.parent
        while d != stop and d not in seen and stop in d.parents and _empty_after(d, gone):
            seen.add(d)
            gone.add(d)
            steps.append(Step("RMDIR", harness, d, lambda d=d: d.rmdir()))
            d = d.parent
    return steps


def _purge_refusal(home: Path, configs: list[tuple[str, dict]]) -> str | None:
    """Why --purge must not delete the settings home, or None. It may be any directory
    ($BRAINRC_HOME), so it is deleted only when everything in it is something brainrc keeps there."""
    if home == Path.home() or home in Path.home().parents or not home.is_absolute():
        return f"{tilde(home)} is your home directory or holds it"
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    for what, path in (
        ("config directory", Path.home() / ".config"),
        ("config directory", Path(xdg) if os.path.isabs(xdg) else None),
        ("brainrc checkout", config.REPO),
    ):
        if path and (home == path or home in path.parents):
            return f"it is your {what} or holds it ({tilde(path)})"
    for name, h in configs:
        hh = harness_home(h)
        if hh and (hh == home or home in hh.parents):
            return f"it holds {name}'s config ({tilde(hh)})"
    rendered = {d.parent.name for d in rendered_dirs()}  # a package adapter's agent format too
    others = sorted(
        p.name for p in home.iterdir() if not SETTINGS_HOME_ENTRIES.fullmatch(p.name) and p.name not in rendered
    )
    if others:
        more = f" and {len(others) - 3} more" if len(others) > 3 else ""
        return f"it also holds files brainrc didn't make ({', '.join(others[:3])}{more})"
    return None


_held_lock: list[Path] = []  # a purged home whose apply.lock this run still holds open (Windows)


def _purge(home: Path) -> None:
    held = os.name == "nt" and (home / "apply.lock").exists()  # Windows can't delete a file held open
    for p in sorted(home.iterdir()):
        if not (held and p.name == "apply.lock"):
            _remove(p)
    if held:
        _held_lock.append(home)  # finish_purge() deletes the lock and the home
    else:
        home.rmdir()


def finish_purge() -> int:
    """After the lock is let go: delete the apply.lock and settings home --purge had to leave."""
    while _held_lock:
        home = _held_lock.pop()
        if [p.name for p in home.iterdir()] != ["apply.lock"]:
            continue  # something new arrived since the purge; leave it
        try:
            (home / "apply.lock").unlink()
            home.rmdir()
        except OSError as e:
            print(f"{'FAILED':9} {'':9} {tilde(home)}  ({e.strerror or e}; left alone)")
            return 1
    return 0


def plan_uninstall(purge: bool = False) -> tuple[list[Step], list[str], list[str]]:
    """(steps in the order to run them, warnings, problems that stop part of the uninstall)."""
    _wrote.clear()
    manifest, warnings = checked_manifest()
    configs = _harness_configs(manifest, warnings)
    roots = _roots(manifest)
    problems: list[str] = []
    steps: list[Step] = []
    starts: list[tuple[str, Path, Path]] = []  # (harness, removed path, dir never removed)
    seen: set = set()  # links, and (kind, path) for settings and MCP files
    removed: set[Path] = set()
    home = Path.home()
    for dest, entry in sorted(copies.read().items()):  # copy mode (#177): each copy apply recorded
        p = Path(dest)
        if p in seen or not os.path.lexists(p) or p.is_symlink():
            continue
        seen.add(p)
        removed.add(p)  # either way the path is free afterwards, for init's backup to go back
        name = entry.get("harness", "")
        if copies.edited(p, entry):  # it holds the user's change: renamed to a backup beside it, so its folder stays
            steps.append(
                Step(
                    "SETASIDE",
                    name,
                    p,
                    lambda p=p: (_set_aside(p), copies.forget(p)),  # pyright: ignore[reportArgumentType] - typed in #486
                    "a copy edited since apply wrote it; kept as a backup beside it",
                )
            )
            continue
        steps.append(Step("REMOVE", name, p, lambda p=p: copies.remove(p), removes={p}))
        starts.append((name, p, harness_home(dict(configs).get(name, {})) or home))
    if copies.record_path().is_file():  # what's left of the record once each copy is gone
        steps.append(
            Step(
                "FORGET",
                "",
                copies.record_path(),
                lambda: copies.tidy(lambda _: True),
                "the record of the copies above",
            )
        )
    for name, h in configs:
        stop = harness_home(h) or home
        for p in _link_candidates(h):
            if p in seen or not p.is_symlink() or not _managed_target(link_target(p), roots):
                continue
            seen.add(p)
            removed.add(p)
            steps.append(Step("REMOVE", name, p, p.unlink, removes={p}))
            starts.append((name, p, stop))
        if "instructions" in h:
            path = expand(h["instructions"])
            backup = _init_backup(path)
            if (
                backup
                and not any(s.action == "RESTORE" and s.path == path for s in steps)
                and (path in removed or Path(copies.key(path)) in removed or not os.path.lexists(path))
            ):
                steps.append(
                    Step(
                        "RESTORE",
                        name,
                        path,
                        lambda b=backup, p=path: os.rename(b, p),
                        f"from {backup.name}, which init moved aside",
                    )
                )
    for name, h in configs:
        for key, make in (("settings", _settings_steps), ("mcp", _mcp_steps)):
            if key in h and (key, expand(h[key])) not in seen:
                seen.add((key, expand(h[key])))
                # A tool apply never managed: a file it can't parse with nothing of brainrc's stays.
                for step in make(name, h, problems, lenient=name not in manifest["harnesses"]):
                    steps.append(step)
                    starts += [(name, p, harness_home(h) or home) for p in step.removes]
    restored = {s.path for s in steps if s.action == "RESTORE"}
    gone = {p for s in steps for p in s.removes} - restored
    steps += _empty_dirs([s for s in starts if s[1] not in restored], gone)
    emptied = {s.path for s in steps if s.action == "RMDIR"}
    for step in steps:
        if step.action == "DELETE" and step.path.parent in emptied:
            step.backup = False
    refusal = _purge_refusal(settings_home(), configs) if purge and settings_home().is_dir() else None
    if refusal:
        problems.append(
            f"--purge left {tilde(settings_home())} alone: {refusal}. Delete what you want gone from it yourself"
        )
    if purge and settings_home().is_dir() and not refusal:
        steps.append(
            Step(
                "PURGE",
                "",
                settings_home(),
                lambda: _purge(settings_home()),
                "local config, rendered files and fetched packs",
            )
        )
    else:
        generated = _generated()
        steps += [Step("REMOVE", "", p, lambda p=p: _remove(p), removes={p}) for p in generated]
        gone |= set(generated)
        steps += _empty_dirs([("", p, settings_home()) for p in generated], gone)
    return steps, warnings, problems


def cmd_uninstall(dry_run: bool = False, purge: bool = False) -> int:
    steps, warnings, problems = plan_uninstall(purge)
    for w in warnings:
        print(f"WARN {w}")
    changed, failed = [], []
    for step in steps:
        note = f"  ({step.note})" if step.note else ""
        print(f"{step.action:9} {step.harness:9} {tilde(step.path)}{note}")
        if dry_run:
            continue
        try:
            step.run()
        except FileChanged:
            changed.append(step.path)
            print(f"{'CHANGED':9} {step.harness:9} {tilde(step.path)}  (it changed while uninstall ran; left alone)")
        except OSError as e:  # e.g. something was added to a directory after the plan was made
            failed.append(step.path)
            print(f"{'FAILED':9} {step.harness:9} {tilde(step.path)}  ({e.strerror or e}; left alone)")
    if not dry_run and _owned_file().is_file() and not _read_record(_owned_file()):
        _owned_file().unlink()  # every server it recorded is gone
    for p in problems:
        print(f"ERROR {p}")
    if not steps and not problems:
        print("Nothing to uninstall: brainrc has nothing in any harness.")
    elif dry_run:
        print(f"\nDry run. Run `{config.command('uninstall')}` to remove them.")
    else:
        done = "Uninstalled, apart from the errors above." if problems or failed else "Uninstalled."
        print(f"\n{done} The backups brainrc made (*.bak-brainrc-*) are kept beside each file.")
        if not purge and any(p.name != "apply.lock" for p in settings_home().glob("*")):
            print(
                f"Your local config and packs are still in {tilde(settings_home())}; "
                f"`{config.command('uninstall --purge')}` deletes them too."
            )
        if changed:
            print(f"Close Claude Code (it rewrites {tilde(config.claude_json())} while running), then re-run.")
    return 1 if problems or changed or failed else 0
