"""The pack index (#187): `brainrc search` and `brainrc add <pack>` read packs.json; add pins the
pack's tag (and apply records its commit), honours `subdir` and `requires_api`, shows what moves on
an update, and validates before anything is linked. Local bare repos and a local packs.json only."""
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import rmtree  # noqa: E402
from test_brainrc import REPO, git, quiet  # noqa: E402
from test_lock import GitLockCase, rev  # noqa: E402

from brainrc import cli, index, lock, schema  # noqa: E402

ACME = REPO / "examples/pack-acme"
NEW_SKILL = "---\nname: acme-new\ndescription: New in 1.1. Use for new Acme things.\n---\nBody.\n"


class IndexCase(GitLockCase):
    """Gatework from a local bare repo (GitLockCase), an acme-example pack in another one, tagged
    v1.0.0 and v1.1.0 (adds acme-new), and a packs.json in a temp folder."""

    def setUp(self):
        super().setUp()
        self.pack_work = self.tmp / "acme-work"
        self.make_pack(self.pack_work)
        self.pack_bare = self.tmp / "acme.git"
        git("clone", "-q", "--bare", str(self.pack_work), str(self.pack_bare))
        self.pack_url = self.pack_bare.as_uri()
        self.index_file = self.tmp / "index" / "packs.json"
        self.write_index()
        self.apply()  # gatework first, so the user lock exists
        self.packs_local = self.repo / "packs.local.toml"

    def make_pack(self, work: Path, sub: str = "") -> None:
        root = work / sub if sub else work
        shutil.copytree(ACME, root)
        text = (root / "pack.toml").read_text(encoding="utf-8")
        text = text.replace('name = "acme"', 'name = "acme-example"').replace(
            'id = "acme/acme-ai-pack"', 'id = "acme/acme-example"')
        (root / "pack.toml").write_text(text, encoding="utf-8")
        git("init", "-q", "-b", "main", cwd=work)
        git("add", "-A", cwd=work)
        git("commit", "-qm", "1.0.0", cwd=work)
        git("tag", "v1.0.0", cwd=work)
        (root / "skills/acme-new").mkdir()
        (root / "skills/acme-new/SKILL.md").write_text(NEW_SKILL, encoding="utf-8")
        git("add", "-A", cwd=work)
        git("commit", "-qm", "Add acme-new", cwd=work)
        git("tag", "v1.1.0", cwd=work)

    def entry(self, **over) -> dict:
        found = {"name": "acme-example", "id": "acme/acme-example", "description": "Acme deploy config",
                 "git": self.pack_url, "tag": "v1.0.0", "requires_api": "^1"}
        found.update(over)
        return {k: v for k, v in found.items() if v is not None}

    def write_index(self, *entries: dict, version: int = 1) -> None:
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": version, "packs": list(entries) or [self.entry()]}
        self.index_file.write_text(json.dumps(data), encoding="utf-8")

    def add(self, pack: str = "acme-example", code: int = 0, yes: bool = True) -> str:
        got, out = quiet(cli.cmd_add, pack, str(self.index_file), yes)
        self.assertEqual(got, code, out)
        return out

    def linked(self, skill: str) -> bool:
        return (self.home / ".claude/skills" / skill).exists()

    def locked(self) -> dict | None:
        return lock.read(self.user_lock)["packs"].get("acme-example")


class SearchTest(IndexCase):
    def test_lists_every_pack_and_filters_by_words(self):
        self.write_index(self.entry(), self.entry(name="acme-other", id=None, description="Other things"))
        code, out = quiet(index.cmd_search, [], str(self.index_file))
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"acme-example\s+v1.0.0\s+Acme deploy config")
        self.assertIn("2 pack(s)", out)
        code, out = quiet(index.cmd_search, ["DEPLOY"], str(self.index_file))
        self.assertIn("1 pack(s)", out)
        self.assertNotIn("acme-other", out)
        code, out = quiet(index.cmd_search, ["nothing-like-it"], str(self.index_file))
        self.assertEqual(code, 1)
        self.assertIn("No pack in the index matches", out)

    def test_names_a_pack_this_core_cant_load(self):
        self.write_index(self.entry(requires_api="^2"))
        code, out = quiet(index.cmd_search, [], str(self.index_file))
        self.assertIn("(can't add: it needs pack API ^2; this core has 1.0)", out)

    def test_the_index_env_var_names_the_index(self):
        with mock.patch.dict(os.environ, {index.ENV: str(self.index_file.parent)}):
            code, out = quiet(index.cmd_search, [], None)
        self.assertEqual(code, 0, out)
        self.assertIn("acme-example", out)

    def test_an_index_in_a_git_repo_is_fetched(self):
        work = self.index_file.parent
        git("init", "-q", "-b", "main", cwd=work)
        git("add", "-A", cwd=work)
        git("commit", "-qm", "index", cwd=work)
        bare = self.tmp / "index.git"
        git("clone", "-q", "--bare", str(work), str(bare))
        code, out = quiet(index.cmd_search, [], bare.as_uri())
        self.assertEqual(code, 0, out)
        self.assertIn("acme-example", out)
        self.assertTrue(any((self.settings_home / "index").glob("*/packs.json")))

    def test_a_broken_index_is_an_error(self):
        cases = {
            "isn't readable JSON": "{",
            "newer than this brainrc reads": json.dumps({"version": 2, "packs": []}),
            "tag": json.dumps({"version": 1, "packs": [{"name": "a", "git": "x"}]}),
            "isn't a pack name": json.dumps({"version": 1, "packs": [{"name": "a\n", "git": "x", "tag": "v1"}]}),
            "must be one word": json.dumps({"version": 1, "packs": [{"name": "a", "git": "x\n", "tag": "v1"}]}),
            "lists `a` twice": json.dumps({"version": 1, "packs": [{"name": "a", "git": "x", "tag": "v1"},
                                                                    {"name": "a", "git": "y", "tag": "v1"}]}),
            "`subdir` must be a folder": json.dumps({"version": 1, "packs": [
                {"name": "a", "git": "x", "tag": "v1", "subdir": "../up"}]}),
            "has a control character": json.dumps({"version": 1, "packs": [{"name": "a", "git": "x\x01y", "tag": "v1"}]}),
        }
        for want, text in cases.items():
            with self.subTest(want=want):
                self.index_file.write_text(text, encoding="utf-8")
                code, out = quiet(index.cmd_search, [], str(self.index_file))
                self.assertEqual(code, 1, out)
                self.assertIn(want, out)
        code, out = quiet(index.cmd_search, [], str(self.tmp / "nowhere"))
        self.assertEqual(code, 1)

    def test_unknown_keys_are_ignored_so_a_newer_index_loads(self):
        self.write_index(self.entry(tier="community"))
        code, out = quiet(index.cmd_search, [], str(self.index_file))
        self.assertEqual(code, 0, out)


class AddTest(IndexCase):
    def test_add_pins_the_tag_and_links_after_validating(self):
        out = self.add()
        self.assertIn(f"ADD       acme-example {self.pack_url} (v1.0.0)", out)
        self.assertIn("OK:", out)  # the validation ran before the apply
        self.assertLess(out.index("OK:"), out.index("ADDED"))
        self.assertIn('[acme-example]\ngit = "' + self.pack_url + '"\nref = "v1.0.0"\n',
                      self.packs_local.read_text(encoding="utf-8"))
        self.assertEqual(self.locked()["commit"], rev(self.pack_bare, "v1.0.0"))
        self.assertEqual(self.locked()["ref"], "v1.0.0")
        self.assertTrue(self.linked("acme-deploy"))
        self.assertFalse(self.linked("acme-new"))
        self.assertFalse((self.settings_home / "index/staging/acme-example").exists())

    def test_refused_permissions_put_everything_back(self):
        out = self.add(code=1, yes=False)  # no terminal here: the agent's tools widen permissions
        self.assertIn("Re-run with --yes", out)
        self.assertIn("RESTORE", out)
        self.assertFalse(self.packs_local.exists())
        self.assertFalse((self.settings_home / "packs/acme-example").exists())
        self.assertFalse(self.linked("acme-deploy"))
        self.assertIsNone(self.locked())

    def test_an_apply_that_stops_after_writing_keeps_the_add(self):
        in_the_way = self.home / ".claude/skills/acme-deploy"
        in_the_way.mkdir(parents=True)
        (in_the_way / "SKILL.md").write_text("mine\n", encoding="utf-8")
        out = self.add(code=1)
        self.assertIn("CONFLICT", out)
        self.assertIn("but apply stopped (above)", out)
        self.assertNotIn("RESTORE", out)
        self.assertIn("[acme-example]", self.packs_local.read_text(encoding="utf-8"))
        self.assertTrue((self.settings_home / "packs/acme-example/pack.toml").is_file())
        self.assertEqual((in_the_way / "SKILL.md").read_text(encoding="utf-8"), "mine\n")

    def test_a_branch_named_like_the_tag_is_not_a_release(self):
        git("branch", "v-branch", cwd=self.pack_work)
        git("push", "-q", str(self.pack_bare), "v-branch", cwd=self.pack_work)
        self.write_index(self.entry(tag="v-branch"))
        out = self.add(code=1)
        self.assertIn("no tag v-branch fetched", out)
        self.assertFalse(self.packs_local.exists())

    def test_the_pack_id_must_match_the_index(self):
        self.write_index(self.entry(id="acme/other"))
        out = self.add(code=1)
        self.assertIn("the index says id acme/other, its pack.toml says `acme/acme-example`", out)

    def test_add_by_id_works_too(self):
        self.add("acme/acme-example")
        self.assertTrue(self.linked("acme-deploy"))

    def test_a_pack_that_fails_validation_is_never_linked(self):
        bad = self.pack_work / "skills/acme-deploy/SKILL.md"
        bad.write_text(bad.read_text(encoding="utf-8").replace("name: acme-deploy", "name: acme-wrong"),
                       encoding="utf-8")
        git("commit", "-qam", "Break a skill", cwd=self.pack_work)
        git("tag", "v-bad", cwd=self.pack_work)
        git("push", "-q", str(self.pack_bare), "v-bad", cwd=self.pack_work)
        self.write_index(self.entry(tag="v-bad"))
        out = self.add(code=1)
        self.assertIn("doesn't validate", out)
        self.assertFalse(self.packs_local.exists())
        self.assertFalse(self.linked("acme-deploy"))
        self.assertIsNone(self.locked())
        self.assertFalse((self.settings_home / "packs/acme-example").exists())

    def test_a_tag_that_moved_since_it_was_indexed_is_refused(self):
        self.write_index(self.entry(commit=rev(self.pack_bare, "v1.1.0")))
        out = self.add(code=1)
        self.assertIn("the tag moved since it was indexed", out)
        self.assertFalse(self.packs_local.exists())
        self.write_index(self.entry(commit=rev(self.pack_bare, "v1.0.0")))
        self.add()
        self.assertTrue(self.linked("acme-deploy"))

    def test_a_pack_needing_another_pack_api_is_refused_before_fetching(self):
        self.write_index(self.entry(requires_api=">=2"))
        out = self.add(code=1)
        self.assertIn("can't add it: it needs pack API >=2", out)
        self.assertFalse((self.settings_home / "index/staging/acme-example").exists())

    def test_subdir_names_the_pack_in_a_repo_of_packs(self):
        work = self.tmp / "packs-work"
        self.make_pack(work, "acme-example")
        (work / "README.md").write_text("Packs, one per folder.\n", encoding="utf-8")
        git("add", "-A", cwd=work)
        git("commit", "-qm", "README", cwd=work)
        git("tag", "-f", "v1.0.0", "HEAD~1", cwd=work)
        bare = self.tmp / "packs.git"
        git("clone", "-q", "--bare", str(work), str(bare))
        self.write_index(self.entry(git=bare.as_uri(), subdir="acme-example"))
        self.add()
        self.assertIn('subdir = "acme-example"', self.packs_local.read_text(encoding="utf-8"))
        self.assertTrue(self.linked("acme-deploy"))
        self.assertTrue((self.settings_home / "packs/acme-example/acme-example/pack.toml").is_file())

    def test_a_name_already_set_up_from_elsewhere_is_refused(self):
        self.packs_local.write_text('[acme-example]\npath = "~/src/acme"\n', encoding="utf-8")
        out = self.add(code=1)
        self.assertIn("is already set up from path ~/src/acme", out)

    def test_an_unknown_pack_says_what_is_near(self):
        out = self.add("acme", code=1)
        self.assertIn("no pack `acme` in the index; did you mean acme-example?", out)


class UpdateTest(IndexCase):
    def setUp(self):
        super().setUp()
        self.add()
        self.old = rev(self.pack_bare, "v1.0.0")
        self.new = rev(self.pack_bare, "v1.1.0")
        self.write_index(self.entry(tag="v1.1.0"))

    def test_the_same_tag_again_changes_nothing(self):
        self.write_index(self.entry())
        out = self.add()
        self.assertIn("CURRENT   acme-example v1.0.0", out)
        self.assertIn("already added", out)

    def test_a_new_tag_shows_the_diff_and_asks_first(self):
        before = self.packs_local.read_text(encoding="utf-8")
        with mock.patch.object(cli.permissions, "interactive", return_value=False):
            out = self.add(code=1, yes=False)
        self.assertIn(f"MOVED     acme-example v1.1.0: {self.old[:12]} -> {self.new[:12]}", out)
        self.assertRegex(out, r"commit\s+[0-9a-f]+ Add acme-new")
        self.assertRegex(out, r"added\s+skills/acme-new/SKILL.md")
        self.assertIn("re-run with --yes", out)
        self.assertEqual(self.packs_local.read_text(encoding="utf-8"), before)
        self.assertEqual(rev(self.settings_home / "packs/acme-example", "HEAD"), self.old)
        self.assertFalse(self.linked("acme-new"))

    def test_a_typed_no_writes_nothing_and_yes_moves_the_pin(self):
        with mock.patch.object(cli.permissions, "interactive", return_value=True), \
                mock.patch("builtins.input", return_value="n"):
            self.add(code=1, yes=False)
        self.assertEqual(self.locked()["commit"], self.old)
        with mock.patch.object(cli.permissions, "interactive", return_value=True), \
                mock.patch("builtins.input", return_value="y"):
            self.add(yes=False)
        self.assertEqual(self.locked()["commit"], self.new)
        self.assertEqual(self.locked()["ref"], "v1.1.0")
        self.assertTrue(self.linked("acme-new"))
        self.assertEqual(self.packs_local.read_text(encoding="utf-8").count("[acme-example]"), 1)
        self.assertFalse((self.settings_home / "packs/.acme-example.before-add").exists())

    def test_a_failed_apply_puts_the_config_and_clone_back(self):
        before = self.packs_local.read_text(encoding="utf-8")
        with mock.patch.object(cli, "_sync", return_value=1):
            self.add(code=1, yes=True)
        self.assertEqual(self.packs_local.read_text(encoding="utf-8"), before)
        self.assertEqual(rev(self.settings_home / "packs/acme-example", "HEAD"), self.old)
        self.assertFalse((self.settings_home / "packs/.acme-example.before-add").exists())


    def test_local_changes_in_the_clone_are_never_replaced(self):
        edited = self.settings_home / "packs/acme-example/skills/acme-deploy/SKILL.md"
        edited.write_text("my edit\n", encoding="utf-8")
        out = self.add(code=1)
        self.assertIn("has local changes", out)
        self.assertEqual(edited.read_text(encoding="utf-8"), "my edit\n")
        self.assertEqual(self.locked()["commit"], self.old)

    def test_a_clone_an_earlier_add_set_aside_is_never_deleted(self):
        aside = self.settings_home / "packs/.acme-example.before-add"
        aside.mkdir()
        (aside / "keep").write_text("x", encoding="utf-8")
        out = self.add(code=1)
        self.assertIn("an earlier add left the pack's old clone at", out)
        self.assertTrue((aside / "keep").is_file())

    def test_a_failed_write_puts_the_old_clone_back(self):
        before = self.packs_local.read_text(encoding="utf-8")
        with mock.patch.object(index, "write_text_atomic", side_effect=OSError("disk full")):
            out = self.add(code=1)
        self.assertIn("disk full", out)
        self.assertEqual(self.packs_local.read_text(encoding="utf-8"), before)
        self.assertEqual(rev(self.settings_home / "packs/acme-example", "HEAD"), self.old)
        self.assertFalse((self.settings_home / "packs/.acme-example.before-add").exists())

    def test_undo_that_cant_restore_says_where_the_old_clone_is(self):
        target = self.settings_home / "packs/acme-example"
        aside = target.with_name(".acme-example.before-add")
        aside.mkdir()
        real = Path.rename
        calls = []

        def rename(path, dest):
            calls.append(path)
            if path == aside:
                raise OSError("in use")
            return real(path, dest)

        with mock.patch.object(Path, "rename", rename):
            code, out = quiet(index.undo, target, aside, self.packs_local.read_text(encoding="utf-8"))
        self.assertIn("couldn't put the pack's clone back: in use", out)
        self.assertIn(".acme-example.before-add", out)
        self.assertNotIn("RESTORE", out)
        self.assertTrue(aside.is_dir())

    def test_adding_a_disabled_pack_turns_it_back_on(self):
        self.write_index(self.entry())
        self.packs_local.write_text(self.packs_local.read_text(encoding="utf-8") + "enabled = false\n",
                                    encoding="utf-8")
        self.apply()
        self.assertFalse(self.linked("acme-deploy"))
        out = self.add()
        self.assertIn("ADDED", out)
        self.assertNotIn("enabled", self.packs_local.read_text(encoding="utf-8"))
        self.assertTrue(self.linked("acme-deploy"))


class IndexPiecesTest(unittest.TestCase):
    def test_set_pack_git_replaces_only_the_origin_keys(self):
        text = '[gatework]\nenabled = false\n\n[acme-example]\npath = "~/src/acme"\nrun_validator = true\n'
        out = index.set_pack_git(text, "acme-example", {"git": "https://x/acme.git", "ref": "v1"})
        self.assertIn('[gatework]\nenabled = false\n', out)
        self.assertIn('[acme-example]\ngit = "https://x/acme.git"\nref = "v1"\nrun_validator = true\n', out)
        self.assertNotIn("path", out)
        self.assertEqual(index.set_pack_git("", "a", {"git": "g", "ref": "r", "subdir": "s"}),
                         '[a]\ngit = "g"\nref = "r"\nsubdir = "s"\n')

    def test_the_schema_accepts_a_full_entry_and_refuses_a_missing_tag(self):
        good = {"version": 1, "packs": [{"name": "go", "id": "brainrc/go", "git": "https://x/packs.git",
                                         "tag": "go-v1.0.0", "subdir": "go", "commit": "a" * 40,
                                         "requires_api": "^1", "description": "Go"}]}
        self.assertEqual(schema.errors(good, schema.load("packs.json")), [])
        bad = {"version": 1, "packs": [{"name": "go", "git": "https://x/packs.git"}]}
        self.assertTrue(any(re.search("tag", e) for e in schema.errors(bad, schema.load("packs.json"))))

    def test_the_default_index_is_brainrc_index_and_not_a_default_pack(self):
        self.assertEqual(index.DEFAULT_INDEX, "https://github.com/brainrc/index.git")
        self.assertNotIn("brainrc/index", (REPO / "packs.toml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
