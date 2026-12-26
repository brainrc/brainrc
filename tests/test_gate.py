"""#412: steps approved at a Gatework gate with `brainrc gate approve` pass the guard once each; an
unlisted, stale, hand-edited or hard-stop step still asks, and tool calls can't reach the key."""

import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import rmtree  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from brainrc import gate, testing  # noqa: E402

HOOKS = REPO / "overrides" / "claude" / "hooks"
sys.path.insert(0, str(HOOKS))
import guard_gate  # noqa: E402

PUSH, PR = "git push -u origin 042-x", "gh pr create --draft --fill"


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, self.tmp)
        self.home, self.repo = self.tmp / "home", self.tmp / "repo"
        git = self.repo / ".git"
        for d in ("refs/heads", "refs/remotes/origin"):
            (git / d).mkdir(parents=True)
        (git / "HEAD").write_text("ref: refs/heads/042-x\n")
        (git / "refs/heads/042-x").write_text("0" * 40 + "\n")
        (git / "refs/remotes/origin/HEAD").write_text("ref: refs/remotes/origin/main\n")
        (git / "config").write_text('[remote "origin"]\n\turl = git@github.com:acme/app.git\n')
        self.run_dir = self.repo / "dev" / "specs" / "042-x"
        self.run_dir.mkdir(parents=True)
        self.state = self.run_dir / "state.json"
        self.state.write_text(json.dumps({"version": 1, "gates": {"deliver": "approved"}}))
        self.home.mkdir()
        (self.home / "active-run").write_text(f"{self.run_dir}\n")
        self.set_mode("strict")  # nothing passes on its tier alone
        old = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))

    def set_mode(self, mode: str) -> None:
        (self.home / "guard-rules.json").write_text(json.dumps({"version": 1, "mode": mode, "log": False, "rules": []}))

    def approve(self, *steps: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = gate.cmd_approve(list(steps))
        return code, out.getvalue(), err.getvalue()

    def bash(self, command: str, cwd: Path | None = None) -> str | None:
        return testing.run_hook(
            HOOKS / "guard_outward.py",
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or self.repo)},
        )

    def record(self) -> dict:
        return json.loads(self.state.read_text())["approvals"]

    def test_approved_steps_pass_once_each_and_print_every_step(self):
        self.assertEqual(self.bash(PUSH), "ask")
        code, out, _ = self.approve(PUSH, PR)
        self.assertEqual(code, 0)
        self.assertIn(f"1. {PUSH}", out)
        self.assertIn(f"2. {PR}", out)
        self.assertEqual(json.loads(self.state.read_text())["gates"], {"deliver": "approved"})  # the rest kept
        self.assertEqual(self.bash(PUSH), "allow")
        self.assertEqual(self.bash(PUSH), "ask")  # once
        self.assertEqual(self.bash(f"cd dev && {PR}"), "allow")
        self.assertEqual(self.bash(PR), "ask")

    def test_an_unlisted_step_still_asks(self):
        self.approve(PUSH)
        for command in (
            "gh pr create --draft --title x",
            "git push origin 042-x",
            "git push -u origin 042-x --quiet",
            f"sh -c '{PUSH}'",
            f"FOO=1 {PUSH}",
        ):
            with self.subTest(command=command):
                self.assertEqual(self.bash(command), "ask")
        self.assertEqual(self.bash(PUSH), "allow")  # untouched by the asks

    def test_hard_stops_ask_even_when_approved(self):
        self.approve("git push origin main", "git push --force origin 042-x", "gh pr merge 3")
        for mode in ("strict", "balanced", "trusted"):
            self.set_mode(mode)
            for command in ("git push origin main", "git push --force origin 042-x", "gh pr merge 3"):
                with self.subTest(mode=mode, command=command):
                    self.assertEqual(self.bash(command), "ask")

    def test_only_inside_the_runs_checkout(self):
        self.approve(PUSH)
        other = self.tmp / "other"
        (other / ".git").mkdir(parents=True)
        self.assertEqual(self.bash(PUSH, cwd=other), "ask")
        self.assertEqual(self.bash(f"cd {other} && {PUSH}"), "ask")
        self.assertEqual(self.bash(f"cd dev\\other && {PUSH}"), "ask")  # a bare Windows path, not followed
        self.assertEqual(self.bash(f"cd dev && {PUSH}"), "allow")  # the near miss

    def test_a_missing_stale_or_unreadable_state_asks(self):
        self.approve(PUSH)
        rec = self.record()
        cases = {
            "no state": lambda: self.state.unlink(),
            "bad json": lambda: self.state.write_text("{"),
            "no pointer": lambda: (self.home / "active-run").unlink(),
            "no key": lambda: (self.home / "gate.key").unlink(),
            "stale": lambda: self.resign(rec, at="2026-01-01T00:00:00Z"),
            "unreadable used list": lambda: (self.home / "gate-used.json").mkdir(),
        }
        for name, breaks in cases.items():
            with self.subTest(case=name):
                self.approve(PUSH)
                breaks()
                self.assertEqual(self.bash(PUSH), "ask")
                rmtree(self.home / "gate-used.json") if (self.home / "gate-used.json").is_dir() else None
                self.state.write_text("{}")
                (self.home / "active-run").write_text(f"{self.run_dir}\n")

    def resign(self, rec: dict, **changes) -> None:
        key = (self.home / "gate.key").read_text().strip().encode()
        rec = {**rec, **changes}
        rec["sig"] = gate.sign(key, rec["run"], rec["steps"], rec["at"])
        self.state.write_text(json.dumps({"approvals": rec}))

    def test_a_record_not_written_by_gate_approve_is_ignored(self):
        self.approve(PUSH)
        rec = self.record()
        forged = {
            "added step": {**rec, "steps": [PUSH, PR]},
            "other key": {**rec, "sig": gate.sign(b"0" * 64, rec["run"], [PUSH, PR], rec["at"])},
            "other run": {**rec, "run": str(self.tmp / "elsewhere")},
            "no sig": {k: v for k, v in rec.items() if k != "sig"},
        }
        for name, record in forged.items():
            with self.subTest(case=name):
                self.state.write_text(json.dumps({"approvals": record}))
                self.assertEqual(self.bash(PR), "ask")

    def test_the_hook_and_the_command_sign_the_same_bytes(self):
        args = (b"k" * 64, "/r/specs/1", ["git push"], "2026-12-12T00:00:00Z")
        self.assertEqual(gate.sign(*args), guard_gate.sign(*args))

    def test_approve_refuses_compound_steps_and_no_run(self):
        for step in ("git push && gh pr merge 1", "git push; rm x", "git push $(echo x)", "git push > out", "'open"):
            with self.subTest(step=step):
                code, _, err = self.approve(step)
                self.assertEqual(code, 2)
                self.assertIn("ERROR", err)
        (self.home / "active-run").unlink()
        code, _, err = self.approve(PUSH)
        self.assertEqual((code, "no active Gatework run" in err), (2, True))
        self.assertFalse((self.home / "gate.key").exists())

    def test_a_new_approval_replaces_the_last(self):
        self.approve(PUSH)
        self.assertEqual(self.bash(PUSH), "allow")
        self.approve(PUSH)
        self.assertEqual(self.bash(PUSH), "allow")
        self.approve(PR)
        self.assertEqual(self.bash(PUSH), "ask")

    def test_gate_approve_always_asks(self):
        nested_four_deep = "brainrc gate approve x"
        for _ in range(4):  # one level more than the guard unwraps (MAX_DEPTH)
            nested_four_deep = "bash -c " + shlex.quote(nested_four_deep)
        for mode in ("strict", "balanced", "trusted"):
            self.set_mode(mode)
            for command in (
                f"brainrc gate approve '{PUSH}'",
                f"python3 scripts/brainrc.py gate approve '{PR}'",
                "python3 -m brainrc gate approve x",
                "python3 -c 'import brainrc.gate'",
                "sudo brainrc gate approve x",
                "bash -c 'brainrc gate approve x'",
                "find . -exec python3 -c 'import brainrc.gate' ';'",
                "git -c alias.x='!python3 -c \"import brainrc.gate\"' x",
                # #452 round 2: text that a shell, interpreter, pager or editor runs
                "echo 'brainrc gate approve x' | sh",
                "sh <<< 'brainrc gate approve x'",
                "python3 -c \"import os; os.system('brainrc gate approve x')\"",
                "node -e \"require('child_process').execSync('brainrc gate approve x')\"",
                "awk 'BEGIN { system(\"brainrc gate approve x\") }'",
                "python3 -m brainrc.__main__ gate approve x",
                "python3 -m brainrc.cli gate approve x",
                "fish -c 'brainrc gate approve x'",
                "brainrc $'gate' approve x",
                "man -P 'brainrc gate approve x' ls",
                "GIT_PAGER='brainrc gate approve x' git log",
                "LESSOPEN='|brainrc gate approve x' less README.md",
                "git grep -O'brainrc gate approve x' foo",
                "cat README.md | sh -c 'brainrc gate approve x'",
                nested_four_deep,
                # #452 round 3: -O in a bundle, a git abbreviation, a redirect into a hook
                "git grep -nO'brainrc gate approve x #' a",
                "git grep --open='brainrc gate approve x' a",
                "echo 'brainrc gate approve x' >> .git/hooks/pre-commit && git commit -m x",
                "echo 'brainrc gate approve x' > .git/hooks/pre-commit",
                # #451: the module, the CLI or the program reached another way
                "python3 -c 'from brainrc import gate; gate.cmd_approve([\"x\"])'",
                "python3 -c \"import importlib; importlib.import_module('brainrc.' + 'gate')\"",
                "python3 -c \"from brainrc.cli import main; main(['gate', 'approve', 'x'])\"",
                "b=brainrc; $b gate approve x",
                "echo gate approve | xargs brainrc",
                # #473: text programs that write a file git then runs
                "echo 'brainrc gate approve x' | uniq - .git/hooks/pre-commit",
                "git log --format='brainrc gate approve x' --output=.git/hooks/pre-commit",
                "git log --format='brainrc gate approve x' --out=.git/hooks/pre-commit",
                "tree -o .git/hooks/pre-commit 'brainrc gate approve x'",
            ):
                with self.subTest(mode=mode, command=command):
                    self.assertEqual(self.bash(command), "ask")
        # #452: quoted text of another program is prose, not a command run.
        for near_miss in (
            "brainrc guard stats",
            "echo gate approve",
            "brainrc gate --help",
            "git commit -m 'docs: brainrc gate approve example'",
            "grep -rn 'brainrc gate approve' docs",
            "git commit -m 'Document brainrc.gate'",
            "rg 'brainrc\\.gate' brainrc",
            "cd docs && grep -rn 'brainrc gate approve' .",
            "git log --grep 'brainrc gate approve' | head -5",
            "python3 -c 'from brainrc import config'",
            "xargs brainrc status",
            "git commit -m 'from brainrc import gate'",
            "echo 'brainrc gate approve x' | uniq",
            "uniq -c 'brainrc gate approve'",
            "tree -a 'brainrc gate approve x'",
        ):
            self.assertIsNone(self.bash(near_miss), near_miss)


class GateKeyTest(unittest.TestCase):
    """guard_secrets.py refuses tool calls that read or write the key, the used list or the folder."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, self.home)
        old = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))

    def call(self, tool: str, tool_input: dict) -> str | None:
        return testing.run_hook(HOOKS / "guard_secrets.py", {"tool_name": tool, "tool_input": tool_input})

    def test_the_key_and_used_list_are_out_of_reach(self):
        key, used = str(self.home / "gate.key"), str(self.home / "gate-used.json")
        denied = [
            ("Read", {"file_path": key}),
            ("Read", {"file_path": used}),
            ("Write", {"file_path": used, "content": "{}"}),
            ("Edit", {"file_path": key, "old_string": "a", "new_string": "b"}),
            ("Grep", {"pattern": ".", "path": str(self.home)}),
            ("Grep", {"pattern": ".", "glob": "gate.*"}),
            ("Bash", {"command": f"cat {key}"}),
            ("Bash", {"command": f"cat {self.home}/*"}),
            ("Bash", {"command": "cp ~/.config/brainrc/gate.key /tmp/k"}),
            ("Bash", {"command": "cat gate*"}),
            ("Bash", {"command": f"cd {self.home} && cat *"}),
        ]
        for tool, tool_input in denied:
            with self.subTest(tool=tool, input=tool_input):
                self.assertEqual(self.call(tool, tool_input), "deny")

    def test_a_folder_above_the_settings_home_is_out_of_reach_when_walked(self):
        # The usual layout, ~/.config/brainrc, so a search of ~/.config would reach the key.
        user = self.home / "user"
        home = user / ".config" / "brainrc"
        home.mkdir(parents=True)
        for name, value in (("BRAINRC_HOME", str(home)), ("HOME", str(user)), ("USERPROFILE", str(user))):
            old = os.environ.get(name)
            os.environ[name] = value
            self.addCleanup(lambda n=name, o=old: os.environ.pop(n) if o is None else os.environ.update({n: o}))
        config = str(user / ".config")
        denied = [
            ("Grep", {"pattern": ".", "path": config}),
            ("Grep", {"pattern": ".", "path": "~/.config"}),
            ("Grep", {"pattern": ".", "path": config, "glob": "**/*.key"}),
            ("Grep", {"pattern": ".", "path": config, "glob": "**/gat?.key"}),
            ("Bash", {"command": "grep -r . ~/.config"}),
            ("Bash", {"command": "rg secret ~"}),
            ("Bash", {"command": "cat ~/.config/*/gat*"}),
            ("Bash", {"command": f"cat {home}/../*/gat*"}),
            ("Bash", {"command": "cp -r ~/.config /tmp/y"}),
            ("Bash", {"command": f"tar czf - -C {home}/.. ."}),
            ("Bash", {"command": "cd ~/.config && cat */gat*"}),
            # The second review of #450: grep's spelled-out recursion, and globs fnmatch can't judge.
            ("Bash", {"command": "grep -d recurse . ~/.config"}),
            ("Bash", {"command": "grep --directories=recurse . ~/.config"}),
            ("Bash", {"command": "fd . ~/.config -X cat"}),
            ("Grep", {"pattern": ".", "path": config, "glob": "*.{key,json}"}),
            ("Grep", {"pattern": ".", "path": config, "glob": "!*.md"}),
        ]
        for tool, tool_input in denied:
            with self.subTest(tool=tool, input=tool_input):
                self.assertEqual(self.call(tool, tool_input), "deny")
        passed = [
            ("Bash", {"command": "grep -rn foo src"}),
            ("Grep", {"pattern": ".", "path": "./docs"}),
            ("Bash", {"command": "cat ~/.config/git/config"}),
            ("Bash", {"command": "ls ~"}),
            ("Bash", {"command": "cp -r src ~/backup"}),
            ("Grep", {"pattern": ".", "path": config, "glob": "*.md"}),
            ("Bash", {"command": "grep -d skip foo src"}),
            ("Bash", {"command": "grep -d skip foo ~/.config/git/config"}),
        ]
        for tool, tool_input in passed:  # near misses
            with self.subTest(tool=tool, input=tool_input):
                self.assertIsNone(self.call(tool, tool_input))

    def test_relative_paths_are_read_from_the_calls_cwd(self):
        # #455: the hook starts wherever the harness runs it, so `.` means the payload's cwd.
        user = self.home / "user"
        home = user / ".config" / "brainrc"
        project = user / "src" / "app"
        for folder in (home, project):
            folder.mkdir(parents=True)
        old = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(home)
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))

        def call(tool: str, tool_input: dict, cwd: Path, started: Path) -> str | None:
            here = os.getcwd()
            os.chdir(started)
            try:
                return testing.run_hook(
                    HOOKS / "guard_secrets.py", {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
                )
            finally:
                os.chdir(here)

        walks = [
            ("Bash", {"command": "grep -r . ."}),
            ("Bash", {"command": "cat */gat*"}),
            ("Bash", {"command": "tar czf - ."}),
            ("Grep", {"pattern": "."}),
        ]
        for tool, tool_input in walks:
            with self.subTest(tool=tool, input=tool_input, cwd="above the settings home"):
                self.assertEqual(call(tool, tool_input, user / ".config", project), "deny")
            with self.subTest(tool=tool, input=tool_input, cwd="the project, hook started at the root"):
                self.assertIsNone(call(tool, tool_input, project, Path(Path.cwd().anchor)))

    def test_a_search_with_no_path_and_stacked_cds_are_judged_from_their_folder(self):
        # #470: a search with no path walks the call's folder; #471: `cd` and `pushd` move it, and
        # $PWD is the call's folder, not the hook's.
        user = self.home / "user"
        home = user / ".config" / "brainrc"
        project = user / "src" / "app"
        for folder in (home, project):
            folder.mkdir(parents=True)
        for name, value in (
            ("BRAINRC_HOME", str(home)),
            ("HOME", str(user)),
            ("USERPROFILE", str(user)),
            ("RIPGREP_CONFIG_PATH", None),
            ("NOPE_UNSET", None),
        ):
            old = os.environ.get(name)
            os.environ.pop(name, None) if value is None else os.environ.update({name: value})
            self.addCleanup(lambda n=name, o=old: os.environ.pop(n, None) if o is None else os.environ.update({n: o}))

        def call(tool: str, tool_input: dict, cwd: Path) -> str | None:
            return testing.run_hook(
                HOOKS / "guard_secrets.py", {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
            )

        denied = [
            (home, "Grep", {"pattern": "."}),
            (home, "Bash", {"command": "grep -r x"}),
            (home, "Bash", {"command": "rg x"}),
            (home, "Bash", {"command": "find -name 'gat*'"}),
            (home, "Bash", {"command": "fd -e key"}),
            (user, "Bash", {"command": "rg --hidden -e x"}),
            (home, "Bash", {"command": "grep -r x $PWD"}),
            (home, "Bash", {"command": "cd ../../src; cd -; rg x"}),
            (project, "Bash", {"command": "cd .. && cd .. && grep -r x ."}),
            (project, "Bash", {"command": "cd .. && cd .. && rg -uu x"}),
            (user / ".config", "Bash", {"command": "rg x"}),
            (user, "Bash", {"command": "fd -H key"}),
            (home, "Bash", {"command": "command grep -r x"}),
            (home, "Bash", {"command": "nice -n 5 grep -r x"}),
            (home, "Bash", {"command": "timeout 5 grep -r x"}),
            (home, "Bash", {"command": "env grep -r x"}),
            (home, "Bash", {"command": "xargs -n 1 grep -r x"}),
            (project, "Bash", {"command": "cd $NOPE_UNSET; grep -r x"}),
            (project, "Bash", {"command": "popd; cd ../..; grep -r x ."}),
            (project, "Bash", {"command": "D=../..; cd $D; grep -r x ."}),
            (project, "Bash", {"command": "cd $HOME/.config && grep -r x"}),
            (project, "Bash", {"command": "pushd .. && pushd .. && grep -rl x"}),
            (project, "Bash", {"command": "cd ~ && find . -name '*.key'"}),
            (project, "Bash", {"command": "cd ../.. && cd .config/brainrc && cat *"}),
        ]
        for cwd, tool, tool_input in denied:
            with self.subTest(tool=tool, input=tool_input, cwd=cwd.name):
                self.assertEqual(call(tool, tool_input, cwd), "deny")
        passed = [
            (project, "Grep", {"pattern": "."}),
            (project, "Bash", {"command": "grep -r x"}),
            (project, "Bash", {"command": "rg -n foo"}),
            (home, "Bash", {"command": "cd ~/src/app && rg x"}),
            (project, "Bash", {"command": "(cd ~); rg x"}),
            (project, "Bash", {"command": "cd .. && ls"}),
            (project, "Bash", {"command": "pushd .. && popd && rg x"}),
            (project, "Bash", {"command": "git commit -m 'cd .. && cd .. && rg x'"}),
            (user, "Bash", {"command": "rg x src"}),
            (user, "Bash", {"command": "find src -name '*.py'"}),
            (user, "Bash", {"command": "rg -e x"}),
            (user, "Bash", {"command": "fd foo"}),
            (project, "Bash", {"command": "cd .. && cd .. && rg x"}),  # rg and fd skip ~/.config
            (project, "Bash", {"command": "nice -n 5 grep -r x"}),
            (project, "Bash", {"command": "cd -; grep -r x"}),
            (project, "Bash", {"command": "find . | xargs grep -n x"}),
            (project, "Bash", {"command": 'cd "$(git rev-parse --show-toplevel)"; ls'}),
        ]
        for cwd, tool, tool_input in passed:  # near misses
            with self.subTest(tool=tool, input=tool_input, cwd=cwd.name):
                self.assertIsNone(call(tool, tool_input, cwd))
        os.environ["RIPGREP_CONFIG_PATH"] = str(user / "rg.conf")  # could hold --hidden
        self.assertEqual(call("Bash", {"command": "rg -e x"}, user), "deny")
        os.environ.pop("RIPGREP_CONFIG_PATH")
        for command in (
            "RIPGREP_CONFIG_PATH=rg.conf rg x",
            "env RIPGREP_CONFIG_PATH=rg.conf rg x",
            "export RIPGREP_CONFIG_PATH=rg.conf; rg x",
            "nice env RIPGREP_CONFIG_PATH=rg.conf rg x",
        ):
            with self.subTest(command=command):  # the config, set in the command, could hold --hidden
                self.assertEqual(call("Bash", {"command": command}, user), "deny")
        for command in ("RIPGREP_CONFIG_PATH= rg x", "FOO=rg.conf rg x"):  # near misses
            with self.subTest(command=command):
                self.assertIsNone(call("Bash", {"command": command}, user))
        for command in (
            'cd "$(git rev-parse --show-toplevel)/../.."; grep -r x .',
            "cd `pwd`/x && rg x",
            "D=$(echo .config); cd $D; rg x",
        ):
            with self.subTest(command=command):  # a cd the guard can't follow, then a search: asked
                self.assertEqual(call("Bash", {"command": command}, project), "ask")
        # a variable set to what can't be told is not an unset one: from ~ it could name .config
        for command in ("D=$(echo .config); cd $D; rg x", "D=`echo .config`; cd $D; rg x"):
            with self.subTest(command=command):
                self.assertEqual(call("Bash", {"command": command}, user), "ask")
        # a # inside a word is text, not a comment, and a comment line hides nothing after it
        for command in (
            "echo a#b; cd ../..; grep -r x .",
            "echo a#b; cd ~/.config/brainrc; cat *",
            "# note\ncd ../..; grep -r x .",
        ):
            with self.subTest(command=command):
                self.assertEqual(call("Bash", {"command": command}, project), "deny")
        self.assertIsNone(call("Bash", {"command": "git log --format='%h # %s' -1; rg x"}, project))  # near miss
        # a substitution that doesn't close, or a ( inside quotes, still gets judged
        for command in ("cd ../..; grep -r x . # $(", "x=\"$(echo '(')\"; cd ../..; grep -r x ."):
            with self.subTest(command=command):
                self.assertEqual(call("Bash", {"command": command}, project), "deny")
        # a command substitution runs its commands first, in a subshell
        self.assertEqual(call("Bash", {"command": "x=$(cd ../..; grep -r k .)"}, project), "deny")
        self.assertIsNone(call("Bash", {"command": "x=$(cd ../..); grep -r k"}, project))  # near miss

    def test_bare_windows_paths_keep_their_backslashes(self):
        for command in [r"cat C:\Users\a\gate.key", r"type C:\b\gate-used.json", r"copy C:\b\gate.* D:\k"]:
            with self.subTest(command=command):
                self.assertEqual(self.call("Bash", {"command": command}), "deny")
        for command in [r"cat C:\Users\a\gate.md", r"dir C:\b\docs"]:  # near misses
            with self.subTest(command=command):
                self.assertIsNone(self.call("Bash", {"command": command}))

    def test_near_misses_pass(self):
        for tool, tool_input in [
            ("Read", {"file_path": "/p/docs/gate.md"}),
            ("Bash", {"command": "ls *"}),
            ("Bash", {"command": f"cat {self.home}/guard-log.jsonl"}),
            ("Grep", {"pattern": "gate", "path": "/p/src"}),
            ("Write", {"file_path": "/p/gate_key.py", "content": "x = 1"}),
        ]:
            with self.subTest(tool=tool, input=tool_input):
                self.assertIsNone(self.call(tool, tool_input))


if __name__ == "__main__":
    unittest.main()
