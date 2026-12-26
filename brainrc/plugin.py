"""Plugin manifests: Claude Code (also read by Codex), Cursor, and Antigravity; and the root
package.json that `npx github:brainrc/brainrc` installs."""

from __future__ import annotations

import json
import re
import subprocess

from . import config
from .config import ConfigError
from .sources import core_version
from .plan import FragmentError, render_fragment


PLUGIN_DIR = ".claude-plugin"


# The Claude Code plugin (Codex reads it too) ships from this folder, so an install copies the
# manifest, the hooks and LICENSE, not the whole repo (#175). Everything in it is generated.
CLAUDE_PLUGIN = "plugins/brainrc"


# Manifests an older layout wrote; `plugin` deletes them and validate reports them.
OBSOLETE = (f"{PLUGIN_DIR}/plugin.json",)


HOOK_FILE = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}/hooks/([\w.-]+\.py)")
SIBLING = re.compile(
    r"^[ \t]*import (guard_\w+)", re.MULTILINE
)  # a hook's helper module beside it, also one imported inside a function (#430)
ROOT_REF = re.compile(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^\s"\'\\;|&)<>]+)')


def _read(rel: str) -> str:
    """A file the plugin folder ships a copy of. The hooks aren't ASCII, so always UTF-8."""
    try:
        return (config.REPO / rel).read_text(encoding="utf-8")
    except OSError as e:
        raise ConfigError(f"{rel}: can't read it for the plugin ({e.strerror or e})") from e


CURSOR_PLUGIN_DIR = ".cursor-plugin"  # Cursor reportedly falls back to .claude-plugin/, whose hooks it rejects


PLUGIN_NAME = "brainrc"


PLUGIN_AUTHOR = {"name": "brainrc contributors"}


PLUGIN_DESCRIPTION = (
    "Guard hooks for AI coding harnesses. Gatework, the spec-driven skills and agents, "
    "is its own plugin: brainrc/gatework."
)


NPX_SHIM = "bin/brainrc.js"


def npm_package(version: str) -> dict:
    """package.json for `npx github:brainrc/brainrc` (#278): the shim and VERSION only. `private`
    keeps it off npm, which brainrc doesn't publish to; the shim runs the PyPI release at `version`."""
    return {
        "name": PLUGIN_NAME,
        "version": version,
        "description": "Runs brainrc (a Python CLI, from PyPI) through uv: npx github:brainrc/brainrc",
        "license": "MIT",
        "private": True,
        "repository": {"type": "git", "url": "git+https://github.com/brainrc/brainrc.git"},
        "bin": {PLUGIN_NAME: NPX_SHIM},
        "files": [NPX_SHIM, "VERSION"],
        "engines": {"node": ">=18"},
    }


def hook_files(names: set[str]) -> list[str]:
    """The hooks the manifest runs and the guard_* modules they import, which the plugin ships
    beside them (a hook that can't import its helper fails open)."""
    todo, found = sorted(names), set()
    while todo:
        name = todo.pop()
        found.add(name)
        for module in SIBLING.findall(_read(f"overrides/claude/hooks/{name}")):
            if f"{module}.py" not in found and (config.REPO / "overrides/claude/hooks" / f"{module}.py").is_file():
                todo.append(f"{module}.py")
    return sorted(found)


def plugin_manifests() -> dict[str, str]:
    """The plugin manifests for core, built from the repo: Claude Code's plugin and marketplace
    (Codex reads them too), Cursor's plugin, Antigravity's root plugin.json, and package.json for
    `npx github:brainrc/brainrc` (#278). Claude Code's plugin is CLAUDE_PLUGIN, with a copy of each
    hook its manifest runs; the marketplace stays at the root. Core ships no skills or agents:
    Gatework's are in its own repo and plugin."""
    version = ".".join(map(str, core_version()))
    hooks_dir = "${CLAUDE_PLUGIN_ROOT}/hooks"
    hooks = render_fragment(config.REPO / "overrides" / "claude" / "settings.fragment.json", hooks_dir)["hooks"]
    plugin = {
        "name": PLUGIN_NAME,
        "version": version,
        "description": PLUGIN_DESCRIPTION,
        "author": PLUGIN_AUTHOR,
        "license": "MIT",
        "hooks": hooks,
    }
    market = {
        "name": PLUGIN_NAME,
        "owner": PLUGIN_AUTHOR,
        "description": PLUGIN_DESCRIPTION,
        "plugins": [
            {"name": PLUGIN_NAME, "source": f"./{CLAUDE_PLUGIN}", "description": PLUGIN_DESCRIPTION, "version": version}
        ],
    }
    manifests = {
        f"{PLUGIN_DIR}/marketplace.json": json.dumps(market, indent=2) + "\n",
        f"{CLAUDE_PLUGIN}/{PLUGIN_DIR}/plugin.json": json.dumps(plugin, indent=2) + "\n",
    }
    commands = json.dumps(hooks)
    for name in hook_files(set(HOOK_FILE.findall(commands))):
        manifests[f"{CLAUDE_PLUGIN}/hooks/{name}"] = _read(f"overrides/claude/hooks/{name}")
    for ref in sorted(set(ROOT_REF.findall(commands))):  # a file the plugin doesn't ship turns its hook off
        if f"{CLAUDE_PLUGIN}/{ref}" not in manifests:
            raise ConfigError(
                f"overrides/claude/settings.fragment.json: the plugin ships only "
                f"{{{{hooks_dir}}}}/<name>.py files, not `{ref}`"
            )
    manifests[f"{CLAUDE_PLUGIN}/LICENSE"] = _read("LICENSE")
    cursor_hooks = render_fragment(
        config.REPO / "overrides" / "cursor" / "settings.fragment.json", "${CURSOR_PLUGIN_ROOT}/overrides/cursor/hooks"
    )
    cursor = {
        "name": PLUGIN_NAME,
        "version": version,
        "description": PLUGIN_DESCRIPTION,
        "author": PLUGIN_AUTHOR,
        "license": "MIT",
        "rules": "./rules/",
        "hooks": f"./{CURSOR_PLUGIN_DIR}/hooks.json",
    }  # a file, as Cursor's own plugins do
    manifests[f"{CURSOR_PLUGIN_DIR}/plugin.json"] = json.dumps(cursor, indent=2) + "\n"
    manifests[f"{CURSOR_PLUGIN_DIR}/hooks.json"] = json.dumps(cursor_hooks, indent=2) + "\n"
    # Antigravity loads `rules/` and `skills/` at the root; its schema requires `name` and rejects unknown keys.
    manifests["plugin.json"] = json.dumps({"name": PLUGIN_NAME}, indent=2) + "\n"
    # Core has the shim and package.json; a pack that publishes a plugin has neither. Either one
    # keeps package.json checked, so deleting the shim can't quietly stop the check.
    if (config.REPO / NPX_SHIM).is_file() or (config.REPO / "package.json").is_file():
        manifests["package.json"] = json.dumps(npm_package(version), indent=2) + "\n"
    return manifests


def _stray(manifests: dict[str, str]) -> list[str]:
    """Files in the plugin folder that `plugin` didn't write, leaving out what git ignores
    (__pycache__, .DS_Store): a GitHub install clones the folder, so only tracked files reach it."""
    folder = config.REPO / CLAUDE_PLUGIN
    if not folder.is_dir():
        return []
    try:
        listed = subprocess.run(
            ["git", "-C", str(config.REPO), "ls-files", "-co", "--exclude-standard", "-z", "--", CLAUDE_PLUGIN],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        files = [rel for rel in listed.split("\0") if rel]
    except (OSError, subprocess.CalledProcessError):  # not a git checkout: every file counts
        files = [
            p.relative_to(config.REPO).as_posix()
            for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store"
        ]
    return sorted(rel for rel in files if rel not in manifests and (config.REPO / rel).is_file())


def check_plugin() -> list[str]:
    """Only where the repo publishes a plugin (has .claude-plugin/), as core does."""
    if not (config.REPO / PLUGIN_DIR).is_dir():
        return []
    try:
        manifests = plugin_manifests()
    except FragmentError:
        return []  # validate reports the fragment itself
    except ConfigError as e:
        return [str(e)]
    errors = [
        f"{rel}: no longer generated (the plugin is {CLAUDE_PLUGIN}/); run `python3 scripts/brainrc.py plugin`"
        for rel in OBSOLETE
        if (config.REPO / rel).exists()
    ]
    errors += [
        f"{rel}: not generated, so an install would ship it; run `python3 scripts/brainrc.py plugin`"
        for rel in _stray(manifests)
    ]
    if "package.json" in manifests and not (config.REPO / NPX_SHIM).is_file():
        errors.append(f"{NPX_SHIM}: missing; package.json's bin runs it for `npx github:brainrc/brainrc`")
    for rel, text in manifests.items():
        path = config.REPO / rel
        if not path.is_file():
            errors.append(f"{rel}: missing; run `python3 scripts/brainrc.py plugin`")
        elif path.read_text(encoding="utf-8") != text:
            errors.append(
                f"{rel}: stale (VERSION, a hook, LICENSE or the fragment changed); "
                "run `python3 scripts/brainrc.py plugin`"
            )
    return errors


def cmd_plugin() -> int:
    """Write the plugin manifests; they're committed so GitHub installs work."""
    if config.installed():
        print("ERROR plugin writes the repo's manifests; run it from a checkout: python3 scripts/brainrc.py plugin")
        return 1
    try:
        manifests = plugin_manifests()
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    changed = False
    for rel in (*OBSOLETE, *_stray(manifests)):  # the plugin folder is generated whole
        if (config.REPO / rel).is_file():
            (config.REPO / rel).unlink()
            print(f"DELETED {rel}")
            changed = True
    for rel, text in manifests.items():
        path = config.REPO / rel
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"WROTE {rel}")
        changed = True
    if not changed:
        print("Plugin manifests up to date.")
    return 0
