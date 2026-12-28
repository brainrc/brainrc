"""`brainrc sandbox`: srt config from the same deny lists as Claude Code's sandbox."""
import json
import unittest

from brainrc import guard, sandbox
from brainrc.sources import Source, load_pack

from test_brainrc import TempRepoCase
from test_cli_args import run
import brainrc


class SrtConfigTest(TempRepoCase):
    def pack(self, toml: str):
        root = self.repo / "packs/acme"
        root.mkdir(parents=True, exist_ok=True)
        (root / "pack.toml").write_text('name = "acme"\nrequires_core = ">=0"\n' + toml)
        (self.repo / "packs.local.toml").write_text('[acme]\npath = "packs/acme"\nenabled = true\n')
        return load_pack(root, "acme")

    def test_srt_deny_lists_match_the_claude_sandbox(self):
        src = self.pack('[[guard.deny]]\npath = "~/.acme/credentials"\nreason = "acme keys"\n'
                        '[[guard.deny]]\nhost = "*.acme.example"\nreason = "acme internal"\n')
        claude = guard.sandbox([Source("core", self.repo), src], "claude")
        cfg = sandbox.srt_config([Source("core", self.repo), src])
        self.assertEqual(cfg["filesystem"]["denyRead"], claude["filesystem"]["denyRead"])
        self.assertEqual(cfg["filesystem"]["denyWrite"], claude["filesystem"]["denyWrite"])
        self.assertEqual(cfg["network"]["deniedDomains"], claude["network"]["deniedDomains"])
        self.assertEqual(cfg["network"]["allowedDomains"], [])
        self.assertEqual(cfg["filesystem"]["allowWrite"], ["."])

    def test_opt_in_gate_files_appear_in_the_srt_config(self):
        self.settings_home.mkdir(parents=True, exist_ok=True)
        (self.settings_home / "guard.local.toml").write_text("[sandbox]\nprotect_gate_files = true\n")
        home = brainrc.tilde(self.settings_home)
        cfg = sandbox.srt_config([Source("core", self.repo)])
        self.assertEqual(cfg["filesystem"]["denyRead"], [f"{home}/gate.key"])
        self.assertIn(f"{home}/guard.local.toml", cfg["filesystem"]["denyWrite"])

    def test_the_cli_prints_the_same_json(self):
        self.pack('[[guard.deny]]\nhost = "acme.example"\nreason = "r"\n')
        code, out, err = run("sandbox")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), sandbox.srt_config())
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
