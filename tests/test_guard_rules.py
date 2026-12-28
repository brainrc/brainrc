"""Declarative guard rules in pack.toml (#141): validate, the render apply writes, and its pruning."""
import json
import shutil
import unittest

from brainrc import guard
from brainrc.config import ConfigError
from brainrc.sources import Source, load_pack
from brainrc.validate import pack_toml_findings

from test_brainrc import REPO, TempRepoCase, install_harnesses, quiet
from support import home_env, restore_home, saved_home
import brainrc

ACME = REPO / "examples/pack-acme"


class GuardRulesTest(TempRepoCase):
    def pack(self, toml: str) -> Source:
        root = self.repo / "packs/acme"
        root.mkdir(parents=True, exist_ok=True)
        (root / "pack.toml").write_text('name = "acme"\nrequires_core = ">=0"\n' + toml)
        return load_pack(root, "acme")

    def test_the_acme_rules_render_with_the_packs_scope(self):
        rules = json.loads(guard.render([Source("core", self.repo), load_pack(ACME, "acme")]))["rules"]
        deny = next(r for r in rules if r["action"] == "deny")
        self.assertEqual(deny["match"], ["acme-deploy", "prod"])
        self.assertEqual(deny["pack"], "acme")
        self.assertIn("github.com/acme/*", deny["scope"]["remotes"])
        ask = next(r for r in rules if r["action"] == "ask")
        self.assertEqual(ask["tool"], "mcp__acme-jira__*transition*")
        self.assertIsNone(ask["match"])

    def test_a_rule_scope_replaces_the_packs(self):
        src = self.pack('[scope]\nremotes = ["github.com/acme/*"]\n[[guard.ask]]\nmatch = "acme-db drop"\n'
                        'reason = "drops a database"\nscope = { kube_contexts = ["acme-*"] }\n')
        self.assertEqual(guard.rules([src])[0]["scope"], {"kube_contexts": ["acme-*"]})

    def test_no_rules_render_nothing(self):
        self.assertIsNone(guard.render([Source("core", self.repo), self.pack("")]))

    def test_validate_names_each_bad_rule(self):
        src = self.pack('[[guard.deny]]\nreason = "neither"\n'
                        '[[guard.deny]]\nmatch = "x"\ntool = "mcp__a__b"\nreason = "both"\n'
                        '[[guard.ask]]\nmatch = "acme \'unclosed"\nreason = "bad quote"\n'
                        '[[guard.ask]]\ntool = "acme_delete"\nreason = "no mcp__"\n'
                        '[[guard.ask]]\nmatch = "acme-x"\n'
                        '[[guard.block]]\nmatch = "acme-x"\nreason = "unknown action"\n')
        errors, warnings = pack_toml_findings(src)
        text = "\n".join(errors)
        self.assertIn("guard.deny[0]: set `match` (a command), `tool`", text)
        self.assertIn("guard.deny[1]: set `match`", text)
        self.assertIn("guard.ask[0]: `match` can't be split", text)
        self.assertIn("guard.ask[1]: `tool` must be a string that starts with mcp__", text)
        self.assertTrue(any("guard.ask[2]" in e and "reason" in e for e in errors), errors)
        self.assertTrue(any("guard.block" in w for w in warnings), warnings)
        self.assertEqual(guard.rules([src]), [])  # every one is malformed, so none is enforced

    def test_an_allow_renders_and_validates(self):
        src = self.pack('[[guard.allow]]\nmatch = "acme-deploy staging"\nreason = "routine"\n'
                        '[[guard.allow]]\ntool = "mcp__acme-jira__get*"\nreason = "reads"\n')
        self.assertEqual(pack_toml_findings(src)[0], [])
        rules = json.loads(guard.render([src]))["rules"]
        self.assertEqual([(r["action"], r["match"]) for r in rules],
                         [("allow", ["acme-deploy", "staging"]), ("allow", None)])

    def test_an_allow_over_a_hard_stop_or_a_shell_fails_validate(self):
        for match, stop in [("git push", "git push --force origin main"), ("git", "git push --force origin main"),
                            ("terraform", "terraform apply"), ("kubectl *", "kubectl delete pod x"),
                            ("npm publish", "npm publish"), ("cat", "cat .env"), ("gh pr", "gh pr merge 1")]:
            with self.subTest(match=match):
                src = self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n')
                errors = pack_toml_findings(src)[0]
                self.assertTrue(any(f"would match `{stop}`" in e for e in errors), errors)
                self.assertEqual(guard.rules([src]), [])  # never rendered
        for match in ("bash", "sh -c", "xargs"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("runs whatever it's given" in e for e in errors), errors)
        for match in ("kubectl delete deployment", "terraform apply -target=*", "helm upgrade api", "gh pr --repo acme/app",
                      "aws ec2 terminate-instances", "rm -rf dist"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("a hard stop the guard always asks about" in e for e in errors), errors)
        for match in ("ssh build-*", "python3.12", "node", "pwsh -c", "npx prettier", "uvx ruff", "bunx x",
                      "pipx run x", "npm exec prettier", "pnpm dlx x", "uv tool run ruff", "npm create x",
                      "npm init *", "yarn create *", "pnpm create x", "bun x evil", "yarn node"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("runs whatever it's given" in e for e in errors), errors)
        for match in ("uv run *", "go run *", "bun *", "bun run *", "poetry run *", "hatch run *", "pdm run *",
                      "uv run bash", "poetry run python", "uv run --frozen *"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("which could run any file or program" in e for e in errors), errors)
        for match in ("pnpm --filter web exec *", "yarn workspace web dlx *", "docker compose exec *", "mise exec *"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("runs whatever it's given" in e for e in errors), errors)
        for match in ("pipenv run *", "bundle exec *", "docker run", "poetry run uv * *", "hatch env run *"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("which could run any file or program" in e for e in errors), errors)
        for match in ("uv run --python 3.12 *", "uv --directory web run *", "bun --cwd web *", "go run -tags x *"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("can't tell what that option does there" in e for e in errors), errors)
        for match in ("npm install *", "pip install *", "cargo install *", "uv pip install *", "go install *",
                      "npm in *", "npm isnt *", "npm link *", "bundle add *", "pip3.12 install *", "npm update *",
                      "npm up *", "pnpm up *", "yarn up *", "bun link *", "bun update *", "bundle update *",
                      "bundler add *", "composer update *"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("must name the packages" in e for e in errors), errors)
        for match in ("tsx", "java -jar", "awk", "python3.13t *", "python3-dbg *", "node22 *", "pythonw *",
                      "npm.cmd exec *", "heroku run *", "gcloud compute ssh *", "nodemon *", "py *", "py3 *",
                      "node-22 *", "node_22 *", "ruby-3.3 *", "ipython *", "graalpy *", "micropython *",
                      "truffleruby *", "php-cgi *", "bun1 *", "cscript *", "wscript *", "docker-compose exec *",
                      "docker-compose run *", "podman-compose run *", "az vm run-command invoke *",
                      "fly machine exec *", "railway run *", "doctl compute ssh *", "mosh *", "multipass exec *",
                      "lxc exec *", "composer run *"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("runs whatever it's given" in e for e in errors), errors)
        for match in ("npm install", "npm install left-pad", "pip install -r requirements.txt", "bundle exec rspec",
                      "uv --quiet run pytest", "docker run postgres:16", "pipenv run pytest", "php-cs-fixer fix",
                      "phpunit", "npm.cmd test", "pytest *", "rubocop *", "perltidy *", "node-gyp rebuild",
                      "npm ci", "npm outdated", "docker compose logs *"):
            with self.subTest(match=match):
                self.assertEqual(pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0], [])
        for tool in ("mcp__acme__create_*", "mcp__acme__update*", "mcp__acme__get_update*", "mcp__acme__query*",
                     "mcp__acme__*_create", "mcp__acme__get_*_and_delete", "mcp__acme__list_*_sync"):
            with self.subTest(tool=tool):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\ntool = "{tool}"\nreason = "r"\n'))[0]
                self.assertTrue(any("covers no tools" in e for e in errors), errors)
        for match in ("*", "acme-*", "python*"):
            with self.subTest(match=match):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{match}"\nreason = "r"\n'))[0]
                self.assertTrue(any("not `" in e and "a glob" in e for e in errors), errors)
        for tool in ("mcp__*", "mcp__*__get*", "mcp__gith?b__get*"):
            with self.subTest(tool=tool):
                errors = pack_toml_findings(self.pack(f'[[guard.allow]]\ntool = "{tool}"\nreason = "r"\n'))[0]
                self.assertTrue(any("must name one MCP server" in e for e in errors), errors)
        near = self.pack('[[guard.allow]]\nmatch = "gh pr create"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "terraform plan"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "kubectl get pods"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "make test"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "npm run test"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "go test"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "uv run pytest"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "npm run *"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "make *"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "just *"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "npm init"\nreason = "r"\n'
                         '[[guard.allow]]\nmatch = "make tool"\nreason = "r"\n'
                         '[[guard.allow]]\ntool = "mcp__acme__*"\nreason = "r"\n'
                         '[[guard.allow]]\ntool = "mcp__acme__create_issue"\nreason = "r"\n'
                         '[[guard.allow]]\ntool = "mcp__acme-jira__get*"\nreason = "r"\n')
        self.assertEqual(pack_toml_findings(near)[0], [])
        errors = pack_toml_findings(self.pack('[[guard.allow]]\npath = "~/.acme"\nreason = "r"\nscope = {}\n'))[0]
        self.assertTrue(any("goes under [[guard.deny]]" in e for e in errors), errors)

    def test_guard_local_toml_renders_mode_log_and_rules(self):
        local = self.settings_home / "guard.local.toml"
        self.settings_home.mkdir(parents=True, exist_ok=True)
        self.assertIsNone(guard.render([self.pack("")]))
        local.write_text('[guard]\nmode = "strict"\nlog = false\n[[guard.allow]]\nmatch = "make deploy-staging"\n'
                         'reason = "mine"\n[[guard.deny]]\nmatch = "acme-nuke"\nreason = "never"\n')
        data = json.loads(guard.render([self.pack("")]))
        self.assertEqual((data["mode"], data["log"]), ("strict", False))
        self.assertEqual([(r["pack"], r["action"], r["scope"]) for r in data["rules"]],
                         [("local", "deny", None), ("local", "allow", None)])
        local.write_text('[guard]\nlog = true\n')
        self.assertEqual(json.loads(guard.render([self.pack("")]))["mode"], "balanced")

    def test_a_broken_guard_local_toml_stops_the_render(self):
        self.settings_home.mkdir(parents=True, exist_ok=True)
        for text, error in [('[guard]\nmode = "lax"\n', "guard.mode must be one of"),
                            ('[guard]\nlog = "yes"\n', "guard.log must be true or false"),
                            ('[guard]\nfoo = 1\n', "unknown key `foo`"),
                            ('[[guard.allow]]\nmatch = "git push"\nreason = "r"\n', "would match"),
                            ('[[guard.allow]]\nmatch = "x"\n', "needs a `reason`"),
                            ('[guard\n', "guard.local.toml")]:
            with self.subTest(text=text):
                (self.settings_home / "guard.local.toml").write_text(text)
                with self.assertRaises(ConfigError) as caught:
                    guard.render([self.pack("")])
                self.assertIn(error, str(caught.exception))

    def test_a_match_that_is_not_a_string_fails_validate_and_never_crashes_a_render(self):
        src = self.pack('[[guard.deny]]\nmatch = ["acme-deploy", "prod"]\nreason = "r"\n'
                        '[[guard.deny]]\ntool = 3\nreason = "r"\n')
        errors, _ = pack_toml_findings(src)
        self.assertTrue(any("guard.deny[0]: `match` must be a string" in e for e in errors), errors)
        self.assertTrue(any("guard.deny[1]: `tool` must be a string" in e for e in errors), errors)
        self.assertIsNone(guard.render([src]))

    def test_a_path_or_a_wrapper_as_the_program_fails_validate(self):
        src = self.pack('[[guard.deny]]\nmatch = "./scripts/deploy.sh prod"\nreason = "r"\n'
                        '[[guard.deny]]\nmatch = "sudo reboot"\nreason = "r"\n')
        text = "\n".join(pack_toml_findings(src)[0])
        self.assertIn("guard.deny[0]: `match` must name the program alone (`deploy.sh`)", text)
        self.assertIn("guard.deny[1]: `match` starts with `sudo`", text)

    def test_the_wrappers_are_the_hooks(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("go", REPO / "overrides/claude/hooks/guard_outward.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        self.assertEqual(set(hook.WRAPPERS), set(guard.WRAPPERS))

    def test_path_and_host_rules_compile_to_the_claude_sandbox(self):
        src = self.pack('[scope]\nremotes = ["github.com/acme/*"]\n'
                        '[[guard.deny]]\npath = "~/.acme/credentials"\nreason = "acme keys"\nscope = {}\n'
                        '[[guard.deny]]\nhost = "*.acme.example"\nreason = "acme internal"\nscope = {}\n'
                        '[[guard.deny]]\nmatch = "acme-deploy prod"\nreason = "prod"\n'
                        'samples = ["acme-deploy prod"]\nnear_misses = ["acme-deploy staging"]\n')
        self.assertEqual(pack_toml_findings(src), ([], []))
        self.assertEqual(guard.sandbox([Source("core", self.repo), src], "claude"), {
            "filesystem": {"denyRead": ["~/.acme/credentials"], "denyWrite": ["~/.acme/credentials"]},
            "network": {"deniedDomains": ["*.acme.example"]}})
        self.assertEqual(guard.sandbox([src], "cursor"), {})  # no sandbox there
        self.assertEqual([r["match"] for r in guard.rules([src])], [["acme-deploy", "prod"]])  # hooks skip them

    def test_bad_path_and_host_rules_fail_validate_and_compile_to_nothing(self):
        src = self.pack('[scope]\nremotes = ["github.com/acme/*"]\n'
                        '[[guard.ask]]\npath = "~/.acme"\nreason = "r"\nscope = {}\n'
                        '[[guard.deny]]\npath = "relative/dir"\nreason = "r"\nscope = {}\n'
                        '[[guard.deny]]\nhost = "https://acme.example/x"\nreason = "r"\nscope = {}\n'
                        '[[guard.deny]]\npath = "~/.acme"\nreason = "the pack\'s scope can\'t hold"\n')
        text = "\n".join(pack_toml_findings(src)[0])
        self.assertIn("guard.ask[0]: a `path` rule goes under [[guard.deny]]", text)
        self.assertIn("guard.deny[0]: `path` must be a string that starts with ~/ or /", text)
        self.assertIn("guard.deny[1]: `host` must be a domain name", text)
        self.assertIn("guard.deny[2]: a `path` rule compiles to sandbox settings", text)
        trailing = self.pack('[[guard.deny]]\nhost = """acme.example\n"""\nreason = "r"\n')
        self.assertTrue(any("`host` must be a domain" in e for e in pack_toml_findings(trailing)[0]))
        self.assertEqual(guard.sandbox([src], "claude"), {})

    def test_an_unscoped_pack_needs_no_scope_on_its_sandbox_rules(self):
        src = self.pack('[[guard.deny]]\nhost = "acme.example"\nreason = "r"\n')
        self.assertEqual(pack_toml_findings(src), ([], []))
        self.assertEqual(guard.sandbox([src], "claude"), {"network": {"deniedDomains": ["acme.example"]}})

    def test_protect_gate_files_is_off_until_guard_local_toml_opts_in(self):
        src = self.pack('[[guard.deny]]\npath = "~/.acme/credentials"\nreason = "acme keys"\n')
        self.assertEqual(guard.sandbox([Source("core", self.repo), src], "claude"), {
            "filesystem": {"denyRead": ["~/.acme/credentials"], "denyWrite": ["~/.acme/credentials"]}})
        self.settings_home.mkdir(parents=True, exist_ok=True)
        (self.settings_home / "guard.local.toml").write_text("[sandbox]\nprotect_gate_files = false\n")
        self.assertEqual(guard.sandbox([src], "claude")["filesystem"]["denyRead"], ["~/.acme/credentials"])

    def test_protect_gate_files_adds_core_gate_paths_and_keeps_the_core_skip(self):
        self.settings_home.mkdir(parents=True, exist_ok=True)
        (self.settings_home / "guard.local.toml").write_text("[sandbox]\nprotect_gate_files = true\n")
        home = brainrc.tilde(self.settings_home)
        box = guard.sandbox([Source("core", self.repo)], "claude")
        self.assertEqual(box["filesystem"]["denyRead"], [f"{home}/gate.key"])
        self.assertEqual(box["filesystem"]["denyWrite"],
                         [f"{home}/gate.key", f"{home}/gate-used.json", f"{home}/guard-rules.json",
                          f"{home}/guard.local.toml"])
        self.assertNotIn("network", box)
        self.assertEqual(guard.sandbox([Source("core", self.repo)], "cursor"), {})

    def test_a_bad_sandbox_flag_stops_the_render(self):
        self.settings_home.mkdir(parents=True, exist_ok=True)
        for text, error in [("[sandbox]\nprotect_gate_files = \"yes\"\n", "must be true or false"),
                            ("[sandbox]\nfoo = true\n", "unknown key `foo`"),
                            ("sandbox = true\n", "`sandbox` must be a table")]:
            with self.subTest(text=text):
                (self.settings_home / "guard.local.toml").write_text(text)
                with self.assertRaises(ConfigError) as caught:
                    guard.render([self.pack("")])
                self.assertIn(error, str(caught.exception))

    def test_validate_flags_the_re_review_runners_and_installs_and_passes_its_near_misses(self):
        check = lambda m: pack_toml_findings(self.pack(f'[[guard.allow]]\nmatch = "{m}"\nreason = "r"\n'))[0]  # noqa: E731
        for match in ("irb *", "jython *", "wsl *", "ghci *", "sbcl *", "nu *", "ansible *", "tmux *", "oc rsh *",
                      "distrobox enter *"):
            with self.subTest(match=match):
                self.assertTrue(any("runs whatever it's given" in e for e in check(match)), check(match))
        for match in ("npm --prefix web update *", "pnpm -C web up *", "cargo binstall *", "go mod download *",
                      "apt-get install *", "brew tap *", "mise install *"):
            with self.subTest(match=match):
                self.assertTrue(any("must name the packages" in e for e in check(match)), check(match))
        for match in ("grep *", "rg *", "git grep *", "pytest *", "make shell", "cargo run --bin shell",
                      "npm get registry", "r2 *"):
            with self.subTest(match=match):
                self.assertEqual(check(match), [])

    def test_samples_must_be_decided_as_stated(self):
        src = self.pack('requires_api = "^1.4"\n'
                        '[[guard.deny]]\nmatch = "acme-deploy prod"\nreason = "r"\n'
                        'samples = ["sudo acme-deploy --wait prod", "acme-deploy staging"]\n'
                        'near_misses = ["acme-deploy-docs prod", "acme-deploy prod"]\n'
                        '[[guard.allow]]\nmatch = "acme-deploy staging"\nreason = "r"\n'
                        'samples = ["acme-deploy staging --wait"]\nnear_misses = ["acme-deploy --wait staging"]\n'
                        '[[guard.ask]]\ntool = "mcp__acme-jira__*transition*"\nreason = "r"\n'
                        'samples = ["mcp__acme_jira__transition_issue"]\nnear_misses = ["mcp__acme-jira__transition"]\n')
        errors, _ = pack_toml_findings(src)
        self.assertEqual(sorted(e.split(": ", 1)[1] for e in errors), [
            "guard.ask[0]: `near_misses` holds `mcp__acme-jira__transition`, which the rule matches",
            "guard.deny[0]: `near_misses` holds `acme-deploy prod`, which the rule matches",
            "guard.deny[0]: `samples` holds `acme-deploy staging`, which the rule doesn't match",
        ])

    def test_a_rule_without_samples_fails_from_pack_api_1_4_and_warns_before(self):
        rule = '[[guard.deny]]\nmatch = "acme-deploy prod"\nreason = "r"\nsamples = ["acme-deploy prod"]\n'
        sandbox = '[[guard.deny]]\npath = "~/.acme/key"\nreason = "r"\n'
        errors, _ = pack_toml_findings(self.pack('requires_api = "^1.4"\n' + rule + sandbox))
        self.assertEqual([e.split(": ", 1)[1] for e in errors],
                         ["guard.deny[0]: add `near_misses`: one or more commands or tools the rule must match, "
                          "and one or more it must not (docs/packs.md#guard-rules)"])
        for pin in ('requires_api = "^1"\n', 'requires_api = ">=1.2"\n', ""):
            with self.subTest(pin=pin):
                errors, warnings = pack_toml_findings(self.pack(pin + rule))
                self.assertEqual(errors, [])
                self.assertTrue(any("add `near_misses`" in w for w in warnings), warnings)

    def test_good_rules_pass_validate(self):
        errors, warnings = pack_toml_findings(load_pack(ACME, "acme"))
        self.assertEqual((errors, warnings), ([], []))


class ApplyGuardRulesTest(TempRepoCase):
    def setUp(self):
        super().setUp()
        self.old_home = saved_home()
        self.home = self.settings_home.parent / "home"
        self.home.mkdir()
        restore_home(home_env(self.home))
        install_harnesses(self.home)
        shutil.copytree(ACME, self.repo / "packs/acme")
        brainrc.permissions.ASSUME_YES = True

    def tearDown(self):
        brainrc.permissions.ASSUME_YES = False
        restore_home(self.old_home)
        super().tearDown()

    def test_apply_refuses_a_broken_guard_local_toml_and_writes_nothing(self):
        self.settings_home.mkdir(parents=True, exist_ok=True)
        (self.settings_home / "guard.local.toml").write_text('[guard]\nmode = "lax"\n')
        code, out = quiet(brainrc.cmd_sync, True)
        self.assertEqual(code, 1, out)
        self.assertIn("guard.mode must be one of", out)
        self.assertFalse((self.settings_home / "guard-rules.json").exists())
        (self.settings_home / "guard.local.toml").write_text('[guard]\nmode = "trusted"\n')
        code, out = quiet(brainrc.cmd_sync, True)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.settings_home / "guard-rules.json").read_text())["mode"], "trusted")

    def test_apply_writes_the_rules_and_prunes_them_when_the_pack_goes(self):
        rules = self.settings_home / "guard-rules.json"
        (self.repo / "packs.local.toml").write_text('[acme]\npath = "packs/acme"\n')
        code, out = quiet(brainrc.cmd_sync, True)
        self.assertEqual(code, 0, out)
        self.assertIn("acme-deploy", rules.read_text())
        code, out = quiet(brainrc.cmd_sync, False)
        self.assertNotIn("guard-rules.json", out)  # in sync
        (self.repo / "packs.local.toml").write_text('[acme]\npath = "packs/acme"\nenabled = false\n')
        code, out = quiet(brainrc.cmd_sync, False)
        self.assertIn("PRUNE", out)
        self.assertIn("guard-rules.json", out)
        code, out = quiet(brainrc.cmd_sync, True)
        self.assertEqual(code, 0, out)
        self.assertFalse(rules.exists())


if __name__ == "__main__":
    unittest.main()
