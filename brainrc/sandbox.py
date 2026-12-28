"""Opt-in sandbox-runtime (`srt`) config from the same deny lists Claude Code's sandbox uses.

`brainrc sandbox` prints JSON for `srt --settings`. apply does not write this file: generating it
is opt-in. Pack `path` and `host` rules, and core gate files when `[sandbox] protect_gate_files`
is on, are the denyRead, denyWrite and deniedDomains entries. `allowWrite` is `["."]` so a wrapped
command can write the working directory; denyWrite still wins for the listed paths.
"""
from __future__ import annotations

import json

from . import guard
from .config import ConfigError
from .sources import Source, sources


def srt_config(srcs: list[Source] | None = None) -> dict:
    """An srt settings object whose deny lists match Claude Code's compiled sandbox lists."""
    box = guard.sandbox(srcs if srcs is not None else sources(), "claude")
    filesystem = box.get("filesystem", {})
    network = box.get("network", {})
    return {
        "network": {
            "allowedDomains": [],
            "deniedDomains": list(network.get("deniedDomains", [])),
        },
        "filesystem": {
            "denyRead": list(filesystem.get("denyRead", [])),
            "allowWrite": ["."],
            "denyWrite": list(filesystem.get("denyWrite", [])),
        },
    }


def cmd_sandbox() -> int:
    """Print the srt config. Reads only."""
    try:
        cfg = srt_config()
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    print(json.dumps(cfg, indent=2))
    return 0
