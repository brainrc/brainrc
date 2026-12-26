"""Tests for scripts/check_tutorial.py: parsing, doc coupling, and an end-to-end run."""

import contextlib
import importlib.util
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "tutorial.md"

spec = importlib.util.spec_from_file_location("check_tutorial", REPO / "scripts" / "check_tutorial.py")
assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
check_tutorial = importlib.util.module_from_spec(spec)
sys.modules["check_tutorial"] = check_tutorial
spec.loader.exec_module(check_tutorial)


sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_brainrc import default_pack_env  # noqa: E402
from support import rmtree, stub_command  # noqa: E402

# Stand-ins for uv and uvx that run the checkout copy check_tutorial makes at ~/brainrc, so the
# real README's quickstart runs offline here; CI runs it with real uv on a wheel of the checkout.
UVX = """import os, subprocess, sys
assert sys.argv[1] == "brainrc", sys.argv
script = os.path.join(os.environ["HOME"], "brainrc", "scripts", "brainrc.py")
sys.exit(subprocess.call([sys.executable, script, *sys.argv[2:]]))"""
UV = """import os, sys
assert sys.argv[1:] == ["tool", "install", "brainrc"], sys.argv
bin_dir = os.path.join(os.environ["HOME"], ".local", "bin")
os.makedirs(bin_dir, exist_ok=True)
path = os.path.join(bin_dir, "brainrc")
with open(path, "w") as f:
    f.write("#!" + sys.executable + "\\n" + "import os, subprocess, sys\\n"
            "script = os.path.join(os.environ['HOME'], 'brainrc', 'scripts', 'brainrc.py')\\n"
            "sys.exit(subprocess.call([sys.executable, script, *sys.argv[1:]]))\\n")
os.chmod(path, 0o755)"""


def setUpModule():
    """The tutorial's `apply` fetches the default pack: serve it from the offline stand-in."""
    env = default_pack_env()
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    unittest.addModuleCleanup(
        lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()]
    )


def run_main(args: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check_tutorial.main(args)
    return code, out.getvalue()


class StepsTest(unittest.TestCase):
    def test_real_doc_has_steps_1_to_4(self):
        found = check_tutorial.steps(DOC.read_text(encoding="utf-8"))
        self.assertEqual(sorted(found), [1, 2, 3, 4])

    def test_step_blocks_come_from_the_doc(self):
        found = check_tutorial.steps(DOC.read_text(encoding="utf-8"))
        self.assertIn("new pack myteam", found[2])
        self.assertIn("validate --pack", found[3])
        self.assertNotIn("git clone", found[1])
        self.assertIn("scripts/brainrc.py validate", found[1])

    def test_missing_step_fails(self):
        text = DOC.read_text(encoding="utf-8").replace("## 3. Add a domain skill", "## 9. Add a domain skill")
        with self.assertRaises(ValueError) as cm:
            check_tutorial.steps(text)
        self.assertIn("3", str(cm.exception))


class DocCouplingTest(unittest.TestCase):
    """AC6: the commands come from the doc, so editing the doc changes the result."""

    def edited(self, old: str, new: str) -> str:
        text = DOC.read_text(encoding="utf-8")
        self.assertIn(old, text)
        d = tempfile.mkdtemp(prefix="tut-test-")
        self.addCleanup(rmtree, d, True)
        p = Path(d, "tutorial.md")
        p.write_text(text.replace(old, new), encoding="utf-8")
        return str(p)

    def test_changed_command_fails_naming_step(self):
        code, out = run_main(["--doc", self.edited("validate --pack ~", "validate --pak ~")])
        self.assertEqual(code, 1)
        self.assertIn("step 3", out)

    def test_changed_heading_fails_parsing(self):
        code, out = run_main(["--doc", self.edited("## 3. Add a domain skill", "## 9. Add a domain skill")])
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)

    def test_missing_documented_output_fails(self):
        code, out = run_main(
            ["--doc", self.edited("| grep 'Everything in sync.'", "| grep 'Everything in sync.' >/dev/null; echo hi")]
        )
        self.assertEqual(code, 1)
        self.assertIn("step 4", out)


class EndToEndTest(unittest.TestCase):
    """AC5: the real tutorial passes, without writing to the real checkout or HOME."""

    def test_real_doc_passes_and_stays_sandboxed(self):
        local = REPO / "packs.local.toml"
        existed = local.exists()
        with tempfile.TemporaryDirectory(prefix="tut-home-") as fake_home:
            old = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
            os.environ["HOME"] = os.environ["USERPROFILE"] = fake_home
            try:
                code, out = run_main([])
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            self.assertEqual(code, 0, out)
            for n in (1, 2, 3, 4):
                self.assertIn(f"PASS step {n}", out)
            self.assertEqual(os.listdir(fake_home), [], "script wrote into the caller's HOME")
        self.assertEqual(local.exists(), existed, "script wrote packs.local.toml into the real checkout")


README_FIXTURE = """# brainrc

## Quickstart

```bash
git clone https://example.invalid/brainrc.git ~/brainrc
cd ~/brainrc
python3 scripts/brainrc.py status
python3 scripts/brainrc.py apply
python3 scripts/brainrc.py status
```

## Install

```bash
echo not-the-quickstart
```
"""


class ReadmeParseTest(unittest.TestCase):
    def test_first_bash_block_under_quickstart_without_clone(self):
        found = check_tutorial.parse_readme(README_FIXTURE)
        self.assertEqual(list(found), [1])
        title, block = found[1]
        self.assertEqual(title, "quickstart")
        self.assertNotIn("git clone", block)
        self.assertEqual(block.count("scripts/brainrc.py"), 3)
        self.assertNotIn("not-the-quickstart", block)

    def test_missing_section_raises(self):
        with self.assertRaises(ValueError):
            check_tutorial.parse_readme(README_FIXTURE.replace("## Quickstart", "## Start"))

    def test_section_without_bash_block_raises(self):
        with self.assertRaises(ValueError):
            check_tutorial.parse_readme(README_FIXTURE.replace("```bash", "```text", 1))

    def test_expected_patterns_are_stable_lines(self):
        self.assertEqual(
            check_tutorial.EXPECTED_README[1],
            [re.escape("Dry run. Run `apply` to write."), re.escape("Everything in sync.")],
        )


class ReadmeCheckTest(unittest.TestCase):
    def readme(self, text: str) -> str:
        d = tempfile.mkdtemp(prefix="readme-test-")
        self.addCleanup(rmtree, d, True)
        p = Path(d, "README.md")
        p.write_text(text, encoding="utf-8")
        return str(p)

    def run_readme(self, text: str, path: str | None = None) -> tuple[int, str]:
        with tempfile.TemporaryDirectory(prefix="readme-home-") as fake_home:
            old = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "PATH")}
            os.environ["HOME"] = os.environ["USERPROFILE"] = fake_home
            if path:
                os.environ["PATH"] = os.pathsep.join([path, old["PATH"] or ""])
            try:
                code, out = run_main(["--readme", self.readme(text)])
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            self.assertEqual(os.listdir(fake_home), [], "script wrote into the caller's HOME")
        return code, out

    def test_fixture_passes(self):
        code, out = self.run_readme(README_FIXTURE)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS step 1 quickstart", out)

    def test_broken_command_fails(self):
        code, out = self.run_readme(README_FIXTURE.replace("apply", "aply"))
        self.assertEqual(code, 1)
        self.assertIn("FAIL step 1 quickstart", out)

    def test_missing_documented_output_fails(self):
        code, out = self.run_readme(README_FIXTURE.replace("python3 scripts/brainrc.py status\n```", "echo done\n```"))
        self.assertEqual(code, 1)
        self.assertIn("output missing", out)

    def test_missing_section_is_a_fail_line(self):
        code, out = self.run_readme("# brainrc\n")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)

    @unittest.skipIf(os.name == "nt", "the uv stand-ins are POSIX scripts run from bash")
    def test_real_readme_passes_and_stays_sandboxed(self):
        bin_dir = tempfile.mkdtemp(prefix="readme-bin-")
        self.addCleanup(rmtree, bin_dir, True)
        stub_command(bin_dir, "uvx", UVX)
        stub_command(bin_dir, "uv", UV)
        code, out = self.run_readme((REPO / "README.md").read_text(encoding="utf-8"), path=bin_dir)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS step 1 quickstart", out)

    @unittest.skipIf(os.name == "nt", "the uv stand-ins are POSIX scripts run from bash")
    def test_a_brainrc_already_on_path_does_not_hide_a_failed_install(self):
        bin_dir, stray = tempfile.mkdtemp(prefix="readme-bin-"), tempfile.mkdtemp(prefix="stray-bin-")
        self.addCleanup(rmtree, bin_dir, True)
        self.addCleanup(rmtree, stray, True)
        stub_command(bin_dir, "uvx", UVX)
        stub_command(bin_dir, "uv", "pass")  # "installs" nothing
        stub_command(
            stray,
            "brainrc",
            UVX.replace('assert sys.argv[1] == "brainrc", sys.argv\n', "").replace("sys.argv[2:]", "sys.argv[1:]"),
        )  # a working brainrc from elsewhere
        code, out = self.run_readme(
            (REPO / "README.md").read_text(encoding="utf-8"), path=os.pathsep.join([stray, bin_dir])
        )
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL step 1 quickstart", out)

    @unittest.skipIf(os.name == "nt", "the uv stand-ins are POSIX scripts run from bash")
    def test_uv_next_to_a_pip_installed_brainrc_still_runs(self):
        bin_dir = tempfile.mkdtemp(prefix="readme-bin-")  # as in CI: pip puts brainrc beside uv
        self.addCleanup(rmtree, bin_dir, True)
        stub_command(bin_dir, "uvx", UVX)
        stub_command(bin_dir, "uv", UV)
        stub_command(bin_dir, "brainrc", "import sys; sys.exit(3)")
        code, out = self.run_readme((REPO / "README.md").read_text(encoding="utf-8"), path=bin_dir)
        self.assertEqual(code, 0, out)

    def test_the_guard_hides_brainrc_but_not_its_neighbours(self):
        d = Path(tempfile.mkdtemp(prefix="guard-"))
        self.addCleanup(rmtree, d, True)
        guard = check_tutorial.guard_dir(d)
        self.assertEqual(sorted(os.listdir(guard)), ["brainrc"])  # uvx next to a pip brainrc stays

    @unittest.skipIf(os.name == "nt", "the block is a bash command")
    def test_run_drops_outside_settings_and_adds_extra_env(self):
        old = os.environ.get("UV_INDEX_URL")
        os.environ["UV_INDEX_URL"] = "https://index.acme.example/simple"
        self.addCleanup(
            lambda: os.environ.pop("UV_INDEX_URL") if old is None else os.environ.__setitem__("UV_INDEX_URL", old)
        )
        block = 'echo "index=${UV_INDEX_URL:-none} links=$UV_FIND_LINKS home=$HOME"'
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok = check_tutorial.run(
                {1: ("env", block)},
                {1: [r"index=none links=/\S+wheels home=/"]},
                in_home=True,
                extra_env=check_tutorial.local_wheels("wheels"),
            )
        self.assertTrue(ok, out.getvalue())

    def test_find_links_installs_from_local_wheels_offline(self):
        env = check_tutorial.local_wheels("wheels")
        self.assertEqual(env["UV_OFFLINE"], "1")
        self.assertEqual(env["PIP_NO_INDEX"], "1")
        self.assertEqual(env["UV_FIND_LINKS"], env["PIP_FIND_LINKS"])
        self.assertTrue(Path(env["UV_FIND_LINKS"]).is_absolute())


class RealReadmeTest(unittest.TestCase):
    """AC4/AC5/AC9: the checked patterns appear in the README transcript, which leaks nothing."""

    text = (REPO / "README.md").read_text(encoding="utf-8")

    def test_expected_output_is_shown_in_the_readme(self):
        for pattern in check_tutorial.EXPECTED_README[1]:
            self.assertRegex(self.text, pattern)

    def test_quickstart_previews_with_uvx_then_installs_and_applies(self):
        block = check_tutorial.parse_readme(self.text)[1][1]
        cmds = [l.split("#")[0].strip() for l in block.splitlines() if l.strip()]
        self.assertEqual(cmds, ["uvx brainrc status", "uv tool install brainrc", "brainrc apply", "brainrc status"])
        self.assertIn("pipx install brainrc", block)
        self.assertNotIn("git clone", block)

    def test_no_absolute_home_paths_or_emails(self):
        for bad in ("/home/", "/Users/", "/root/"):
            self.assertNotIn(bad, self.text)
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", self.text))

    def test_at_most_100_lines(self):
        self.assertLessEqual(len(self.text.splitlines()), 100)

    def test_lead_precedes_gatework_and_names_five_tools(self):
        lead = " ".join(self.text.split("\n## ", 1)[0].split())
        for name in ("Claude Code", "Codex CLI", "OpenCode", "Antigravity CLI", "Cursor"):
            self.assertIn(name, lead)
        self.assertIn("docs/capabilities.md", lead)
        self.assertLess(self.text.index("Quickstart"), self.text.index("## Gatework"))
        self.assertLess(self.text.index("## Install"), self.text.index("## Gatework"))


if __name__ == "__main__":
    unittest.main()
