"""`brainrc gate approve <step>...` (#412): record the steps a person approved at a Gatework gate.

Writes `approvals` ({run, steps, at, sig}) into the active run's state.json (the run named by
`active-run` in the settings home). sig is an HMAC-SHA256 of run, steps and at under gate.key, a
random key this command creates in the settings home. The guard hooks (guard_gate.py, which signs
the same bytes) then let each step through once, as written, for 24 hours; a hard stop still asks.
The guard always asks before this command runs, so the person sees every step it names. A new
approval replaces the last one and clears its used list.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shlex
import sys
import tempfile
import time
from pathlib import Path

from . import config

POINTER, KEY_FILE, USED_FILE = "active-run", "gate.key", "gate-used.json"
MAX_AGE_HOURS = 24
SHELL_CHARS = set(";&|()<>`$\n\r")


def message(run: str, steps: list[str], at: str) -> bytes:
    """The bytes the signature covers; overrides/claude/hooks/guard_gate.py checks the same."""
    return json.dumps({"at": at, "run": run, "steps": steps}, sort_keys=True, separators=(",", ":")).encode()


def sign(key: bytes, run: str, steps: list[str], at: str) -> str:
    return hmac.new(key, message(run, steps, at), hashlib.sha256).hexdigest()


def step_error(step: str) -> str | None:
    if not step.strip():
        return "a step can't be empty"
    if SHELL_CHARS & set(step):
        return f"`{step}`: each step is one command as it will run, with no ;, &&, |, $, redirects or backticks"
    try:
        shlex.split(step)
    except ValueError:
        return f"`{step}`: its quotes don't close"
    return None


def gate_key(home: Path) -> bytes:
    """The signing key, made on first use, readable only by its owner where the OS allows."""
    path = home / KEY_FILE
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_text(encoding="utf-8").strip().encode()
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(secrets.token_hex(32) + "\n")
    return path.read_text(encoding="utf-8").strip().encode()


def _write_json(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def cmd_approve(steps: list[str]) -> int:
    errors = [e for e in map(step_error, steps) if e] or ([] if steps else ["name at least one step"])
    home = config.settings_home()
    try:
        line = (home / POINTER).read_text(encoding="utf-8").strip()
    except OSError:
        line = ""
    run = Path(line) if line else None
    if run is None or not run.is_absolute() or not (run / "state.json").is_file():
        errors.append(f"no active Gatework run: {home / POINTER} doesn't name a run folder with a state.json")
    if errors:
        for error in errors:
            print(f"ERROR {error}", file=sys.stderr)
        return 2
    state_file = run / "state.json"  # pyright: ignore[reportOptionalOperand] - typed in #486
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"ERROR can't read {state_file}: {e}", file=sys.stderr)
        return 2
    if not isinstance(state, dict):
        print(f"ERROR {state_file} isn't a JSON object", file=sys.stderr)
        return 2
    home.mkdir(parents=True, exist_ok=True)
    now = time.time()
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    until = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now + MAX_AGE_HOURS * 3600))
    state["approvals"] = {"run": str(run), "steps": steps, "at": at, "sig": sign(gate_key(home), str(run), steps, at)}
    _write_json(state_file, state)
    (home / USED_FILE).unlink(missing_ok=True)
    print(f"Approved for {run}. Each step can run once, exactly as written, until {until}:")
    for i, step in enumerate(steps, 1):
        print(f"  {i}. {step}")
    print("Hard stops (force pushes, the default branch, releases, ...) still ask.")
    return 0
