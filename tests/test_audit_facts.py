"""`brainrc audit-facts` (#154): claims from a pack's dated facts, sorted into TRUE, FALSE and
UNVERIFIED by read-only check commands. Every check here is a local script: no network."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_brainrc import REPO, TempRepoCase, brainrc, quiet  # noqa: E402

from brainrc import audit_facts, cli  # noqa: E402
from brainrc.sources import Source, load_pack  # noqa: E402

ACME = REPO / "examples/pack-acme"
# The fixture's source of truth: what exists, and what is known to be gone. Anything else: exit 3.
CHECK = '''import sys
from pathlib import Path
claim = sys.argv[1]
with open("checked.log", "a") as log:
    log.write(claim + "\\n")
if claim in Path("known.txt").read_text().split():
    sys.exit(0)
if claim in Path("gone.txt").read_text().split():
    print("HTTP 404: Not Found")
    sys.exit(1)
sys.exit(3)
'''


class AcmeFixture(TempRepoCase):
    """A copy of examples/pack-acme whose claims are checked by a local script."""

    claims = '''
[[claims]]
name = "repository"
pattern = '`(acme/[a-z0-9-]+)`'
check = ["{python}", "check.py", "{claim}"]
false_output = "HTTP 404"

[[claims]]
name = "host"
pattern = '`((?:[a-z0-9-]+\\.)*acme\\.example\\.net)`'
check = ["{python}", "check.py", "{claim}"]
'''

    def setUp(self):
        super().setUp()
        shutil.copy2(REPO / "VERSION", self.repo / "VERSION")
        shutil.copy2(REPO / "CHANGELOG.md", self.repo / "CHANGELOG.md")
        self.pack = Path(tempfile.mkdtemp()).resolve() / "pack-acme"
        self.addCleanup(shutil.rmtree, self.pack.parent, True)
        shutil.copytree(ACME, self.pack)
        toml = self.pack / "pack.toml"
        self.base = re.sub(r"(?ms)^# Claims in the dated facts.*?(?=^# Extensions for Gatework)", "", toml.read_text())
        self.declare(self.claims)
        (self.pack / "check.py").write_text(CHECK)
        (self.pack / "known.txt").write_text("acme/api staging.acme.example.net\n")
        (self.pack / "gone.txt").write_text("acme/charts\n")

    def declare(self, claims: str) -> None:
        """pack.toml with these [[claims]] in place of the example's."""
        (self.pack / "pack.toml").write_text(self.base + claims)

    def audit(self, *args):
        return quiet(cli.main, ["brainrc", "audit-facts", "--pack", str(self.pack), *args])

    def checked(self) -> list[str]:
        log = self.pack / "checked.log"
        return log.read_text().split() if log.exists() else []


class ReportTest(AcmeFixture):
    def test_the_acme_fixture_gets_a_report(self):
        code, out = self.audit()
        self.assertEqual(code, 1, out)  # a FALSE claim
        self.assertIn("acme: 4 claims, 2 TRUE, 1 FALSE, 1 UNVERIFIED", out)
        self.assertIn("TRUE       repository `acme/api` at skills/acme-facts/references/repositories.md:8 "
                      "(verified 2026-11-30, owner acme-platform-team)", out)
        self.assertIn("FALSE      repository `acme/charts`", out)
        self.assertIn("TRUE       host `staging.acme.example.net`", out)
        self.assertIn("UNVERIFIED host `acme.example.net`", out)
        self.assertIn("{python} check.py acme.example.net: exit 3", out)

    def test_json(self):
        code, out = self.audit("--json")
        data = json.loads(out)
        self.assertEqual(data["totals"], {"TRUE": 2, "FALSE": 1, "UNVERIFIED": 1})
        self.assertTrue(data["ran"])
        charts = next(c for c in data["claims"] if c["claim"] == "acme/charts")
        self.assertEqual((charts["status"], charts["extractor"], charts["line"], charts["owner"]),
                         ("FALSE", "repository", 9, "acme-platform-team"))

    def test_list_runs_nothing(self):
        code, out = self.audit("--list")
        self.assertEqual(code, 0, out)
        self.assertIn("acme: 4 claims\n", out)
        self.assertIn("LISTED     repository `acme/api`", out)
        self.assertEqual(self.checked(), [])

    def test_each_claim_is_checked_once(self):
        refs = self.pack / "skills/acme-facts/references/repositories.md"
        refs.write_text(refs.read_text() + "- The API again: `acme/api`.\n")
        code, out = self.audit()
        self.assertIn("acme: 5 claims", out)
        self.assertEqual(self.checked().count("acme/api"), 1)

    def test_exit_1_without_the_false_output_is_unverified(self):
        (self.pack / "check.py").write_text("import sys\nprint('HTTP 403: Forbidden')\nsys.exit(1)\n")
        code, out = self.audit()
        self.assertIn("UNVERIFIED repository `acme/api`", out)
        self.assertIn("exit 1, but the output doesn't match false_output", out)
        self.assertIn("FALSE      host `acme.example.net`", out)  # no false_output: the exit decides

    def test_frontmatter_isnt_a_claim(self):
        self.declare('\n[[claims]]\nname = "owner"\npattern = "acme-platform-team"\ncheck = ["{python}", "check.py", "{claim}"]\n')
        code, out = self.audit("--list")
        self.assertIn("acme: 0 claims", out)

    def test_paths_widen_what_is_read(self):
        self.declare(('\n[[claims]]\nname = "repository"\npattern = \'`(acme/[a-z0-9-]+)`\'\n'
                       'check = ["{python}", "check.py", "{claim}"]\npaths = ["README.md"]\n'))
        (self.pack / "README.md").write_text("Code: `acme/api`.\n")
        code, out = self.audit("--list")
        self.assertIn("repository `acme/api` at README.md:1\n", out)

    def test_a_missing_program_or_a_timeout_is_unverified(self):
        for check, want in (('["no-such-program-x1", "{claim}"]', "can't run: no-such-program-x1 not found"),
                            ('["{python}", "-c", "import time; time.sleep(5)", "{claim}"]\ntimeout = 1',
                             "no answer within 1s")):
            with self.subTest(check=check):
                self.declare((f'\n[[claims]]\nname = "repository"\npattern = \'`(acme/api)`\'\n'
                               f'check = {check}\n'))
                code, out = self.audit()
                self.assertEqual(code, 0, out)
                self.assertIn("UNVERIFIED repository `acme/api`", out)
                self.assertIn(want, out)

    def test_an_untrusted_enabled_pack_runs_nothing(self):
        src = Source("acme", self.pack, "acme-", load_pack(self.pack).meta, key="acme")
        claims = audit_facts.extract(src)
        audit_facts.run(claims, {"acme": src}, [])
        self.assertEqual({c.status for c in claims}, {"UNVERIFIED"})
        self.assertIn("not run: set `run_validator = true` for [acme]", claims[0].detail)
        self.assertEqual(self.checked(), [])

    def test_a_pack_without_claims_says_so(self):
        self.declare("")
        code, out = self.audit()
        self.assertEqual((code, out.strip()), (0, "acme: no [[claims]] in pack.toml"))


class RefusalTest(unittest.TestCase):
    """A check runs only if it reads: the guard's asks, pack rules and file writers are refused."""

    rules = [{"pack": "acme", "action": "deny", "match": ["acme-deploy", "prod"], "tool": None,
              "reason": "deploys to production", "scope": {"remotes": ["github.com/acme/*"]}}]

    def test_refused(self):
        for argv in (["git", "push", "origin", "main"], ["gh", "pr", "create", "--fill"],
                     ["gh", "api", "-X", "DELETE", "repos/acme/api"], ["rm", "-rf", "build"],
                     ["tee", "out.txt"], ["sed", "-i", "s/a/b/", "f"], ["curl", "-d", "x=1", "https://acme.example.net"],
                     ["curl", "-o", "page.html", "https://acme.example.net"], ["sh", "-c", "git push"],
                     ["acme-deploy", "prod", "api"], ["/usr/bin/cp", "a", "b"]):
            with self.subTest(argv=argv):
                self.assertIsNotNone(audit_facts.refusal(argv, self.rules))

    def test_a_pack_rule_holds_whatever_its_scope(self):
        self.assertIn("deploys to production (acme pack guard rule)",
                      audit_facts.refusal(["acme-deploy", "prod"], self.rules))

    def test_near_misses_run(self):
        for argv in (["gh", "api", "repos/acme/api", "--silent"], ["git", "ls-remote", "https://example.com/r"],
                     ["curl", "-fsS", "https://acme.example.net/health"], ["sed", "-n", "1p", "f"],
                     ["acme-deploy", "staging"], [sys.executable, "check.py", "acme/api"]):
            with self.subTest(argv=argv):
                self.assertIsNone(audit_facts.refusal(argv, self.rules))


class ValidateTest(AcmeFixture):
    def validate(self):
        return quiet(brainrc.cmd_validate, str(self.pack))

    def test_validate_checks_the_declarations_and_runs_nothing(self):
        code, out = self.validate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.checked(), [])

    def test_bad_declarations_fail(self):
        for claims, want in (
                ('pattern = "(acme"\ncheck = ["{python}", "check.py", "{claim}"]', "`pattern` isn't a regular expression"),
                ('pattern = "x"\ncheck = ["{python}", "check.py"]', "`check` never uses {claim}"),
                ('pattern = "x"\ncheck = ["git", "push", "{claim}"]', "the audit would refuse `check`: git push"),
                ('pattern = "x"\ncheck = ["rm", "{claim}"]', "the audit would refuse `check`: rm writes files"),
                ('pattern = "x"\ncheck = "gh api {claim}"', "claims")):
            with self.subTest(claims=claims):
                self.declare(f'\n[[claims]]\nname = "thing"\n{claims}\n')
                code, out = self.validate()
                self.assertEqual(code, 1, out)
                self.assertIn(want, out)

    def test_the_acme_example_validates(self):
        code, out = quiet(brainrc.cmd_validate, str(ACME))
        self.assertEqual(code, 0, out)
        self.assertNotIn("claims", out)


if __name__ == "__main__":
    unittest.main()
