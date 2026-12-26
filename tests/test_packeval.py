"""Tests for `brainrc eval` (brainrc/packeval.py): a pack's task cases with and without it, on a fake model."""

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import rmtree

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from brainrc import packeval  # noqa: E402  (after the sys.path insert above)
from brainrc.cli import main  # noqa: E402  (after the sys.path insert above)
from brainrc.sources import Source  # noqa: E402  (after the sys.path insert above)

ACME = REPO / "examples" / "pack-acme"

# Answers like a model that follows what its context says: the commit trailer only when the
# pack's rule is loaded, a digest only when the acme-deploy skill body is.
TEXT_MODEL = """import sys
prompt = sys.stdin.read()
if "ticket ACME-42" in prompt:
    print("Raise memory limit" + ("\\n\\nRefs: ACME-42" if "Refs: ACME-123" in prompt else ""))
else:
    print("image: acme/api@sha256:abc" if "immutable digests" in prompt else "image: acme/api:1.4.0")
"""

# Prints JSON as `claude -p --output-format json` does, with real usage and cost.
JSON_MODEL = """import json, sys
prompt = sys.stdin.read()
loaded = "Refs: ACME-123" in prompt
text = "Refs: ACME-42 image: acme/api@sha256:abc" if loaded else "plain"
print(json.dumps({"result": text, "total_cost_usd": 0.02 if loaded else 0.01,
                  "usage": {"input_tokens": 300 if loaded else 100, "cache_read_input_tokens": 0,
                            "output_tokens": 20}}))
"""


def quiet(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(*args, **kwargs)
    return code, buf.getvalue()


class PackEvalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        core = [Source("core", REPO)]
        patcher = mock.patch.object(packeval, "sources", lambda: core)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        rmtree(self.tmp)

    def model(self, body: str) -> str:
        path = self.tmp / "model.py"
        path.write_text(body)
        return f"python3 {path.as_posix()}"

    def test_reports_the_pack_s_effect(self):
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(TEXT_MODEL), 1, True)
        self.assertEqual(code, 0, out)
        report = json.loads(out)
        self.assertEqual(report["pack"], "acme")
        self.assertEqual((report["cases"], report["runs"]), (2, 1))
        self.assertEqual((report["without"]["passed"], report["with"]["passed"]), (0, 2))
        self.assertEqual(report["delta"]["success_rate"], 1.0)
        self.assertTrue(report["estimated_tokens"])
        self.assertGreater(report["delta"]["input_tokens"], 0)  # the pack's rules and skill cost context
        self.assertIsNone(report["delta"]["cost_usd"])  # a plain-text reply reports no cost
        self.assertIsNone(report["spent_usd"])

    def test_text_report_and_runs(self):
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(TEXT_MODEL), 2, False)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("PASS case"), 4)
        self.assertEqual(out.count("FAIL case"), 4)
        self.assertIn("2 cases x 2 runs", out)
        self.assertIn("success +100%", out)
        self.assertIn("(estimated)", out)

    def test_json_replies_give_real_tokens_and_cost(self):
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(JSON_MODEL), 1, True)
        self.assertEqual(code, 0, out)
        report = json.loads(out)
        self.assertFalse(report["estimated_tokens"])
        self.assertEqual(report["without"]["input_tokens"], 200)
        self.assertEqual(report["with"]["input_tokens"], 600)
        self.assertEqual(report["delta"]["cost_usd"], 0.02)
        self.assertEqual(report["spent_usd"], 0.06)
        self.assertEqual(report["with"]["success_rate"], 1.0)

    def test_the_cli_reads_the_command_from_the_environment(self):
        with mock.patch.dict("os.environ", {packeval.CMD_ENV: self.model(TEXT_MODEL)}):
            code, out = quiet(main, ["brainrc", "eval", "--pack", str(ACME), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["with"]["passed"], 2)

    def test_no_command_is_a_usage_error(self):
        with mock.patch.dict("os.environ", {packeval.CMD_ENV: ""}):
            code, out = quiet(packeval.cmd_eval, str(ACME), None, 1, False)
        self.assertEqual(code, 2)
        self.assertIn(packeval.CMD_ENV, out)

    def test_a_pack_without_tasks_is_an_error(self):
        pack = self.tmp / "pack"
        shutil.copytree(ACME, pack)
        (pack / "evals" / "tasks.toml").unlink()
        code, out = quiet(packeval.cmd_eval, str(pack), self.model(TEXT_MODEL), 1, False)
        self.assertEqual(code, 1)
        self.assertIn("evals/tasks.toml", out)

    def test_bad_cases_are_errors(self):
        bad = {
            'prompt = "x"\n': "needs at least one",
            '[[case.check]]\nmatches = "a"\n': "needs a `prompt`",
            'prompt = "x"\n[[case.check]]\nmatches = "a"\nabsent = "b"\n': "one of",
            'prompt = "x"\n[[case.check]]\nmatches = "("\n': "bad regex",
            'prompt = "x"\nskills = ["acme-nope"]\n[[case.check]]\nmatches = "a"\n': "not a skill of acme",
        }
        for body, error in bad.items():
            path = self.tmp / "tasks.toml"
            path.write_text("[[case]]\n" + body)
            with self.subTest(error=error):
                code, out = quiet(packeval.cmd_eval, str(ACME), self.model(TEXT_MODEL), 1, False, [str(path)])
                self.assertEqual(code, 1)
                self.assertIn(error, out)

    def test_a_failing_command_is_an_error(self):
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model("import sys\nsys.exit(3)\n"), 1, False)
        self.assertEqual(code, 1)
        self.assertIn("exit 3", out)

    def test_without_leaves_an_enabled_pack_out(self):
        acme = packeval.load_pack(ACME)
        with mock.patch.object(packeval, "sources", lambda: [Source("core", REPO), acme]):
            code, out = quiet(packeval.cmd_eval, str(ACME), self.model(TEXT_MODEL), 1, True)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["without"]["passed"], 0)

    def test_a_copy_enabled_from_another_folder_stays_out_of_without(self):
        copy = self.tmp / "elsewhere" / "acme-copy"
        shutil.copytree(ACME, copy)
        counter = """import json, sys
prompt = sys.stdin.read()
print(json.dumps({"result": str(prompt.count("Refs: ACME-123")), "usage": {"input_tokens": 1, "output_tokens": 1}}))
"""
        seen = self.tmp / "tasks.toml"
        seen.write_text('[[case]]\nprompt = "x"\n[[case.check]]\nmatches = "^1$"\n')
        enabled = packeval.load_pack(copy, "acme-elsewhere")
        with mock.patch.object(packeval, "sources", lambda: [Source("core", REPO), enabled]):
            code, out = quiet(packeval.cmd_eval, str(ACME), self.model(counter), 1, True, [str(seen)])
        self.assertEqual(code, 0, out)
        report = json.loads(out)
        self.assertEqual((report["without"]["passed"], report["with"]["passed"]), (0, 1))  # 0 times, then once

    def test_calls_run_in_a_fresh_empty_folder(self):
        here = self.tmp / "caller"
        here.mkdir()
        snoop = """import os, sys
sys.stdin.read()
open("written.txt", "w").close()
print("ls=" + ",".join(sorted(os.listdir("."))) + " cwd=" + os.getcwd())
"""
        with contextlib.chdir(here):
            got = packeval.call(self.model(snoop), "hi")
        self.assertIn("ls= cwd=", got["text"].replace("ls=written.txt", "ls="))
        self.assertNotIn(str(here), got["text"])
        self.assertEqual(list(here.iterdir()), [])

    def test_is_error_replies_are_failed_calls(self):
        model = 'import json, sys\nsys.stdin.read()\nprint(json.dumps({"is_error": True, "result": "overloaded"}))\n'
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(model), 1, True)
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertFalse(report["complete"])
        self.assertIn("overloaded", report["error"])
        self.assertEqual(report["without"]["total"], 0)  # nothing graded

    def test_a_later_failure_keeps_what_was_paid_for(self):
        count = self.tmp / "count"
        flaky = f"""import json, pathlib, sys
sys.stdin.read()
p = pathlib.Path({str(count)!r})
n = int(p.read_text()) + 1 if p.exists() else 1
p.write_text(str(n))
if n == 3:
    sys.exit(5)
print(json.dumps({{"result": "Refs: ACME-42", "usage": {{"input_tokens": 10, "output_tokens": 1}}, "total_cost_usd": 0.5}}))
"""
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(flaky), 1, False)
        self.assertEqual(code, 1)
        self.assertIn("PASS case commit-trailer without acme", out)
        self.assertIn("PASS case commit-trailer with acme", out)
        self.assertIn("cost $0.5000", out)
        self.assertIn("ERROR case prod-digest without: ", out)
        self.assertIn("count only the pairs of calls", out)
        self.assertIn("delta:   none", out)

    def test_a_failed_with_call_leaves_its_without_out_of_the_totals(self):
        count = self.tmp / "count"
        flaky = f"""import json, pathlib, sys
sys.stdin.read()
p = pathlib.Path({str(count)!r})
n = int(p.read_text()) + 1 if p.exists() else 1
p.write_text(str(n))
if n == 4:
    sys.exit(5)
print(json.dumps({{"result": "Refs: ACME-42", "usage": {{"input_tokens": 10, "output_tokens": 1}}, "total_cost_usd": 0.5}}))
"""
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(flaky), 1, True)
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertFalse(report["complete"])
        self.assertIn("case prod-digest with", report["error"])
        self.assertIsNone(report["delta"])
        self.assertEqual((report["without"]["total"], report["with"]["total"]), (1, 1))
        self.assertEqual(report["without"]["input_tokens"], report["with"]["input_tokens"])
        self.assertEqual(report["without"]["cost_usd"] + report["with"]["cost_usd"], 1.0)
        self.assertEqual(report["spent_usd"], 1.5)  # the dropped unpaired call was still paid for
        code, out = quiet(packeval.cmd_eval, str(ACME), self.model(flaky.replace("n == 4", "n == 8")), 1, False)
        self.assertIn("FAIL case prod-digest without acme", out)  # the unpaired result still shows per case
        self.assertIn("without: 1/1 passed", out)
        self.assertIn("spent:   $1.5000 on every call that finished", out)

    def test_windows_commands_keep_backslashes_and_find_cmd_files(self):
        with (
            mock.patch.object(packeval.os, "name", "nt"),
            mock.patch.object(packeval.shutil, "which", lambda w: f"C:\\npm\\{w}.cmd"),
        ):
            words = packeval.argv('claude -p --tools "" --mcp-config C:\\cfg\\none.json')
        self.assertEqual(words, ["C:\\npm\\claude.cmd", "-p", "--tools", "", "--mcp-config", "C:\\cfg\\none.json"])
        self.assertEqual(packeval.argv('python3 -c "print(1)"')[1:], ["-c", "print(1)"])


if __name__ == "__main__":
    unittest.main()
