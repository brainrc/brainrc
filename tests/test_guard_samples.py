"""Every built-in command rule has samples (#425): one or more commands it must catch and near misses
it must leave alone, in tests/guard_samples.py. SharedGuardRuleCases runs the same samples through
each harness's guard; this checks the table against the hook's own rules. MCP tools have their own
evaluator and tests (tests/test_hooks.py)."""
import ast
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "overrides" / "claude" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guard_samples import BUILTIN  # noqa: E402

spec = importlib.util.spec_from_file_location("guard_outward_samples", HOOKS / "guard_outward.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def command_rule_ids() -> set[str]:
    """The ids of the hook's RULES and STEP_RULES, and of what _segment_reason returns."""
    ids = {rule_id for rule_id, _, _ in hook.RULES} | {rule_id for rule_id, _ in hook.STEP_RULES}
    tree = ast.parse((HOOKS / "guard_outward.py").read_text())
    segment = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_segment_reason")
    for node in ast.walk(segment):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            first = node.value.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                ids.add(first.value)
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


if __name__ == "__main__":
    unittest.main()
