"""Facts and their freshness (#153): dated, owned facts references, and validate's stale-fact warning."""

import datetime
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_brainrc import REPO, TempRepoCase, brainrc, quiet  # noqa: E402

from brainrc import facts, newpack  # noqa: E402
from brainrc.newpack import Answers, spec_for  # noqa: E402
from brainrc.scaffold import render_pack  # noqa: E402

ACME = REPO / "examples/pack-acme"
VERIFIED = datetime.date.fromisoformat(
    re.search(r"^verified: (\S+)$", (ACME / "skills/acme-facts/references/hosts.md").read_text(), re.M)[1]
)


def on(day: datetime.date):
    """validate's clock, fixed at `day`."""
    return mock.patch.object(facts, "today", return_value=day)


class ExampleTest(TempRepoCase):
    """examples/pack-acme's facts skill is dated, and its pack.toml sets a 30-day limit."""

    def setUp(self):
        super().setUp()
        shutil.copy2(REPO / "VERSION", self.repo / "VERSION")
        shutil.copy2(REPO / "CHANGELOG.md", self.repo / "CHANGELOG.md")

    def validate(self, day: datetime.date):
        with on(day):
            return quiet(brainrc.cmd_validate, str(ACME))

    def test_a_fact_30_days_old_is_fresh(self):
        code, out = self.validate(VERIFIED + datetime.timedelta(days=30))
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARN", out)

    def test_a_fact_31_days_old_warns_and_never_fails(self):
        code, out = self.validate(VERIFIED + datetime.timedelta(days=31))
        self.assertEqual(code, 0, out)
        self.assertIn(
            f"WARN acme:skills/acme-facts/references/hosts.md: fact verified {VERIFIED}, 31 days "
            "ago, past the 30-day limit (max_fact_age_days); check it with its owner, "
            "acme-platform-team, against its source and update `verified`",
            out,
        )
        self.assertIn("WARN acme:skills/acme-facts/references/repositories.md: fact verified", out)

    def test_a_year_on_it_still_only_warns(self):
        code, out = self.validate(VERIFIED + datetime.timedelta(days=365))
        self.assertEqual(code, 0, out)
        self.assertIn("365 days ago", out)


class PackCase(TempRepoCase):
    """A small pack in a temp folder, to try facts on."""

    def setUp(self):
        super().setUp()
        self.pack = self.repo.parent / f"{self.repo.name}-pack"
        self.addCleanup(shutil.rmtree, self.pack, True)
        (self.pack / "skills/demo-facts/references").mkdir(parents=True)
        self.toml('name = "demo"\nrequires_api = "^1"\n')
        (self.pack / "skills/demo-facts/SKILL.md").write_text(
            "---\nname: demo-facts\ndescription: Facts about demo. Use when a task needs one.\n---\n\n"
            "Read references/hosts.md.\n"
        )

    def toml(self, text: str) -> None:
        (self.pack / "pack.toml").write_text(text)

    def ref(self, frontmatter: str, name: str = "hosts.md") -> None:
        (self.pack / "skills/demo-facts/references" / name).write_text(f"{frontmatter}\n# Hosts\n\n- db1\n")

    def validate(self, day=datetime.date(2026, 12, 1)):
        with on(day):
            return quiet(brainrc.cmd_validate, str(self.pack))


class FreshnessTest(PackCase):
    def test_the_default_limit_is_90_days(self):
        self.ref("---\nverified: 2026-09-01\nowner: ops\n---")
        code, out = self.validate(datetime.date(2026, 9, 1) + datetime.timedelta(days=90))
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARN", out)
        code, out = self.validate(datetime.date(2026, 9, 1) + datetime.timedelta(days=91))
        self.assertEqual(code, 0, out)
        self.assertIn("91 days ago, past the 90-day limit", out)
        self.assertEqual(facts.DEFAULT_MAX_AGE_DAYS, 90)

    def test_the_pack_sets_its_own_limit(self):
        self.toml('name = "demo"\nrequires_api = "^1"\nmax_fact_age_days = 7\n')
        self.ref("---\nverified: 2026-11-23\n---")
        code, out = self.validate(datetime.date(2026, 12, 1))
        self.assertEqual(code, 0, out)
        self.assertIn("8 days ago, past the 7-day limit (max_fact_age_days); check it against its source", out)

    def test_without_an_owner_the_warning_names_none(self):
        self.ref("---\nverified: 2026-01-01\n---")
        code, out = self.validate()
        self.assertIn("check it against its source", out)
        self.assertNotIn("with its owner", out)

    def test_a_verified_that_isnt_a_date_fails(self):
        for bad in ("last week", "2026-13-01", "2026-1-5"):
            with self.subTest(verified=bad):
                self.ref(f"---\nverified: {bad}\nowner: ops\n---")
                code, out = self.validate()
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"demo:skills/demo-facts/references/hosts.md: `verified` must be a date, YYYY-MM-DD (got `{bad}`)",
                    out,
                )

    def test_a_quoted_date_and_a_comment_are_fine(self):
        self.ref('---\nverified: "2026-11-30"  # checked against the CMDB\nowner: ops\n---')
        code, out = self.validate()
        self.assertEqual(code, 0, out)
        self.assertNotIn("hosts.md", out)

    def test_a_date_in_the_future_warns(self):
        self.ref("---\nverified: 2027-06-01\n---")
        code, out = self.validate()
        self.assertEqual(code, 0, out)
        self.assertIn("demo:skills/demo-facts/references/hosts.md: `verified` 2027-06-01 is in the future", out)
        self.ref("---\nverified: 2026-12-02\n---")  # a day ahead: a time zone east of UTC
        self.assertNotIn("in the future", self.validate()[1])

    def test_only_dated_references_are_checked(self):
        self.ref("---\nowner: ops\n---")  # no verified: not a dated fact
        (self.pack / "skills/demo-facts/notes.md").write_text("---\nverified: 2001-01-01\n---\nOld.\n")
        code, out = self.validate()
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARN demo:skills", out)

    def test_a_pack_with_no_facts_validates_as_before(self):
        (self.pack / "skills/demo-facts/references").rmdir()
        with on(datetime.date(2026, 12, 1)):
            before = quiet(brainrc.cmd_validate, str(self.pack))
        self.assertEqual(before[0], 0, before[1])
        self.toml('name = "demo"\nrequires_api = "^1"\nmax_fact_age_days = 30\n')
        self.assertEqual(self.validate(), before)

    def test_max_fact_age_days_is_a_whole_number_of_at_least_1(self):
        for value in ("0", '"30"', "1.5"):
            with self.subTest(value=value):
                self.toml(f'name = "demo"\nrequires_api = "^1"\nmax_fact_age_days = {value}\n')
                code, out = self.validate()
                self.assertEqual(code, 1, out)
                self.assertIn("max_fact_age_days", out)


class NewPackTest(unittest.TestCase):
    def test_new_pack_dates_and_owns_each_reference(self):
        with mock.patch.object(newpack, "today", return_value=datetime.date(2026, 11, 30)):
            files = render_pack(spec_for(Answers("acme")))
        refs = {rel: text for rel, text in files.items() if "/references/" in rel}
        self.assertEqual(
            sorted(refs), [f"skills/acme-facts/references/{t}.md" for t in ("hosts", "repositories", "teams", "tools")]
        )
        for rel, text in refs.items():
            self.assertTrue(text.startswith("---\nverified: 2026-11-30\nowner: acme maintainers\n---\n"), rel)  # pyright: ignore[reportAttributeAccessIssue] - test code: a wrong type fails the test
        skill = files["skills/acme-facts/SKILL.md"]
        self.assertIn("Facts beat memory", skill)  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test
        for t in ("hosts", "repositories", "teams", "tools"):
            self.assertIn(f"(references/{t}.md)", skill)  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test


if __name__ == "__main__":
    unittest.main()
