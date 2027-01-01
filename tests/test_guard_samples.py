"""Every built-in command rule has samples (#425): one or more commands it must catch and near misses
it must leave alone, in tests/guard_samples.py. SharedGuardRuleCases runs the same samples through
each harness's guard; this checks the table against the hook's own rules. MCP and SECRETS do the same
for the MCP decisions and guard_secrets' Bash checks (#465)."""

import ast
import importlib.util
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "overrides" / "claude" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guard_samples import BUILTIN, MCP, SECRETS  # noqa: E402
from support import rmtree  # noqa: E402

spec = importlib.util.spec_from_file_location("guard_outward_samples", HOOKS / "guard_outward.py")
assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)
secrets_spec = importlib.util.spec_from_file_location("guard_secrets_samples", HOOKS / "guard_secrets.py")
assert secrets_spec is not None and secrets_spec.loader is not None  # a .py path always gets a source loader
secrets = importlib.util.module_from_spec(secrets_spec)
secrets_spec.loader.exec_module(secrets)

# How an mcp-hard reason names its check, in the hook's f-string ({} for a value) and in a reply.
HARD = {"word": r" can (\{\}|\w+) on ", "people": r"the people on it", "sql": r"runs SQL"}


def command_rule_ids() -> set[str]:
    """The ids of the hook's RULES, STEP_RULES and READ_RULES, and of what _segment_reason returns."""
    ids = {rule_id for rule_id, _, _ in hook.RULES} | {rule_id for rule_id, _ in (*hook.STEP_RULES, *hook.READ_RULES)}
    tree = ast.parse((HOOKS / "guard_outward.py").read_text())
    segment = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_segment_reason")
    for node in ast.walk(segment):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            first = node.value.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                ids.add(first.value)
    return ids


def _function(path: Path, name: str) -> ast.FunctionDef:
    return next(
        n for n in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name == name
    )


def mcp_check_ids() -> set[str]:
    """The ask rule ids _mcp_why returns, and mcp-hard:<check> for each reason mcp_hard gives."""
    ids = set()
    for node in ast.walk(_function(HOOKS / "guard_outward.py", "_mcp_why")):
        for const in ast.walk(node) if isinstance(node, ast.Return) else ():
            if (
                isinstance(const, ast.Constant)
                and isinstance(const.value, str)
                and re.fullmatch(r"mcp-[a-z-]+", const.value)
            ):
                ids.add(const.value)
    for node in ast.walk(_function(HOOKS / "guard_outward.py", "mcp_hard")):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.value.values)  # pyright: ignore[reportArgumentType, reportCallIssue] - test code: a wrong type fails the test
            found = [name for name, mark in HARD.items() if re.search(mark, text)]
            ids.add(f"mcp-hard:{found[0]}" if len(found) == 1 else f"mcp-hard:? {text}")
    return ids


def secrets_bash_ids() -> set[str]:
    """The rule ids guard_secrets.decide returns for a Bash call."""
    ids = set()
    for node in ast.walk(_function(HOOKS / "guard_secrets.py", "decide")):
        if isinstance(node, ast.If) and "tool == 'Bash'" in ast.unparse(node.test):
            for ret in ast.walk(ast.Module(body=node.body, type_ignores=[])):
                if isinstance(ret, ast.Return) and isinstance(ret.value, ast.Tuple) and len(ret.value.elts) > 2:
                    ids.add(ret.value.elts[2].value)  # pyright: ignore[reportAttributeAccessIssue] - test code: a wrong type fails the test
    return ids


class BuiltinSamplesTest(unittest.TestCase):
    def test_every_command_rule_has_samples_and_near_misses(self):
        ids = command_rule_ids()
        self.assertGreater(len(ids), 20)
        self.assertEqual(sorted(ids - set(BUILTIN)), [], "rules with no samples in tests/guard_samples.py")
        self.assertEqual(sorted(set(BUILTIN) - ids), [], "samples for rules the hook doesn't have")
        for rule_id, (risky, near) in BUILTIN.items():
            with self.subTest(rule=rule_id):
                self.assertTrue(risky and near, "needs a risky sample and a near miss")

    def test_each_sample_trips_its_own_rule(self):
        for rule_id, (risky, _) in BUILTIN.items():
            for command in risky:
                with self.subTest(rule=rule_id, command=command):
                    found = hook.rule_for(command)
                    self.assertEqual(found and found[0], rule_id)

    def test_each_near_miss_trips_no_rule(self):
        for rule_id, (_, near) in BUILTIN.items():
            for command in near:
                with self.subTest(rule=rule_id, command=command):
                    self.assertIsNone(hook.rule_for(command))


class McpAndSecretsSamplesTest(unittest.TestCase):
    """#465: the MCP decisions and guard_secrets' Bash checks each have samples and near misses."""

    def test_every_check_has_samples_and_near_misses(self):
        for table, ids in ((MCP, mcp_check_ids()), (SECRETS, secrets_bash_ids())):
            with self.subTest(table=sorted(ids)):
                self.assertGreaterEqual(len(ids), 4)
                self.assertEqual(sorted(ids - set(table)), [], "checks with no samples in tests/guard_samples.py")
                self.assertEqual(sorted(set(table) - ids), [], "samples for checks the hook doesn't have")
        for check, (risky, near) in MCP.items():
            self.assertTrue(risky and near, check)
        for rule, (_, risky, near) in SECRETS.items():
            self.assertTrue(risky and near, rule)

    def test_each_mcp_sample_asks_by_its_own_check_and_each_near_miss_passes(self):
        conf, cwd = {"rules": [], "mode": "balanced"}, Path(tempfile.gettempdir())
        for check, (risky, near) in MCP.items():
            rule, _, hard = check.partition(":")
            for tool, args, hints in risky:
                with self.subTest(check=check, tool=tool):
                    found = hook.assess_mcp(tool, conf, cwd, args, hints or {})
                    self.assertEqual(found and found[:2], ("ask", rule))
                    if hard:
                        self.assertRegex(found[3], HARD[hard])
            for tool, args, hints in near:
                with self.subTest(check=check, near_miss=tool):
                    self.assertIsNone(hook.assess_mcp(tool, conf, cwd, args, hints or {}))

    def test_each_secrets_sample_trips_its_own_rule_and_each_near_miss_passes(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, tmp)
        home, repo = tmp / "home", tmp / "repo"
        home.mkdir()
        (repo / ".git").mkdir(parents=True)
        old = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(home)
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))
        for rule, (decision, risky, near) in SECRETS.items():
            for command in risky:
                with self.subTest(rule=rule, command=command):
                    found = secrets.decide("Bash", {"command": command.format(home=home)}, str(repo))
                    self.assertEqual(found and (found[0], found[2]), (decision, rule))
            for command in near:
                with self.subTest(rule=rule, near_miss=command):
                    self.assertIsNone(secrets.decide("Bash", {"command": command.format(home=home)}, str(repo)))


if __name__ == "__main__":
    unittest.main()
