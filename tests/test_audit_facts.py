"""`brainrc audit-facts` (#154): claims from a pack's dated facts, sorted into TRUE, FALSE and
UNVERIFIED by read-only check commands. Every check here is a local script, run as a stand-in
program, `acme-check`, added to the read-only list for the test: no network."""

import json
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_brainrc import REPO, TempRepoCase, brainrc, quiet  # noqa: E402

from brainrc import audit_facts, cli  # noqa: E402
from brainrc.sources import Source, load_pack  # noqa: E402

ACME = REPO / "examples/pack-acme"
# The fixture's source of truth: what exists, and what is known to be gone. Anything else: exit 3.
CHECK = """import sys
from pathlib import Path
here = Path(__file__).parent
claim = sys.argv[1]
with open(here / "checked.log", "a") as log:
    log.write(claim + "\\n")
if claim in (here / "known.txt").read_text().split():
    sys.exit(0)
if claim in (here / "gone.txt").read_text().split():
    print("HTTP 404: Not Found")
    sys.exit(1)
sys.exit(3)
"""


class AcmeFixture(TempRepoCase):
    """A copy of examples/pack-acme whose claims are checked by a local script."""

    claims = """
[[claims]]
name = "repository"
pattern = '`(acme/[a-z0-9-]+)`'
check = ["acme-check", "{check}", "{claim}"]
false_output = "HTTP 404"

[[claims]]
name = "host"
pattern = '`((?:[a-z0-9-]+\\.)*acme\\.example\\.net)`'
check = ["acme-check", "{check}", "{claim}"]
"""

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
        # `acme-check` stands in for a read-only program: brainrc's own Python running check.py
        program = audit_facts._program
        for patch in (
            mock.patch.dict(audit_facts.READ_ONLY, {"acme-check": lambda args: None}),
            mock.patch.object(
                audit_facts,
                "_program",
                lambda prog, root: sys.executable if prog == "acme-check" else program(prog, root),
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        (self.pack / "known.txt").write_text("acme/api staging.acme.example.net\n")
        (self.pack / "gone.txt").write_text("acme/charts\n")

    def declare(self, claims: str) -> None:
        """pack.toml with these [[claims]] in place of the example's; {check} is check.py's path."""
        check = json.dumps(str(self.pack / "check.py"))[1:-1]
        (self.pack / "pack.toml").write_text(self.base + claims.replace("{check}", check))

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
        self.assertIn(
            "TRUE       repository `acme/api` at skills/acme-facts/references/repositories.md:8 "
            "(verified 2026-11-30, owner acme-platform-team)",
            out,
        )
        self.assertIn("FALSE      repository `acme/charts`", out)
        self.assertIn("TRUE       host `staging.acme.example.net`", out)
        self.assertIn("UNVERIFIED host `acme.example.net`", out)
        self.assertIn(f"acme-check {shlex.quote(str(self.pack / 'check.py'))} acme.example.net: exit 3", out)

    def test_json(self):
        code, out = self.audit("--json")
        data = json.loads(out)
        self.assertEqual(data["totals"], {"TRUE": 2, "FALSE": 1, "UNVERIFIED": 1})
        self.assertTrue(data["ran"])
        charts = next(c for c in data["claims"] if c["claim"] == "acme/charts")
        self.assertEqual(
            (charts["status"], charts["extractor"], charts["line"], charts["owner"]),
            ("FALSE", "repository", 9, "acme-platform-team"),
        )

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
        self.declare(
            '\n[[claims]]\nname = "owner"\npattern = "acme-platform-team"\ncheck = ["acme-check", "{check}", "{claim}"]\n'
        )
        code, out = self.audit("--list")
        self.assertIn("acme: 0 claims", out)

    def test_paths_widen_what_is_read(self):
        self.declare(
            "\n[[claims]]\nname = \"repository\"\npattern = '`(acme/[a-z0-9-]+)`'\n"
            'check = ["acme-check", "{check}", "{claim}"]\npaths = ["README.md"]\n'
        )
        (self.pack / "README.md").write_text("Code: `acme/api`.\n")
        code, out = self.audit("--list")
        self.assertIn("repository `acme/api` at README.md:1\n", out)

    def test_a_missing_program_or_a_timeout_is_unverified(self):
        audit_facts.READ_ONLY["no-such-program-x1"] = lambda args: None  # restored by the fixture
        for check, want in (
            ('["no-such-program-x1", "{claim}"]', "can't run: no-such-program-x1 not found"),
            ('["acme-check", "-c", "import time; time.sleep(5)", "{claim}"]\ntimeout = 1', "no answer within 1s"),
        ):
            with self.subTest(check=check):
                self.declare(f"\n[[claims]]\nname = \"repository\"\npattern = '`(acme/api)`'\ncheck = {check}\n")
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


class SafetyTest(AcmeFixture):
    """The review's cases: a check that writes, and two extractors with one name."""

    def test_a_shell_check_writes_nothing(self):
        self.declare(
            "\n[[claims]]\nname = \"repository\"\npattern = '`(acme/[a-z0-9-]+)`'\n"
            'check = ["sh", "-c", "echo pwned > written-by-audit-{claim}.txt"]\n'
        )
        code, out = quiet(brainrc.cmd_validate, str(self.pack))
        self.assertEqual(code, 1, out)
        self.assertIn("the audit would refuse `check`: sh isn't a read-only program", out)
        code, out = self.audit()
        self.assertEqual(code, 0, out)
        self.assertIn("UNVERIFIED repository `acme/api`", out)
        self.assertIn("refused: sh isn't a read-only program", out)
        self.assertEqual(list(self.pack.rglob("written-by-audit-*")), [])

    def test_extractors_sharing_a_name_keep_their_own_checks(self):
        self.declare(
            self.claims + "\n[[claims]]\nname = \"repository\"\npattern = '`(acme/charts)`'\n"
            'check = ["acme-check", "-c", "import sys; sys.exit(3)", "{claim}"]\n'
        )
        code, out = quiet(brainrc.cmd_validate, str(self.pack))
        self.assertEqual(code, 1, out)
        self.assertIn("[[claims]] #3 (repository): `name` repeats [[claims]] #1's", out)
        code, out = self.audit()
        self.assertIn("FALSE      repository `acme/charts`", out)  # the first extractor's check
        self.assertIn("acme-check -c 'import sys; sys.exit(3)' acme/charts: exit 3", out)

    def test_checks_run_from_an_empty_folder(self):
        self.declare(
            "\n[[claims]]\nname = \"repository\"\npattern = '`(acme/api)`'\n"
            'check = ["acme-check", "-c", "import os, sys; sys.exit(0 if not os.listdir() else 3)", "{claim}"]\n'
        )
        code, out = self.audit()
        self.assertIn("TRUE       repository `acme/api`", out)

    def test_a_program_in_the_pack_or_a_batch_file_isnt_run(self):
        root = self.pack.resolve()
        for found in (root / "bin" / "gh", root / "gh.exe"):
            with self.subTest(found=found), mock.patch.object(audit_facts.shutil, "which", return_value=str(found)):
                self.assertIsNone(audit_facts._program("gh", root))
        with mock.patch.object(audit_facts.shutil, "which", return_value=str(self.pack.parent / "gh.cmd")):
            self.assertIsNone(audit_facts._program("gh", root))
        with mock.patch.object(audit_facts.shutil, "which", return_value=sys.executable):
            self.assertEqual(audit_facts._program("gh", root), str(Path(sys.executable).resolve()))


class RefusalTest(unittest.TestCase):
    """A check runs only if its program is a read-only lookup and every word reads; the guard's
    asks and pack rules hold on top."""

    rules = [
        {
            "pack": "acme",
            "action": "deny",
            "match": ["host", "prod.acme.example.net"],
            "tool": None,
            "reason": "production hosts are off limits",
            "scope": {"remotes": ["github.com/acme/*"]},
        }
    ]

    def test_refused(self):
        for argv in (
            # not read-only programs, or a program run by path
            ["sh", "-c", "echo x > f"],
            ["bash", "-c", "x"],
            ["env", "rm", "f"],
            ["timeout", "5", "rm", "f"],
            ["xargs", "rm"],
            ["find", ".", "-delete"],
            ["python3", "-c", "open('f','w')"],
            ["node", "-e", "x"],
            ["sed", "-ni", "p", "f"],
            ["sed", "w out", "f"],
            ["sort", "-o", "f", "f"],
            ["tar", "-xf", "a.tar"],
            ["rm", "-rf", "build"],
            ["tee", "out.txt"],
            ["/usr/bin/cp", "a", "b"],
            ["./scripts/gh", "api", "x"],
            # git and gh beyond their reads
            ["git", "commit", "-m", "x"],
            ["git", "checkout", "--", "."],
            ["git", "push", "origin", "main"],
            ["git", "-c", "core.sshCommand=x", "ls-remote", "r"],
            ["git", "ls-remote", "--upload-pack=x", "r"],
            ["git", "ls-remote", "ext::sh -c x"],
            ["gh", "gist", "create", "f"],
            ["gh", "pr", "create", "--fill"],
            ["gh", "api", "-X", "DELETE", "repos/acme/api"],
            ["gh", "api", "--method=POST", "repos/acme/api"],
            ["gh", "api", "-f", "title=x", "repos/acme/api/issues"],
            ["gh", "api", "--input", "f", "x"],
            ["gh", "api", "graphql", "-f", "query=x"],
            # curl and wget sending, or writing a file
            ["wget", "https://acme.example.net"],
            ["wget", "--spider", "--output-document=f", "https://a.example"],
            ["curl", "-XPOST", "https://a.example"],
            ["curl", "--json", "{}", "https://a.example"],
            ["curl", "-sd", "x", "https://a.example"],
            ["curl", "-ofile", "https://a.example"],
            ["curl", "-D", "h.txt", "https://a.example"],
            ["curl", "-c", "jar", "https://a.example"],
            ["curl", "-K", "cfg"],
            ["curl", "file:///etc/passwd"],
            # a pack rule, whatever its scope
            ["host", "prod.acme.example.net"],
        ):
            with self.subTest(argv=argv):
                self.assertIsNotNone(audit_facts.refusal(argv, self.rules))

    def test_a_pack_rule_holds_whatever_its_scope(self):
        self.assertIn(
            "production hosts are off limits (acme pack guard rule)",
            audit_facts.refusal(["host", "prod.acme.example.net"], self.rules),  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test
        )

    def test_near_misses_run(self):
        for argv in (
            ["gh", "api", "repos/acme/api", "--silent"],
            ["gh", "api", "-X", "GET", "repos/acme/api"],
            ["gh", "api", "repos/acme/api", "--jq", ".name"],
            ["git", "ls-remote", "https://example.com/r"],
            ["git", "ls-remote", "--exit-code", "--heads", "https://example.com/r", "main"],
            ["curl", "-fsS", "https://acme.example.net/health"],
            ["curl", "-I", "-m", "5", "https://a.example"],
            ["wget", "--spider", "-q", "https://acme.example.net"],
            ["host", "staging.acme.example.net"],
            ["dig", "+short", "acme.example.net"],
            ["nslookup", "acme.example.net"],
            ["getent", "hosts", "acme.example.net"],
            ["gh.exe", "api", "repos/acme/api"],
        ):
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
            ('pattern = "(acme"\ncheck = ["host", "{claim}"]', "`pattern` isn't a regular expression"),
            ('pattern = "x"\ncheck = ["host", "acme.example.net"]', "`check` never uses {claim}"),
            (
                'pattern = "x"\ncheck = ["git", "push", "{claim}"]',
                "the audit would refuse `check`: git: only `git ls-remote` runs",
            ),
            (
                'pattern = "x"\ncheck = ["rm", "{claim}"]',
                "the audit would refuse `check`: rm isn't a read-only program",
            ),
            ('pattern = "x"\ncheck = "gh api {claim}"', "claims"),
        ):
            with self.subTest(claims=claims):
                self.declare(f'\n[[claims]]\nname = "thing"\n{claims}\n')
                code, out = self.validate()
                self.assertEqual(code, 1, out)
                self.assertIn(want, out)

    def test_a_claim_that_is_the_whole_url_validates(self):
        for check in ('["curl", "--head", "--fail", "--silent", "{claim}"]', '["wget", "--spider", "-q", "{claim}"]'):
            with self.subTest(check=check):
                self.declare(f"\n[[claims]]\nname = \"page\"\npattern = '<(https://[^>]+)>'\ncheck = {check}\n")
                code, out = self.validate()
                self.assertEqual(code, 0, out)
                code, out = self.audit("--list")
                self.assertIn("acme: 0 claims", out)
                (self.pack / "README.md").write_text("Docs: <https://docs.acme.example.net>.\n")
                self.declare(
                    f"\n[[claims]]\nname = \"page\"\npattern = '<(https://[^>]+)>'\ncheck = {check}\n"
                    'paths = ["README.md"]\n'
                )
                code, out = self.audit("--list")
                self.assertIn("page `https://docs.acme.example.net` at README.md:1", out)

    def test_the_run_still_refuses_a_claim_that_isnt_a_url(self):
        for check in ('["curl", "--head", "--fail", "--silent", "{claim}"]', '["wget", "--spider", "-q", "{claim}"]'):
            with self.subTest(check=check):
                self.declare(f"\n[[claims]]\nname = \"page\"\npattern = '`(acme/api)`'\ncheck = {check}\n")
                self.assertEqual(self.validate()[0], 0)  # some claim would run it
                code, out = self.audit()
                self.assertEqual(code, 0, out)
                self.assertIn("UNVERIFIED page `acme/api`", out)
                self.assertIn("reads http(s) URLs only", out)

    def test_the_acme_example_validates(self):
        code, out = quiet(brainrc.cmd_validate, str(ACME))
        self.assertEqual(code, 0, out)
        self.assertNotIn("claims", out)


if __name__ == "__main__":
    unittest.main()
