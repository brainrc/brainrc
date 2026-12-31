"""Gate approvals for the guard hooks (#412). Stdlib only; imports nothing from brainrc.

`brainrc gate approve <step>...` records the steps a person approved at a Gatework gate in the
active run's state.json, as `approvals`: {run, steps, at, sig}. sig is an HMAC-SHA256 of the other
three under the key in the settings home (gate.key), so a record the agent wrote or edited by hand
doesn't verify. The guard lets each step through once, as written, in the git checkout that holds
the run, for 24 hours, and notes each use in gate-used.json beside the key. A missing, stale or
unreadable record covers nothing. Hard stops are never covered. guard_secrets.py refuses any tool
call that reads or writes the key or the used list.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shlex
from datetime import datetime, timedelta, timezone
from pathlib import Path

import guard_common

KEY_FILE = "gate.key"
USED_FILE = "gate-used.json"
POINTER = "active-run"
MAX_AGE = timedelta(hours=24)
CLOCK_SKEW = timedelta(minutes=5)


def message(run: str, steps: list[str], at: str) -> bytes:
    """What the signature covers; brainrc/gate.py signs the same bytes."""
    return json.dumps({"at": at, "run": run, "steps": steps}, sort_keys=True, separators=(",", ":")).encode()


def sign(key: bytes, run: str, steps: list[str], at: str) -> str:
    return hmac.new(key, message(run, steps, at), hashlib.sha256).hexdigest()


def _parse_at(at: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else None


class Approval:
    """A verified approval: each step's words, the run's worktree and which steps are used."""

    def __init__(self, home: Path, worktree: Path, steps: list[list[str]], sig: str, used: set[int]):
        self.home, self.worktree, self.steps, self.sig, self.used = home, worktree, steps, sig, used

    def find(self, seg: list[str], where: Path | None, taken: list[int]) -> int | None:
        """The index of an unused approved step that is exactly seg, run inside the worktree."""
        if where is None or not _inside(where, self.worktree):
            return None
        return next(
            (i for i, step in enumerate(self.steps) if step == seg and i not in self.used and i not in taken), None
        )

    def holds(self, where: Path | None) -> bool:
        """The command runs inside the run's checkout, where trusted mode lets tier 2 steps through."""
        return where is not None and _inside(where, self.worktree)

    def use(self, indexes: list[int]) -> bool:
        """Record steps as used; False when that can't be written, so nothing runs unrecorded."""
        used = sorted(self.used | set(indexes))
        try:
            import tempfile  # only when a step is used: importing it costs ms on every call (#430)

            fd, tmp = tempfile.mkstemp(dir=self.home, prefix=".gate-used.")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"sig": self.sig, "used": used}, f)
            os.replace(tmp, self.home / USED_FILE)
        except OSError:
            return False
        self.used = set(used)
        return True


def _inside(path: Path, root: Path) -> bool:
    try:
        Path(os.path.realpath(path)).relative_to(os.path.realpath(root))
    except ValueError:
        return False
    return True


def load(now: datetime | None = None) -> Approval | None:
    """The active run's approval if it verifies and is under 24 hours old, else None."""
    try:
        home = guard_common.settings_home()
        run = Path((home / POINTER).read_text(encoding="utf-8").strip())
        key = (home / KEY_FILE).read_text(encoding="utf-8").strip().encode()
        state = json.loads((run / "state.json").read_text(encoding="utf-8"))
    except (OSError, RuntimeError, ValueError):
        return None
    rec = state.get("approvals") if isinstance(state, dict) else None
    if len(key) < 32 or not run.is_absolute() or not isinstance(rec, dict):
        return None
    steps, at, sig = rec.get("steps"), rec.get("at"), rec.get("sig")
    if not (
        isinstance(steps, list)
        and steps
        and all(isinstance(s, str) for s in steps)
        and isinstance(at, str)
        and isinstance(sig, str)
        and rec.get("run") == str(run)
    ):
        return None
    if not hmac.compare_digest(sign(key, str(run), steps, at), sig):
        return None
    when, now = _parse_at(at), now or datetime.now(timezone.utc)
    if when is None or not (now - MAX_AGE <= when <= now + CLOCK_SKEW):
        return None
    try:
        words = [shlex.split(s) for s in steps]
    except ValueError:
        return None
    try:
        used_rec = json.loads((home / USED_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        used_rec = {}
    except (OSError, ValueError):
        return None  # a used list we can't read might hide a step already run
    used = set(used_rec.get("used", [])) if isinstance(used_rec, dict) and used_rec.get("sig") == sig else set()
    root = next((d for d in run.parents if (d / ".git").exists()), None)
    return Approval(home, root, words, sig, used) if root else None
