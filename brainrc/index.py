"""The pack index (#187): `brainrc search` and `brainrc add <pack>` read packs.json from it.

The index is a git repo with packs.json at its root (default: brainrc/index; `BRAINRC_INDEX` or
`--index` names another repo URL, a folder, or a packs.json file). Each entry names a pack by its
`git` URL, release `tag`, optional `subdir` and `commit`, and the pack API it needs. `add` fetches
the tag into a staging clone, checks the commit and the pack API, validates the pack as
`validate --pack` does (without running its tests), shows what moves when the pack is already
installed, and only then hands it to apply, which links it and records its commit in brainrc.lock.
Packs already in packs.toml / packs.local.toml by `git` + `ref` are untouched by any of this.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

from . import config, lock, packapi, schema, signing
from .config import ConfigError, _layered, expand, table_span, tilde, write_text_atomic
from .packs import UPDATE_DEPTH, _git, _record, fetch_pack, head, pinned, printable
from .sources import clone_root, in_clone, load_pack, parse_constraint, satisfies, subdir

DEFAULT_INDEX = "https://github.com/brainrc/index.git"
ENV = "BRAINRC_INDEX"
INDEX_FILE = "packs.json"
INDEX_VERSION = 1  # packs.json `version` this core reads


@dataclass(frozen=True)
class Entry:
    name: str
    git: str
    tag: str
    description: str = ""
    id: str = ""
    subdir: str = ""
    commit: str = ""
    requires_api: str = ""
    tier: str = "community"
    signer: str = ""
    bundle: str = ""  # after load(): the bundle's absolute path, from its path in the index repo

    def cfg(self) -> dict:
        """The packs.local.toml table `add` writes: the tag is the ref apply fetches."""
        cfg = {"git": self.git, "ref": self.tag}
        if self.subdir:
            cfg["subdir"] = self.subdir
        return cfg

    def identity(self) -> str:
        """The workflow (without its ref) that signed it; "" for a community pack."""
        return signing.check_tier(self.name, self.id, self.git, self.tier, self.signer)

    def tier_problem(self) -> str | None:
        """Why the index's tier doesn't fit this pack (it can't be added), or None."""
        try:
            self.identity()
        except ConfigError as e:
            return str(e)
        return None

    def api_problem(self) -> str | None:
        """Why this core's pack API can't load the pack, or None."""
        if not self.requires_api:
            return None
        have = packapi.version_tuple(packapi.PACK_API)
        try:
            ok = satisfies(have, parse_constraint(self.requires_api))
        except ConfigError:
            return f"its `requires_api` `{printable(self.requires_api)}` isn't a version constraint"
        return None if ok else f"it needs pack API {printable(self.requires_api)}; this core has {packapi.PACK_API}"


def location(given: str | None = None) -> str:
    return given or os.environ.get(ENV) or DEFAULT_INDEX


def _index_file(where: str) -> Path:
    """packs.json for an index given as a file, a folder, or a git URL (fetched, shallow, into
    $BRAINRC_HOME/index/<digest>/ at the remote's default branch)."""
    local = expand(where)
    if local.is_file():
        return local
    if local.is_dir():
        return local / INDEX_FILE
    if where.startswith("-"):
        raise ConfigError(f"index `{where}`: a git URL can't start with '-'")
    tag = hashlib.sha256(where.encode()).hexdigest()[:12]
    clone = config.settings_home() / "index" / tag
    fetch_pack("index", {"git": where}, clone)
    return clone / INDEX_FILE


def load(where: str | None = None) -> list[Entry]:
    """The index's entries, checked against docs/schemas/packs.json.schema.json."""
    where = location(where)
    path = _index_file(where)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"index {where}: no {INDEX_FILE}") from None
    except (OSError, ValueError) as e:
        raise ConfigError(f"index {where}: {INDEX_FILE} isn't readable JSON: {e}") from None
    if isinstance(data, dict) and isinstance(data.get("version"), int) and data["version"] > INDEX_VERSION:
        raise ConfigError(
            f"index {where}: {INDEX_FILE} version {data['version']} is newer than this "
            f"brainrc reads ({INDEX_VERSION}); upgrade brainrc"
        )
    problems = schema.errors(data, schema.load("packs.json"))
    if problems:
        raise ConfigError(f"index {where}: {INDEX_FILE}: " + "; ".join(printable(p) for p in problems[:5]))
    entries, seen = [], set()
    for raw in data["packs"]:
        known = {k: raw[k] for k in Entry.__dataclass_fields__ if k in raw}
        entry = Entry(**known)
        _check_entry(entry, where)
        if entry.bundle:
            entry = replace(entry, bundle=str(_bundle(path.parent, entry, where)))
        if entry.subdir:
            subdir({"git": entry.git, "subdir": entry.subdir}, f"{INDEX_FILE}", entry.name)
        for label in {entry.name, entry.id} - {""}:
            if label in seen:
                raise ConfigError(f"index {where}: {INDEX_FILE} lists `{label}` twice")
            seen.add(label)
        entries.append(entry)
    return entries


def _bundle(root: Path, entry: Entry, where: str) -> Path:
    """An entry's `bundle`: a relative path inside the index repo."""
    rel = Path(entry.bundle)
    inside = root.resolve()
    full = (inside / rel).resolve()
    if rel.is_absolute() or ".." in rel.parts or not full.is_relative_to(inside):
        raise ConfigError(f"index {where}: {INDEX_FILE}: [{entry.name}] `bundle` must be a path inside the index")
    return full


NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _check_entry(entry: Entry, where: str) -> None:
    """What the schema's patterns can't hold (`$` there allows a trailing newline): the name is a
    pack name, and the URL, tag and commit are one word each."""
    label = f"index {where}: {INDEX_FILE}"
    if not NAME.fullmatch(entry.name):
        raise ConfigError(f"{label}: `{printable(entry.name)}` isn't a pack name (lowercase words and hyphens)")
    for key in ("git", "tag", "commit"):
        value = getattr(entry, key)
        if value and (not re.fullmatch(r"\S+", value) or value.startswith("-")):
            raise ConfigError(f"{label}: [{entry.name}] `{key}` must be one word that doesn't start with '-'")
    if not re.fullmatch(r"[A-Za-z0-9._+/-]+", entry.tag):  # it reaches cosign's argument list too
        raise ConfigError(f"{label}: [{entry.name}] `tag` may hold only letters, digits and . _ + / -")
    for key in ("git", "tag", "subdir"):  # written to packs.local.toml, where TOML forbids these
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in getattr(entry, key)):
            raise ConfigError(f"{label}: [{entry.name}] `{key}` has a control character")


def find(entries: list[Entry], wanted: str) -> Entry:
    for e in entries:
        if wanted in (e.name, e.id):
            return e
    near = [e.name for e in entries if wanted.split("/")[-1] in e.name or e.name in wanted]
    hint = f"; did you mean {', '.join(near[:3])}?" if near else "; `brainrc search` lists them"
    raise ConfigError(f"no pack `{printable(wanted)}` in the index{hint}")


def matches(entry: Entry, words: list[str]) -> bool:
    text = " ".join((entry.name, entry.id, entry.description)).lower()
    return all(w.lower() in text for w in words)


def cmd_search(words: list[str], where: str | None = None) -> int:
    try:
        entries = load(where)
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    found = [e for e in entries if matches(e, words)]
    if not found:
        print(f"No pack in the index matches {' '.join(words)!r}." if words else "The index lists no packs.")
        return 1
    for e in sorted(found, key=lambda e: e.name):
        problem = e.api_problem() or e.tier_problem()
        note = f"  (can't add: {problem})" if problem else ""
        print(f"{e.name:20} {printable(e.tag):12} {e.tier:10} {printable(e.description)}{note}")
    print(f"\n{len(found)} pack(s). Add one with `brainrc add <name>`.")
    return 0


# ---------- add ----------


def staging_root(entry: Entry) -> Path:
    """The pack's root in its staging clone, beside the clones apply links."""
    return in_clone(entry.cfg(), config.settings_home() / "index" / "staging" / entry.name)


def current(entry: Entry) -> dict | None:
    """The pack's table in packs.toml / packs.local.toml, or None. An error when that table is
    another pack: a `path`, or another `git` URL or `subdir`."""
    cfg = _layered("packs").get(entry.name)
    if cfg is None:
        return None
    same = "git" in cfg and lock.clean_url(str(cfg["git"])) == lock.clean_url(entry.git) and subdir(cfg) == entry.subdir
    if not same:
        origin = f"path {cfg['path']}" if "path" in cfg else f"{cfg.get('git')} {subdir(cfg)}".strip()
        raise ConfigError(
            f"a pack named `{entry.name}` is already set up from {printable(origin)}; "
            "remove its table from packs.local.toml first"
        )
    return cfg


def stage(entry: Entry) -> Path:
    """Fetch the entry's tag into the staging clone and check it: the index's commit, if given, and
    the pack's name. Returns the staged pack root."""
    if problem := entry.api_problem():
        raise ConfigError(f"pack {entry.name}: can't add it: {problem}")
    if problem := entry.tier_problem():
        raise ConfigError(f"pack {entry.name}: can't add it: the index entry {problem}")
    root = staging_root(entry)
    clone = clone_root(entry.cfg(), root)
    config.rmtree(clone, ignore_errors=True)
    try:  # refs/tags/: a branch of the same name isn't a release
        fetch_pack(entry.name, {**entry.cfg(), "ref": f"refs/tags/{entry.tag}"}, root, depth=UPDATE_DEPTH)
    except ConfigError as e:
        raise ConfigError(
            f"pack {entry.name}: no tag {printable(entry.tag)} fetched from {printable(entry.git)}: {e}"
        ) from None
    _record(clone, entry.cfg())  # what packs.local.toml will say, so apply takes the clone as fetched
    got = head(clone) or "?"
    if entry.commit and got != entry.commit:
        raise ConfigError(
            f"pack {entry.name}: tag {printable(entry.tag)} is at {got[:12]}, but the index "
            f"pins {entry.commit[:12]}; the tag moved since it was indexed"
        )
    src = load_pack(root, entry.name)
    if src.name != entry.name:
        raise ConfigError(f"pack {entry.name}: its pack.toml says name `{printable(src.name)}`")
    if src.meta.get("id") in signing.OFFICIAL_PACK_IDS and entry.tier != "official":
        raise ConfigError(
            f"pack {entry.name}: its pack.toml says it is the official pack "
            f"{src.meta['id']}, but the index lists it as {entry.tier}"
        )
    if entry.id and src.meta.get("id") != entry.id:
        raise ConfigError(
            f"pack {entry.name}: the index says id {entry.id}, its pack.toml says "
            f"`{printable(str(src.meta.get('id', 'none')))}`"
        )
    return root


def check_signature(entry: Entry, staged: Path, skip: bool = False) -> str:
    """Check a staged official or verified pack's signature (brainrc/signing.py); the line to print."""
    if entry.tier not in signing.SIGNED:
        return signing.verify(entry.name, entry.tier, "", entry.tag, None, "", skip)
    clone = clone_root(entry.cfg(), staged)
    text = signing.statement(entry.name, head(clone) or "?", signing.tree_of(clone, entry.subdir))
    bundle = Path(entry.bundle) if entry.bundle else None
    return signing.verify(entry.name, entry.tier, entry.identity(), entry.tag, bundle, text, skip)


def set_pack_git(text: str, name: str, cfg: dict) -> str:
    """text (a packs.local.toml) with [name] set to cfg's git, ref and subdir and on: a new table,
    or that table's origin keys replaced."""
    body = "".join(f"{k} = {json.dumps(cfg[k], ensure_ascii=False)}\n" for k in ("git", "ref", "subdir") if k in cfg)
    lines = text.splitlines(keepends=True)
    span = table_span(lines, name)
    if span is None:
        top = text.rstrip("\n") + "\n\n" if text.strip() else ""
        return f"{top}[{name}]\n{body}"
    start, end = span
    for i in range(start + 1, end):
        if re.match(r"\s*[\"']?(path|git|ref|subdir|enabled)[\"']?\s*=", lines[i]):
            lines[i] = ""
    if not lines[start].endswith("\n"):
        lines[start] += "\n"
    lines.insert(start + 1, body)
    return "".join(lines)


def packs_file() -> Path:
    return config.local_dir() / "packs.local.toml"


def install(entry: Entry, staged: Path) -> tuple[Path, Path | None, str | None]:
    """Move the staged clone to where apply links the pack, and write packs.local.toml. Returns
    (the clone, the old clone set aside or None, packs.local.toml's text before, None when there
    was none) for undo()."""
    cfg = entry.cfg()
    target = clone_root(cfg, config.settings_home() / "packs" / entry.name / subdir(cfg))
    staged_clone = clone_root(cfg, staged)
    path = packs_file()
    before = path.read_text(encoding="utf-8") if path.is_file() else None
    after = set_pack_git(before or "", entry.name, cfg)
    try:
        tomllib.loads(before or "")
        tomllib.loads(after)
    except tomllib.TOMLDecodeError as e:
        raise config.toml_error(path, before or "", e) from None
    aside = target.with_name(f".{target.name}.before-add")
    if aside.exists():
        raise ConfigError(
            f"an earlier add left the pack's old clone at {tilde(aside)}; move it back to "
            f"{tilde(target)} or delete it, then re-run"
        )
    if target.exists():
        if (target / ".git").exists() and _git("status", "--porcelain", cwd=target).strip():
            raise ConfigError(f"pack {entry.name}: {target} has local changes; commit or discard them, then re-run")
        target.rename(aside)
    else:
        aside = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        staged_clone.rename(target)
        write_text_atomic(path, after)
    except OSError:
        if target.exists() and not staged_clone.exists():
            target.rename(staged_clone)
        if aside is not None:
            aside.rename(target)
        raise
    return target, aside, before


def undo(target: Path, aside: Path | None, before: str | None) -> None:
    """Put packs.local.toml and the old clone back after an apply that refused or failed."""
    if before is None:
        packs_file().unlink(missing_ok=True)
    else:
        write_text_atomic(packs_file(), before)
    trash = target.with_name(f".{target.name}.undone")
    try:
        config.rmtree(trash, ignore_errors=True)
        if target.exists():
            target.rename(trash)  # out of the way first, so the old clone can go back even if this lingers
            config.rmtree(trash, ignore_errors=True)
        if aside is not None:
            aside.rename(target)
    except OSError as e:
        where = f" The old clone is at {tilde(aside)}; move it to {tilde(target)}." if aside else ""
        print(f"{'ERROR':9} couldn't put the pack's clone back: {e}.{where}")
        return
    print(f"{'RESTORE':9} packs.local.toml and the pack's clone are as they were")


def finish(aside: Path | None) -> None:
    if aside is not None:
        config.rmtree(aside, ignore_errors=True)


def old_pin(entry: Entry, cfg: dict | None) -> tuple[str | None, dict | None]:
    """(the commit the installed pack is at, its lock entry) when it is already installed."""
    if cfg is None:
        return None, None
    locked = lock.read(lock.user_lock_path())
    pin = pinned(locked, entry.name, cfg)
    entry_lock = (locked or {}).get("packs", {}).get(entry.name)
    if pin:
        return pin, entry_lock
    root = config.settings_home() / "packs" / entry.name
    return (head(root) if root.is_dir() else None), None


def describe(entry: Entry) -> str:
    folder = f", folder {entry.subdir}" if entry.subdir else ""
    commit = f", commit {entry.commit[:12]}" if entry.commit else ""
    return f"{'ADD':9} {entry.name:9} {printable(entry.git)} ({printable(entry.tag)}{folder}{commit}, {entry.tier})"
