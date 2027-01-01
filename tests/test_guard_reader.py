"""The command reader every guard reads commands through (#511), guard_common.read_command: what it
makes of the shapes review kept finding, and the folded #479, #481 and #485 cases that need a call
run from the settings home or a home under a hidden folder, which tests/guard_samples.py can't set."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "overrides" / "claude" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import guard_common  # noqa: E402
import guard_outward  # noqa: E402
import guard_secrets  # noqa: E402
from support import rmtree  # noqa: E402


def words(command: str) -> list[list[str]]:
    return [s.words for s in guard_common.read_command(command).commands]


class ReaderTest(unittest.TestCase):
    def test_splits_on_every_operator_and_newline(self):
        self.assertEqual(words("a; b && c || d | e & f\ng"), [["a"], ["b"], ["c"], ["d"], ["e"], ["f"], ["g"]])

    def test_quotes_and_escapes_are_removed_and_marked(self):
        [s] = guard_common.read_command("'git' \"pu\"sh a\\ b $'c\\'d'").commands
        self.assertEqual(s.words, ["git", "push", "a b", "c'd"])
        self.assertEqual(s.quoted, [True, True, True, True])

    def test_opens_shells_eval_substitutions_and_backticks(self):
        cases = {
            "bash -c 'git push'": ["git", "push"],
            'sh -lc "git push"': ["git", "push"],
            'eval "git push"': ["git", "push"],
            "echo $(git push)": ["git", "push"],
            'echo "$(git push)"': ["git", "push"],
            "echo `git push`": ["git", "push"],
            "cat <(git push)": ["git", "push"],
            "echo 'git push' | sh": ["git", "push"],
            "printf 'git push\\n' | bash": ["git", "push"],
            "sh <<'EOF'\ngit push\nEOF": ["git", "push"],
            "bash <<< 'git push'": ["git", "push"],
            "cat <<'EOF' | sh\ngit push\nEOF": ["git", "push"],
        }
        for command, inner in cases.items():
            with self.subTest(command=command):
                reading = guard_common.read_command(command)
                self.assertIsNone(reading.unreadable)
                self.assertIn(inner, [s.words for s in reading.commands])

    def test_a_heredoc_body_is_no_command_unless_a_shell_reads_it(self):
        self.assertEqual(words("cat <<'EOF'\ngit push\nEOF"), [["cat"]])
        [s] = guard_common.read_command("cat > f <<'EOF'\nit's here\nEOF").commands
        self.assertEqual((s.stdin, s.redirects), ("it's here\n", [(">", "f"), ("<<", "EOF")]))
        # an unquoted heredoc's substitutions run, whatever reads it
        self.assertIn(["git", "push"], words("cat <<EOF\n$(git push)\nEOF"))
        self.assertEqual(words("cat <<'EOF'\n$(git push)\nEOF"), [["cat"]])

    def test_arithmetic_is_no_heredoc(self):
        self.assertEqual(words("echo $((1<<X))\nrm f\nX"), [["echo", "$((1<<X))"], ["rm", "f"], ["X"]])

    def test_case_patterns_and_comments_dont_close_a_substitution(self):
        self.assertEqual(words("echo $(case a in a) cd x;; esac; ls)")[:2], [["cd", "x"], ["ls"]])
        self.assertEqual(words("echo $(ls # see )\n)")[0], ["ls"])
        self.assertEqual(words("echo a#b # c"), [["echo", "a#b"]])

    def test_reserved_words_groups_and_functions(self):
        self.assertEqual(words("if true; then git push; fi"), [["true"], ["git", "push"]])
        self.assertEqual(words("{ cd x; }; ls"), [["cd", "x"], ["ls"]])
        self.assertEqual(words("f() { git push; }; f"), [["git", "push"], ["f"]])
        self.assertEqual(words("for d in a b; do ls $d; done"), [["d=`...`"], ["ls", "$d"]])

    def test_variables_the_command_sets_are_filled_in(self):
        self.assertEqual(words("G=git; $G push"), [["G=git"], ["git", "push"]])
        self.assertEqual(words('G="git push"; $G origin'), [["G=git push"], ["git", "push", "origin"]])
        self.assertEqual(words('G="git push"; "$G"'), [["G=git push"], ["git push"]])
        self.assertEqual(words("$EDITOR f"), [["$EDITOR", "f"]])

    def test_the_new_wrappers(self):
        for wrapper in ("stdbuf -oL", "ionice -c 3", "setsid", "chrt -f 10", "taskset -c 0", "env -S 'X=1'"):
            with self.subTest(wrapper=wrapper):
                [s] = guard_common.read_command(f"{wrapper} git push").commands
                self.assertEqual(s.run, ["git", "push"])

    def test_prose_is_a_quoted_text_argument(self):
        cases = {
            'echo "git push"': {1},
            "echo git push": set(),  # unquoted words stay words
            'rg "gh pr create" docs': {1},
            'rg -e "gh pr" -e "git push" docs': {2, 4},
            'grep -rn "a b" .': {2},
            'git commit -am "a b"': {3},
            'git grep -n "a b"': {3},
            'cat "a b"': set(),  # a file's name
            'python3 -c "a b"': set(),  # code
        }
        for command, prose in cases.items():
            with self.subTest(command=command):
                self.assertEqual(guard_common.read_command(command).commands[0].prose, prose)

    def test_what_it_cant_read_it_says_and_keeps_every_word(self):
        for command in ("echo 'x", 'echo "x', "echo $(x", "echo `x", "echo ${x"):
            with self.subTest(command=command):
                reading = guard_common.read_command(command)
                self.assertTrue(reading.unreadable)
                self.assertEqual(reading.commands[-1].words, command.split())

    def test_unreadable_asks_and_is_a_hard_stop(self):
        found = guard_outward.assess_bash("git status; echo 'x", {"rules": [], "mode": "trusted"}, Path.cwd())
        self.assertEqual(found and found[:2], ("ask", "unreadable"))


class FromTheSettingsHomeTest(unittest.TestCase):
    """#481 cases where the call runs in the settings home, or the home sits under a hidden folder."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, self.tmp)
        self.home = self.tmp / ".config" / "brainrc"
        self.home.mkdir(parents=True)
        old = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))

    def decide(self, command: str, cwd: Path) -> tuple[str, str] | None:
        found = guard_secrets.decide("Bash", {"command": command}, str(cwd))
        return (found[0], found[2]) if found else None

    def test_searches_run_in_the_settings_home_are_denied(self):
        for command in [
            "stdbuf -oL rg x",
            "ionice -c 3 rg x",
            "setsid rg x",
            "chrt -f 10 rg x",
            "taskset -c 0 rg x",
            "G=grep; $G -r x",
            'eval "grep -r x"',
            "ugrep -r x",
            "git grep --no-index x",
            "pushd /; pushd; rg x",  # a bare pushd swaps back
        ]:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, self.home), ("deny", "gate-file"))

    def test_a_searcher_told_to_walk_hidden_folders(self):
        self.assertIsNone(self.decide("rg x", self.tmp))  # rg skips .config by default
        for command in [
            "echo '!.config' > .ignore; rg x",
            "declare -x RIPGREP_CONFIG_PATH=/tmp/rc; rg x",
            "env -S 'RIPGREP_CONFIG_PATH=/tmp/rc rg x'",
        ]:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, self.tmp), ("deny", "gate-file"))

    def test_a_search_of_a_folder_a_substitution_names_there_asks(self):
        self.assertEqual(self.decide("grep -r x $(printf x)", self.home), ("ask", "gate-file-unsure"))
        (self.tmp / "work").mkdir()
        self.assertIsNone(self.decide("grep -r x $(git ls-files)", self.tmp / "work"))  # nowhere near the home


class OutwardReadingTest(unittest.TestCase):
    """#481: a # inside a word isn't a comment, so the step after it is read, and tier 1 stays tier 1."""

    def test_a_hash_inside_a_word(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, tmp)
        repo = tmp / "repo"
        (repo / ".git" / "refs" / "remotes" / "origin").mkdir(parents=True)
        (repo / ".git" / "refs" / "heads").mkdir(parents=True)
        (repo / ".git" / "HEAD").write_text("ref: refs/heads/feat\n", encoding="utf-8")
        (repo / ".git" / "refs" / "heads" / "feat").write_text("0" * 40 + "\n", encoding="utf-8")
        (repo / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text(
            "ref: refs/remotes/origin/main\n", encoding="utf-8"
        )
        conf = {"rules": [], "mode": "balanced"}
        found = guard_outward.assess_bash("echo a#b && git push origin feat", conf, repo)
        self.assertEqual(found and found[:2], ("allow", "git-push"))


if __name__ == "__main__":
    unittest.main()
