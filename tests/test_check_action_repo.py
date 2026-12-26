"""The check action as GitHub Marketplace lists it (#326): examples/check-action, rendered by
scripts/check_action_repo.py and pushed by release.yml's `check-action` job to its own repository.
The stdlib has no YAML parser, so the files are read as text, as tests/test_check_action.py does."""
import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_action_repo", REPO / "scripts" / "check_action_repo.py")
car = importlib.util.module_from_spec(spec)
sys.modules["check_action_repo"] = car
spec.loader.exec_module(car)

SHA = "0123456789abcdef0123456789abcdef01234567"


def job(text: str, name: str) -> str:
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


class RenderTest(unittest.TestCase):
    def test_one_step_pinned_to_the_release_commit(self):
        action = car.render(SHA, "1.2.3")["action.yml"]
        self.assertNotRegex(action, r"\{\{(sha|version)\}\}")
        self.assertIn("using: composite", action)
        self.assertEqual(re.findall(r"^\s+uses: (.*)$", action, re.M),
                         [f"brainrc/brainrc/.github/actions/check@{SHA} # v1.2.3"])

    def test_it_passes_every_input_and_the_output_through(self):
        action = car.render(SHA, "1.2.3")["action.yml"]
        for name in car.inputs(car.CORE.read_text(encoding="utf-8")):
            with self.subTest(input=name):
                self.assertIn(f"        {name}: ${{{{ inputs.{name} }}}}\n", action)
        self.assertIn("value: ${{ steps.check.outputs.exit-code }}", action)
        self.assertIn("exit-code:", car.CORE.read_text(encoding="utf-8"))

    def test_marketplace_needs_a_name_description_and_branding(self):
        action = car.render(SHA, "1.2.3")["action.yml"]
        for key in ("name: brainrc check\n", "description: ", "branding:\n  icon: ", "  color: "):
            self.assertIn(key, action)
        self.assertLessEqual(len(re.search(r"^description: (.*)$", action, re.M)[1]), 125)

    def test_the_readme_names_the_version_and_the_license_is_brainrcs(self):
        files = car.render(SHA, "1.2.3")
        self.assertEqual(sorted(files), ["LICENSE", "README.md", "action.yml"])
        self.assertIn("brainrc/check-action@v1.2.3", files["README.md"])
        self.assertNotRegex(files["README.md"], r"\{\{(sha|version)\}\}")
        self.assertEqual(files["LICENSE"], (REPO / "LICENSE").read_text(encoding="utf-8"))

    def test_it_refuses_a_short_sha_or_a_bad_version(self):
        for sha, version in (("abc123", "1.2.3"), (SHA, "v1.2.3"), (SHA.upper(), "1.2.3")):
            with self.subTest(sha=sha, version=version), self.assertRaises(ValueError):
                car.render(sha, version)

    def test_a_rerun_of_an_older_release_leaves_a_newer_one(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.assertFalse(car.holds_newer(folder, "1.2.3"))  # nothing there yet
            (folder / "action.yml").write_text(car.render(SHA, "1.10.0")["action.yml"], encoding="utf-8")
            self.assertTrue(car.holds_newer(folder, "1.9.9"))
            self.assertFalse(car.holds_newer(folder, "1.10.0"))
            self.assertFalse(car.holds_newer(folder, "2.0.0"))
            script = [sys.executable, str(REPO / "scripts/check_action_repo.py"), "--holds-newer", d, "--version"]
            self.assertEqual(subprocess.run(script + ["1.9.9"]).returncode, 0)
            self.assertEqual(subprocess.run(script + ["1.10.1"]).returncode, 1)

    def test_the_template_matches_the_core_actions_inputs(self):
        self.assertEqual(car.drift(), [])

    def test_the_script_writes_the_files(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([sys.executable, str(REPO / "scripts/check_action_repo.py"), "--sha", SHA, "--version",
                            "1.2.3", "--out", d], check=True)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["LICENSE", "README.md", "action.yml"])
        r = subprocess.run([sys.executable, str(REPO / "scripts/check_action_repo.py"), "--sha", "abc", "--version",
                            "1.2.3", "--out", "unused"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.job = job((REPO / ".github/workflows/release.yml").read_text(encoding="utf-8"), "check-action")

    def test_the_job_runs_after_the_release_from_its_commit(self):
        self.assertIn("needs: [release]", self.job)
        self.assertIn("environment: release", self.job)
        self.assertIn("ref: ${{ needs.release.outputs.sha }}", self.job)
        self.assertIn('scripts/check_action_repo.py --sha "$SHA" --version "$VERSION"', self.job)

    def test_it_skips_without_the_token_and_keeps_it_out_of_urls(self):
        self.assertIn("::notice title=Check action not updated::", self.job)
        self.assertIn('git clone --depth 1 "https://github.com/${TARGET}.git"', self.job)
        self.assertNotRegex(self.job, r"https://[^\s\"]*TOKEN")
        self.assertIn("GIT_CONFIG_VALUE_0: \"\"", self.job)

    def test_inputs_reach_the_shell_only_through_env(self):
        for run in re.findall(r"run: \|\n((?:          .*\n)+)", self.job) + re.findall(r"run: (\S.*)\n", self.job):
            self.assertNotIn("${{", run)

    def test_every_step_is_safe_to_rerun(self):
        for guard in ("git diff --cached --quiet", "git ls-remote --exit-code --tags origin",
                      'gh api "repos/${TARGET}/releases/tags/v${VERSION}"',
                      '--holds-newer "$RUNNER_TEMP/action" --version "$VERSION"'):
            self.assertIn(guard, self.job)
        # the newer-version check runs before the job changes into the clone, where scripts/ isn't
        self.assertLess(self.job.index("--holds-newer"), self.job.index('cd "$RUNNER_TEMP/action"'))

    def test_the_messages_say_where_the_secret_goes_and_what_to_do(self):
        self.assertIn("in environment release (not as a repository secret", self.job)
        self.assertIn("create it with a first commit on main", self.job)
        self.assertIn("CHECK_ACTION_TOKEN expires", self.job)


if __name__ == "__main__":
    unittest.main()
