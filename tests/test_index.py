"""The pack index (#187): `brainrc search` and `brainrc add <pack>` read packs.json; add pins the
pack's tag (and apply records its commit), honours `subdir` and `requires_api`, shows what moves on
an update, and validates before anything is linked. Local bare repos and a local packs.json only."""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_brainrc import REPO, git, quiet  # noqa: E402
from test_lock import GitLockCase, rev  # noqa: E402

from brainrc import cli, index, lock, packapi, schema, signing  # noqa: E402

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
            'id = "acme/acme-ai-pack"', 'id = "acme/acme-example"'
        )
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
        found = {
            "name": "acme-example",
            "id": "acme/acme-example",
            "description": "Acme deploy config",
            "git": self.pack_url,
            "tag": "v1.0.0",
            "requires_api": "^1",
        }
        found.update(over)
        return {k: v for k, v in found.items() if v is not None}

    def write_index(self, *entries: dict, version: int = 1) -> None:
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": version, "packs": list(entries) or [self.entry()]}
        self.index_file.write_text(json.dumps(data), encoding="utf-8")

    def add(self, pack: str = "acme-example", code: int = 0, yes: bool = True, no_verify: bool = False) -> str:
        got, out = quiet(cli.cmd_add, pack, str(self.index_file), yes, no_verify)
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
        self.assertRegex(out, r"acme-example\s+v1.0.0\s+community\s+Acme deploy config")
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
        self.assertIn(f"(can't add: it needs pack API ^2; this core has {packapi.PACK_API})", out)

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
            "lists `a` twice": json.dumps(
                {
                    "version": 1,
                    "packs": [{"name": "a", "git": "x", "tag": "v1"}, {"name": "a", "git": "y", "tag": "v1"}],
                }
            ),
            "`subdir` must be a folder": json.dumps(
                {"version": 1, "packs": [{"name": "a", "git": "x", "tag": "v1", "subdir": "../up"}]}
            ),
            "has a control character": json.dumps(
                {"version": 1, "packs": [{"name": "a", "git": "x\x01y", "tag": "v1"}]}
            ),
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
        self.assertIn(f"ADD       acme-example {self.pack_url} (v1.0.0, community)", out)
        self.assertIn("OK:", out)  # the validation ran before the apply
        self.assertLess(out.index("OK:"), out.index("ADDED"))
        self.assertIn(
            '[acme-example]\ngit = "' + self.pack_url + '"\nref = "v1.0.0"\n',
            self.packs_local.read_text(encoding="utf-8"),
        )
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
        bad.write_text(
            bad.read_text(encoding="utf-8").replace("name: acme-deploy", "name: acme-wrong"), encoding="utf-8"
        )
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
        with (
            mock.patch.object(cli.permissions, "interactive", return_value=True),
            mock.patch("builtins.input", return_value="n"),
        ):
            self.add(code=1, yes=False)
        self.assertEqual(self.locked()["commit"], self.old)
        with (
            mock.patch.object(cli.permissions, "interactive", return_value=True),
            mock.patch("builtins.input", return_value="y"),
        ):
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
        self.packs_local.write_text(
            self.packs_local.read_text(encoding="utf-8") + "enabled = false\n", encoding="utf-8"
        )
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
        self.assertIn("[gatework]\nenabled = false\n", out)
        self.assertIn('[acme-example]\ngit = "https://x/acme.git"\nref = "v1"\nrun_validator = true\n', out)
        self.assertNotIn("path", out)
        self.assertEqual(
            index.set_pack_git("", "a", {"git": "g", "ref": "r", "subdir": "s"}),
            '[a]\ngit = "g"\nref = "r"\nsubdir = "s"\n',
        )

    def test_the_schema_accepts_a_full_entry_and_refuses_a_missing_tag(self):
        good = {
            "version": 1,
            "packs": [
                {
                    "name": "go",
                    "id": "brainrc/go",
                    "git": "https://x/packs.git",
                    "tag": "go-v1.0.0",
                    "subdir": "go",
                    "commit": "a" * 40,
                    "requires_api": "^1",
                    "description": "Go",
                }
            ],
        }
        self.assertEqual(schema.errors(good, schema.load("packs.json")), [])
        bad = {"version": 1, "packs": [{"name": "go", "git": "https://x/packs.git"}]}
        self.assertTrue(any(re.search("tag", e) for e in schema.errors(bad, schema.load("packs.json"))))

    def test_the_default_index_is_brainrc_index_and_not_a_default_pack(self):
        self.assertEqual(index.DEFAULT_INDEX, "https://github.com/brainrc/index.git")
        self.assertNotIn("brainrc/index", (REPO / "packs.toml").read_text(encoding="utf-8"))


FAKE_COSIGN = """import json, os, sys
args = sys.argv[1:]
with open(args[1], encoding="utf-8") as f:
    blob = f.read()
with open(os.environ["FAKE_COSIGN_LOG"], "w", encoding="utf-8") as f:
    json.dump({"args": args, "blob": blob}, f)
if os.environ.get("FAKE_COSIGN_FAIL"):
    print("Error: none of the expected identities matched what was in the certificate", file=sys.stderr)
    sys.exit(1)
print("Verified OK", file=sys.stderr)
"""
SIGNER = "https://github.com/acme/acme-example/.github/workflows/release.yml"


class SignedTest(IndexCase):
    """Tiers and signatures (#319). The pack is named by a github.com URL that git rewrites to the
    local bare repo (url.<base>.insteadOf), with https blocked outright, so nothing reaches
    github.com; cosign is a stand-in script that logs what it was asked to check."""

    def setUp(self):
        super().setUp()
        bare = self.tmp / "github" / "acme" / "acme-example.git"
        bare.parent.mkdir(parents=True)
        shutil.move(str(self.pack_bare), str(bare))
        env = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": f"url.{bare.parent.as_uri()}/.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/acme/",
            "GIT_CONFIG_KEY_1": "protocol.https.allow",
            "GIT_CONFIG_VALUE_1": "never",
            "FAKE_COSIGN_LOG": str(self.tmp / "cosign.json"),
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.github_url = "https://github.com/acme/acme-example.git"
        fake = self.tmp / "fake_cosign.py"
        fake.write_text(FAKE_COSIGN, encoding="utf-8")
        self.fake = [sys.executable, str(fake)]
        (self.index_file.parent / "sigs").mkdir()
        (self.index_file.parent / "sigs/acme-example-v1.0.0.sigstore.json").write_text("{}", encoding="utf-8")

    def verified(self, **over) -> dict:
        fields = {
            "git": self.github_url,
            "tier": "verified",
            "signer": SIGNER,
            "bundle": "sigs/acme-example-v1.0.0.sigstore.json",
        }
        return self.entry(**{**fields, **over})

    def cosign_call(self) -> dict:
        return json.loads((self.tmp / "cosign.json").read_text(encoding="utf-8"))

    def test_verified_pack_is_checked_with_cosign_against_its_workflow_at_the_tag(self):
        self.write_index(self.verified())
        with mock.patch.object(signing, "cosign", return_value=self.fake):
            out = self.add()
        self.assertIn(f"VERIFIED  acme-example signed by {SIGNER}@refs/tags/v1.0.0", out)
        call = self.cosign_call()
        args = call["args"]
        self.assertEqual(args[0], "verify-blob")
        self.assertEqual(args[args.index("--certificate-identity") + 1], f"{SIGNER}@refs/tags/v1.0.0")
        self.assertEqual(
            args[args.index("--certificate-oidc-issuer") + 1], "https://token.actions.githubusercontent.com"
        )
        self.assertEqual(
            Path(args[args.index("--bundle") + 1]),
            (self.index_file.parent / "sigs/acme-example-v1.0.0.sigstore.json").resolve(),
        )
        tree = subprocess.run(
            ["git", "rev-parse", "v1.0.0^{tree}"], cwd=self.pack_work, capture_output=True, text=True, check=True
        ).stdout.strip()
        self.assertEqual(call["blob"], signing.statement("acme-example", rev(self.pack_work, "v1.0.0"), tree))
        self.assertTrue(self.linked("acme-deploy"))

    def test_a_bad_signature_adds_nothing(self):
        self.write_index(self.verified())
        with (
            mock.patch.object(signing, "cosign", return_value=self.fake),
            mock.patch.dict(os.environ, {"FAKE_COSIGN_FAIL": "1"}),
        ):
            out = self.add(code=1)
        self.assertIn("its signature doesn't check out", out)
        self.assertIn("none of the expected identities matched", out)
        self.assertIn("Nothing added.", out)
        self.assertFalse(self.packs_local.exists())
        self.assertFalse(self.linked("acme-deploy"))

    def test_without_cosign_a_signed_pack_needs_no_verify(self):
        self.write_index(self.verified())
        with mock.patch.object(signing, "cosign", return_value=None):
            out = self.add(code=1)
            self.assertIn("cosign, which isn't installed", out)
            self.assertIn("--no-verify", out)
            self.assertFalse(self.packs_local.exists())
            out = self.add(no_verify=True)
        self.assertIn(
            "WARN      acme-example is verified, but its signature isn't checked: cosign isn't installed (--no-verify)",
            out,
        )
        self.assertTrue(self.linked("acme-deploy"))

    def test_no_verify_never_skips_a_check_that_can_run(self):
        self.write_index(self.verified())
        with (
            mock.patch.object(signing, "cosign", return_value=self.fake),
            mock.patch.dict(os.environ, {"FAKE_COSIGN_FAIL": "1"}),
        ):
            out = self.add(code=1, no_verify=True)
        self.assertIn("its signature doesn't check out", out)
        self.assertFalse(self.packs_local.exists())

    def test_no_verify_adds_a_signed_pack_whose_bundle_is_missing(self):
        self.write_index(self.verified(bundle=None))
        with mock.patch.object(signing, "cosign", return_value=self.fake):
            out = self.add(no_verify=True)
        self.assertIn("isn't checked: the index has no signature bundle for it (--no-verify)", out)
        self.assertFalse((self.tmp / "cosign.json").exists())

    def test_cosign_that_wont_start_adds_nothing(self):
        self.write_index(self.verified())
        with mock.patch.object(signing, "cosign", return_value=[str(self.tmp / "no-such-cosign")]):
            out = self.add(code=1)
        self.assertIn("cosign didn't run", out)
        self.assertFalse(self.packs_local.exists())

    def test_an_official_pack_toml_id_under_a_community_entry_is_refused(self):
        toml = self.pack_work / "pack.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8").replace('id = "acme/acme-example"', 'id = "brainrc/python"'),
            encoding="utf-8",
        )
        git("commit", "-qam", "claim official", cwd=self.pack_work)
        git("tag", "v1.0.1", cwd=self.pack_work)
        git("push", "-q", str(self.tmp / "github/acme/acme-example.git"), "v1.0.1", cwd=self.pack_work)
        self.write_index(self.entry(git=self.github_url, tag="v1.0.1", id=None))
        out = self.add(code=1)
        self.assertIn("says it is the official pack brainrc/python, but the index lists it as community", out)
        self.assertFalse(self.packs_local.exists())

    def test_a_signed_pack_without_a_bundle_is_refused(self):
        self.write_index(self.verified(bundle=None))
        with mock.patch.object(signing, "cosign", return_value=self.fake):
            out = self.add(code=1)
        self.assertIn("no signature bundle", out)
        self.assertIn("pass --no-verify", out)

    def test_a_signed_pack_in_a_folder_signs_that_folders_tree(self):
        work = self.tmp / "packs-work"
        self.make_pack(work, "acme-example")
        git("clone", "-q", "--bare", str(work), str(self.tmp / "github/acme/acme-packs.git"))
        signer = "https://github.com/acme/acme-packs/.github/workflows/sign.yml"
        self.write_index(
            self.verified(git="https://github.com/acme/acme-packs.git", subdir="acme-example", signer=signer)
        )
        with mock.patch.object(signing, "cosign", return_value=self.fake):
            out = self.add()
        self.assertIn(f"signed by {signer}@refs/tags/v1.0.0", out)
        tree = subprocess.run(
            ["git", "rev-parse", "v1.0.0:acme-example"], cwd=work, capture_output=True, text=True, check=True
        ).stdout.strip()
        self.assertEqual(self.cosign_call()["blob"], signing.statement("acme-example", rev(work, "v1.0.0"), tree))

    @unittest.skipIf(os.name == "nt", "git on Windows may check links out as files")
    def test_a_folder_that_is_a_link_in_git_has_no_tree(self):
        work = self.tmp / "linked"
        (work / "real").mkdir(parents=True)
        (work / "real/pack.toml").write_text("x\n", encoding="utf-8")
        os.symlink("real", work / "pack")
        git("init", "-q", "-b", "main", cwd=work)
        git("add", "-A", cwd=work)
        git("commit", "-qm", "link", cwd=work)
        self.assertEqual(len(signing.tree_of(work, "real")), 40)
        with self.assertRaises(index.ConfigError) as caught:
            signing.tree_of(work, "pack")
        self.assertIn("isn't a folder in git", str(caught.exception))

    def test_community_pack_warns(self):
        self.write_index(self.entry(git=self.github_url))
        out = self.add()
        self.assertIn("WARN      acme-example is a community pack", out)
        self.assertFalse((self.tmp / "cosign.json").exists())


class TierRulesTest(IndexCase):
    def assert_refused(self, entry: dict, words: str) -> None:
        """A tier that doesn't fit makes that one entry unaddable; the rest of the index still loads."""
        self.write_index(entry, self.entry(name="acme-other", id=None))
        found = {e.name: e for e in index.load(str(self.index_file))}
        self.assertIn(words, found["acme-example"].tier_problem() or "")
        self.assertIsNone(found["acme-other"].tier_problem())
        with self.assertRaises(index.ConfigError) as caught:
            index.stage(found["acme-example"])
        self.assertIn("can't add it", str(caught.exception))

    def assert_unreadable(self, entry: dict, words: str) -> None:
        self.write_index(entry)
        with self.assertRaises(index.ConfigError) as caught:
            index.load(str(self.index_file))
        self.assertIn(words, str(caught.exception))

    def test_index_tiers_must_fit_the_pack(self):
        gh = "https://github.com/acme/acme-example.git"
        self.assert_refused(self.entry(tier="official"), "isn't an official pack ID")
        self.assert_refused(self.entry(id="brainrc/python", tier="official"), "isn't a github.com/brainrc repo")
        self.assert_refused(self.entry(id="brainrc/python", tier="community"), "lists it as community")
        self.assert_refused(self.entry(git=gh, tier="verified"), "`signer` must be its signing workflow")
        self.assert_refused(
            self.entry(git=gh, tier="verified", signer="https://github.com/other/repo/.github/workflows/sign.yml"),
            "isn't in its own repo",
        )
        self.assert_refused(self.entry(git=gh, tier="verified", signer=SIGNER, id=None), "needs its `id`")
        self.assert_unreadable(
            self.entry(git=gh, tier="verified", signer=SIGNER, bundle="../outside.json"),
            "must be a path inside the index",
        )
        self.assert_unreadable(
            self.entry(git=gh, tier="verified", signer=SIGNER, bundle=str((self.tmp / "abs.json").resolve())),
            "must be a path inside the index",
        )
        self.assert_unreadable(self.entry(tier="trusted"), "packs.json")
        self.assert_unreadable(self.entry(tag="v1;x"), "`tag` may hold only")

    def test_search_marks_an_entry_whose_tier_doesnt_fit(self):
        self.write_index(self.entry(tier="official"), self.entry(name="acme-other", id=None))
        code, out = quiet(index.cmd_search, [], str(self.index_file))
        self.assertEqual(code, 0)
        self.assertIn("can't add: [acme-example] is listed as official", out)
        self.assertIn("acme-other", out)

    def test_official_pack_identity_is_its_repos_sign_workflow(self):
        e = index.Entry(
            name="python",
            id="brainrc/python",
            git="https://github.com/brainrc/packs.git",
            tag="v0.2.0",
            subdir="python",
            tier="official",
        )
        self.assertEqual(e.identity(), "https://github.com/brainrc/packs/.github/workflows/sign.yml")
        self.assertEqual(index.Entry(name="x", git="file:///x", tag="v1").tier, "community")
        self.assertEqual(
            index.Entry(
                name="go",
                id="brainrc/go",
                git="https://github.com/BrainRC/Packs",
                tag="go-v1",
                subdir="go",
                tier="official",
            ).identity(),
            "https://github.com/brainrc/packs/.github/workflows/sign.yml",
        )

    def test_statement_is_four_lines(self):
        self.assertEqual(
            signing.statement("python", "a" * 40, "b" * 40),
            f"brainrc-pack v1\npack python\ncommit {'a' * 40}\ntree {'b' * 40}\n",
        )


if __name__ == "__main__":
    unittest.main()
