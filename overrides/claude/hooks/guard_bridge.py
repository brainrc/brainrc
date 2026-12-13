"""Runs core's guards for another harness's hook (Cursor, Codex, Antigravity, E11 #116; and E31's).

Each adapter turns its harness's event into Claude Code calls, (guard, tool name, tool input), and
asks decide() what the guards make of them where the command runs (cwd), which is what a pack's
[scope] needs. The guards stay the one evaluator, so every harness gets the same core rules, the
same pack [[guard.deny]] and [[guard.ask]] rules from $BRAINRC_HOME/guard-rules.json, and the same
unwrapping of `bash -c` and `$(...)`. A guard that can't run, or replies with something it can't
read, counts as no objection, as a broken Claude Code hook does.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTWARD, SECRETS = "guard_outward.py", "guard_secrets.py"


def harness() -> str:
    """The tool this hook runs for, for the guard's decision log: the adapter's folder
    (overrides/<tool>/hooks/guard.py), whether linked, copied or in a plugin."""
    return os.environ.get("BRAINRC_GUARD_HARNESS") or Path(sys.argv[0]).resolve().parent.parent.name


def objection(guard: str, tool: str, tool_input: dict, cwd: str | None) -> tuple[str, str] | None:
    """(decision, reason) when the guard asks, denies or allows, else None."""
    payload = {"tool_name": tool, "tool_input": tool_input}
    if cwd:
        payload["cwd"] = cwd
    try:
        run = subprocess.run([sys.executable, str(HERE / guard)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=5,
                             env={**os.environ, "BRAINRC_GUARD_HARNESS": harness()})
        decision = json.loads(run.stdout).get("hookSpecificOutput", {}) if run.stdout.strip() else {}
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None
    if run.returncode != 0 or not isinstance(decision, dict):
        return None
    if decision.get("permissionDecision") in ("ask", "deny", "allow"):
        return decision["permissionDecision"], str(decision.get("permissionDecisionReason")
                                                    or "brainrc's guard objected.")
    return None


def verdict(calls: list[tuple[str, str, dict]], cwd: str | None) -> tuple[str, str] | None:
    """What the guards make of the calls: the first deny, else the first ask, else an allow when a
    guard allowed one (a tier 1 step such as a push of your own branch, or an allow rule) and none
    objected, else None (no opinion: the harness's own approval decides)."""
    ask = allow = None
    for guard, tool, tool_input in calls:
        found = objection(guard, tool, tool_input, cwd)
        if found and found[0] == "deny":
            return found
        if found and found[0] == "ask":
            ask = ask or found
        elif found:
            allow = allow or found
    return ask or allow


def decide(calls: list[tuple[str, str, dict]], cwd: str | None) -> tuple[str, str] | None:
    """The strongest objection across calls: the first deny, else the first ask, else None."""
    found = verdict(calls, cwd)
    return found if found and found[0] != "allow" else None


def blocked(decision: str, reason: str, harness: str) -> str:
    """What the model and the user read when a harness that can't ask blocks the call instead."""
    if decision == "deny":
        return reason
    return (f"{reason} {harness} can't reliably ask for approval here, so this is blocked; "
            "ask the user to run it themselves.")


def shell_calls(command: str) -> list[tuple[str, str, dict]]:
    """A shell command, for both guards."""
    bash = {"command": command}
    return [(OUTWARD, "Bash", bash), (SECRETS, "Bash", bash)]


def read_call(path: str) -> list[tuple[str, str, dict]]:
    """Reading a file, for the secrets guard."""
    return [(SECRETS, "Read", {"file_path": path})] if path else []


def write_call(path: str, text: str) -> list[tuple[str, str, dict]]:
    """Writing text to a file, or into one, for the secrets guard."""
    return [(SECRETS, "Write", {"file_path": path, "content": text})] if path else []


def mcp_call(server: str, tool: str, tool_input: dict) -> list[tuple[str, str, dict]]:
    """An MCP tool, named as Claude Code names it (mcp__<server>__<tool>), for the outward guard."""
    return [(OUTWARD, f"mcp__{server}__{tool}", tool_input)] if server and tool else []


def config_servers(files: list[Path], key: str = "mcpServers") -> set[str]:
    """The MCP server names in a tool's JSON config files, those that exist and parse."""
    names: set[str] = set()
    for f in files:
        try:
            data = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        servers = data.get(key) if isinstance(data, dict) else None
        if isinstance(servers, dict):
            names.update(servers)
    return names


def split_mcp(rest: str, servers: set[str]) -> tuple[str, str]:
    """A flat `<server>_<tool>` (after the tool's `mcp_` prefix) as (server, tool). A server's name
    may hold `_` itself, so the longest configured name that fits wins; else it splits at the first."""
    fits = [s for s in servers if rest.startswith(s + "_") and len(rest) > len(s) + 1]
    if fits:
        server = max(fits, key=len)
        return server, rest[len(server) + 1:]
    server, _, tool = rest.partition("_")
    return server, tool


def home_dir(env: str, default: str) -> Path:
    """A tool's home folder: $env when set (KIRO_HOME), else default under ~."""
    return Path(os.environ.get(env) or Path.home() / default)
