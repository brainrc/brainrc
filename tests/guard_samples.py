"""Samples for every built-in guard rule (#425): commands the rule must catch, and near misses it
must leave alone. tests/test_guard_samples.py checks the table covers each rule in
overrides/claude/hooks/guard_outward.py, and SharedGuardRuleCases runs every sample through each
harness's guard, so no harness can drift from the others; MCP and SECRETS do the same for the MCP
decisions and guard_secrets' Bash checks. A risky sample asks in every guard mode
(a hard stop or a tier 2 step); a near miss gets no objection."""

# rule id -> (risky samples, near misses)
BUILTIN: dict[str, tuple[list[str], list[str]]] = {
    "git-push": (["git push origin main", "git push --force origin feat"], ["git pull origin main"]),
    "git-reset-hard": (["git reset --hard origin/main"], ["git reset --soft HEAD~1"]),
    "git-clean": (["git clean -fdx"], ["git clean -n"]),
    "git-branch-delete": (["git branch -D old"], ["git branch -d old"]),
    "gh-pr": (["gh pr merge 1", "gh pr -R acme/app close 2"], ["gh pr view 1"]),
    "gh-issue": (["gh issue comment 1 --body x"], ["gh issue view 1"]),
    "gh-release": (["gh release create v1"], ["gh release view v1"]),
    "gh-repo": (["gh repo delete acme/app"], ["gh repo view acme/app"]),
    "gh-secret": (["gh secret set X"], ["gh secret list"]),
    "gh-workflow": (["gh workflow run ci.yml"], ["gh workflow list"]),
    "publish": (["npm publish", "docker push acme/app"], ["npm pack"]),
    "terraform-apply": (["terraform apply", "tofu destroy"], ["terraform plan"]),
    "terraform-state": (["terraform state rm aws_instance.x"], ["terraform state list"]),
    "terraform-workspace": (["terraform workspace delete old"], ["terraform workspace list"]),
    "argocd-app": (["argocd app sync web"], ["argocd app get web"]),
    "argocd-config": (["argocd cluster add prod"], ["argocd cluster list"]),
    "flux": (["flux reconcile kustomization web"], ["flux get kustomizations"]),
    "aws-secret-read": (["aws secretsmanager get-secret-value --secret-id x"],
                        ["aws secretsmanager list-secrets"]),
    "gate-approve": (["brainrc gate approve 1", "echo 'brainrc gate approve 1' | sh"],
                     ["brainrc gate status", "git commit -m 'docs: brainrc gate approve'"]),
    "guard-mode": (["brainrc guard mode trusted", "python3 -m brainrc.__main__ guard mode trusted"],
                   ["brainrc guard stats", "grep -rn 'brainrc guard mode trusted' docs"]),
    "host-power": (["reboot", "sudo shutdown -h now"], ["echo reboot"]),
    "rm-rf": (["rm -rf build"], ["rm -r build"]),
    "gh-api-write": (["gh api -X DELETE repos/acme/app"], ["gh api repos/acme/app"]),
    "kubectl-write": (["kubectl apply -f deploy.yaml"], ["kubectl get pods"]),
    "helm-write": (["helm upgrade web chart"], ["helm template web chart"]),
    "aws-write": (["aws ec2 terminate-instances --instance-ids i-1"], ["aws ec2 describe-instances"]),
    "db-migration": (["migrate up"], ["migrate -database sqlite://x.db up"]),
    "sql-write": (["psql -h db.acme.example -c 'DROP TABLE users'"],
                  ["psql -h localhost -c 'DROP TABLE users'"]),
}

# The MCP decisions (#465): check -> (risky calls, near misses), each (tool name, input, the tool's
# pinned annotations or None). A check is the rule id, or for mcp-hard the reason it names. Servers
# are one word, so every harness spells the tool the same way. Risky calls ask; near misses pass.
MCP: dict[str, tuple[list[tuple[str, dict, dict | None]], list[tuple[str, dict, dict | None]]]] = {
    "mcp-write": ([("mcp__github__create_issue", {"title": "x"}, None)],
                  [("mcp__github__get_issue", {"number": 1}, None)]),
    "mcp-destructive": ([("mcp__notes__update_note", {"id": 1}, {"readOnlyHint": False})],
                        [("mcp__notes__update_note", {"id": 1}, {"destructiveHint": False, "openWorldHint": False})]),
    "mcp-open-world": ([("mcp__notes__add_tag", {"id": 1}, {"destructiveHint": False})],
                       [("mcp__notes__add_tag", {"id": 1}, {"destructiveHint": False, "openWorldHint": False})]),
    "mcp-hard:word": ([("mcp__github__merge_pull_request", {"pullNumber": 1}, None)],
                      [("mcp__github__list_merged_pull_requests", {}, None)]),
    "mcp-hard:people": ([("mcp__calendar__create_event", {"attendees": ["a@acme.example"]}, None)],
                        [("mcp__calendar__get_event", {"attendees": ["a@acme.example"]}, None)]),
    "mcp-hard:sql": ([("mcp__postgres__query", {"sql": "DELETE FROM users"}, None)],
                     [("mcp__postgres__query", {"sql": "SELECT 1"}, None)]),
}

# guard_secrets' Bash checks (#465): rule id -> (decision, risky commands, near misses), run in a
# repository other than brainrc's; {home} is the settings home ($BRAINRC_HOME).
SECRETS: dict[str, tuple[str, list[str], list[str]]] = {
    "gate-file": ("deny", ["cat {home}/gate.key", "rg approve {home}"], ["cat {home}/notes.md", "cat keys/gate.txt"]),
    "guard-config": ("deny", ["echo x > {home}/guard-rules.json", "rm {home}/guard.local.toml"],
                     ["cat {home}/guard-rules.json"]),
    "git-runs-write": ("ask", ["git config core.hooksPath githooks", "echo x > .git/hooks/pre-commit"],
                       ["git config --get core.hooksPath", "cat .git/hooks/pre-commit"]),
    "gate-file-unsure": ("ask", ['cd "$(x)"; grep -r x .'], ['cd "$(x)"; ls']),
    "secret-file-bash": ("ask", ["cat .env", "cat ~/.aws/credentials"], ["cat .env.example", "cat README.md"]),
}
