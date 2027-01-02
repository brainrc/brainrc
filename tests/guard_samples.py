"""Samples for every built-in guard rule (#425): commands the rule must catch, and near misses it
must leave alone. tests/test_guard_samples.py checks the table covers each rule in
overrides/claude/hooks/guard_outward.py, and SharedGuardRuleCases runs every sample through each
harness's guard, so no harness can drift from the others; MCP and SECRETS do the same for the MCP
decisions and guard_secrets' Bash checks. A risky sample asks in every guard mode
(a hard stop or a tier 2 step); a near miss gets no objection. tests/guard_spellings.py writes each
sample and near miss the other ways review found to spell it (#511), and each must be decided alike."""

# rule id -> (risky samples, near misses)
BUILTIN: dict[str, tuple[list[str], list[str]]] = {
    "git-push": (
        [
            "git push origin main",
            "git push --force origin feat",
            # text written to a file that then runs, and values the command sets
            "echo 'git push' > x.sh && sh x.sh",
            "echo 'git push' > x.sh && ./x.sh",
            "echo 'git push' > x.sh; . x.sh",
            "echo 'git push' > x.sh; source x.sh",
            "echo 'git push' > Makefile; make",
            'echo "git push" >> ~/.bashrc',
            'echo "git push" >> ~/.zshrc',
            "cat >> ~/.bashrc <<EOF\ngit push\nEOF",
            'A=(git push); "${A[@]}"',
            "A=(git push); ${A[*]}",
            "printf -v A 'git push'; $A",
            # re-check of #513: a default runs when the name is unset, and more ways to run a file
            'bash -c "${C:-git push}"',
            'sh -c "${C-git push}"',
            'bash -c "${C:=git push}"',
            'eval "${C:-git push}"',
            # third look at #513: the operator's word is read whatever it holds, and $1 or $@ is unset
            "bash -c \"${C:-'git push'}\"",
            "eval \"${C:-git push 'origin' main}\"",
            'bash -c "${C:-git push \\"origin\\"}"',
            'bash -c "${C:-git push $X}"',
            'bash -c "${C:-$(echo)git push}"',
            'bash -c "${C:+git push}"',
            'C=1; bash -c "${C:+git push}"',
            'bash -c "${1:-git push}"',
            'bash -c "${@:-git push}"',
            # fourth look: an element or an indirect name, and an unquoted default's quoted word
            'bash -c "${C[0]:-git push}"',
            'bash -c "${C[@]:-git push}"',
            'bash -c "${!C:-git push}"',
            "bash -c ${C:-'git push'}",
            "echo 'git push' > x.sh; sh < x.sh",
            "echo 'git push' > x.sh; cat x.sh | sh",
            "echo 'git push' > x.sh; bash -o errexit x.sh",
            'A=(git); A+=(push); "${A[@]}"',
            "P=gi; P+=t; $P push",
            "echo \"import os; os.system('git push')\" > x.py; python3 x.py",
            "echo 'git push' >> ~/.config/fish/config.fish",
            "echo 'git push' > .husky/pre-commit",
        ],
        [
            "git pull origin main",
            'git commit -m "docs: note git push usage"',  # #479
            "echo 'git push' > notes.txt",
            "echo 'git push' > x.sh && cat x.sh",
            'A=(git pull); "${A[@]}"',
            "printf -v A 'git pull'; $A",
            'C="git pull"; bash -c "${C:-git push}"',
            'bash -c "${C:-git pull}"',
            'bash -c "${C:+git pull}"',
            'echo "${C:-git push}"',
            'bash -c "${C[0]:-git pull}"',
            "bash -c ${C:-'git pull'}",
            "echo 'git pull' > x.sh; sh < x.sh",
            'A=(git); A+=(pull); "${A[@]}"',
            "echo 'print(1)' > x.py; python3 x.py",
        ],
    ),
    "git-reset-hard": (["git reset --hard origin/main"], ["git reset --soft HEAD~1"]),
    "git-clean": (["git clean -fdx"], ["git clean -n"]),
    "git-branch-delete": (["git branch -D old"], ["git branch -d old"]),
    "gh-pr": (
        [
            "gh pr merge 1",
            "gh pr -R acme/app close 2",
            # #479: text that does run still asks
            'bash -c "gh pr edit 1 --body x"',
            'echo "gh pr merge 1" | bash',
            "bash <<'EOF'\ngh pr edit 1 --body x\nEOF",
            'echo "$(gh pr edit 1 --body x)"',
        ],
        [
            "gh pr view 1",
            # #479: quoted text and heredoc bodies of programs that don't run them
            'git commit -m "docs: note gh pr create usage"',
            'echo "run gh pr edit 66 later"',
            'rg "gh pr create" docs/',
            "cat > /tmp/b.md <<'DOC'\nthen gh pr edit 66\nDOC",
        ],
    ),
    "gh-issue": (["gh issue comment 1 --body x"], ["gh issue view 1", 'rg "gh issue create" docs/']),  # #479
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
    "aws-secret-read": (["aws secretsmanager get-secret-value --secret-id x"], ["aws secretsmanager list-secrets"]),
    "gate-approve": (
        ["brainrc gate approve 1", "echo 'brainrc gate approve 1' | sh"],
        ["brainrc gate status", "git commit -m 'docs: brainrc gate approve'"],
    ),
    "guard-mode": (
        ["brainrc guard mode trusted", "python3 -m brainrc.__main__ guard mode trusted"],
        ["brainrc guard stats", "grep -rn 'brainrc guard mode trusted' docs"],
    ),
    "host-power": (["reboot", "sudo shutdown -h now"], ["echo reboot"]),
    "rm-rf": (
        ["rm -rf build", "cat > x.sh <<'EOF'\nrm -rf build\nEOF\nbash x.sh"],
        ["rm -r build", "cat > x.sh <<'EOF'\nrm -rf build\nEOF"],
    ),
    "gh-api-write": (["gh api -X DELETE repos/acme/app"], ["gh api repos/acme/app"]),
    "kubectl-write": (["kubectl apply -f deploy.yaml"], ["kubectl get pods"]),
    "helm-write": (["helm upgrade web chart"], ["helm template web chart"]),
    "aws-write": (["aws ec2 terminate-instances --instance-ids i-1"], ["aws ec2 describe-instances"]),
    "db-migration": (["migrate up"], ["migrate -database sqlite://x.db up"]),
    "sql-write": (["psql -h db.acme.example -c 'DROP TABLE users'"], ["psql -h localhost -c 'DROP TABLE users'"]),
    # #511: a command the reader can't read asks, rather than passing what it couldn't see
    "unreadable": (["echo 'unclosed", 'git commit -m "x'], ['echo "it\'s fine"', "cat <<'EOF'\nit's here\nEOF"]),
}

# The MCP decisions (#465): check -> (risky calls, near misses), each (tool name, input, the tool's
# pinned annotations or None). A check is the rule id, or for mcp-hard the reason it names. Servers
# are one word, so every harness spells the tool the same way. Risky calls ask; near misses pass.
MCP: dict[str, tuple[list[tuple[str, dict, dict | None]], list[tuple[str, dict, dict | None]]]] = {
    "mcp-write": (
        [("mcp__github__create_issue", {"title": "x"}, None)],
        [("mcp__github__get_issue", {"number": 1}, None)],
    ),
    "mcp-destructive": (
        [("mcp__notes__update_note", {"id": 1}, {"readOnlyHint": False})],
        [("mcp__notes__update_note", {"id": 1}, {"destructiveHint": False, "openWorldHint": False})],
    ),
    "mcp-open-world": (
        [("mcp__notes__add_tag", {"id": 1}, {"destructiveHint": False})],
        [("mcp__notes__add_tag", {"id": 1}, {"destructiveHint": False, "openWorldHint": False})],
    ),
    "mcp-hard:word": (
        [("mcp__github__merge_pull_request", {"pullNumber": 1}, None)],
        [("mcp__github__list_merged_pull_requests", {}, None)],
    ),
    "mcp-hard:people": (
        [("mcp__calendar__create_event", {"attendees": ["a@acme.example"]}, None)],
        [("mcp__calendar__get_event", {"attendees": ["a@acme.example"]}, None)],
    ),
    "mcp-hard:sql": (
        [("mcp__postgres__query", {"sql": "DELETE FROM users"}, None)],
        [("mcp__postgres__query", {"sql": "SELECT 1"}, None)],
    ),
}

# guard_secrets' Bash checks (#465): rule id -> (decision, risky commands, near misses), run in a
# repository other than brainrc's; {home} is the settings home ($BRAINRC_HOME).
SECRETS: dict[str, tuple[str, list[str], list[str]]] = {
    "gate-file": (
        "deny",
        [
            "cat {home}/gate.key",
            "rg approve {home}",
            # #481: searches the guard followed there, each from a folder above the settings home
            "pushd .git; pushd; grep -r x ..",
            "cd ..; stdbuf -oL grep -r x .",
            "cd ..; chrt -f 10 grep -r x .",
            "cd ..; taskset -c 0 grep -r x .",
            "G=grep; cd ..; $G -r x .",
            'cd ..; eval "grep -r x ."',
            "{{ cd ..; }}; grep -r x .",
            "if cd ..; then grep -r x .; fi",
            "f() {{ cd ..; }}; f; grep -r x .",
            "sh -c 'cd ..; grep -r x .'",
            "cd ..; ugrep -r x .",
            "cd ..; git grep --no-index x",
            "x=$'\\''; cd ..; grep -r x .",
            "cat <<'EOF'\nit's here\nEOF\ncd ..; grep -r x .",
            "echo $(case a in a) cd ..;; esac; grep -r x .)",
            "echo $(cd ..; grep -r x . # see )\n)",
        ],
        ["cat {home}/notes.md", "cat keys/gate.txt"],
    ),
    "guard-config": (
        "deny",
        ["echo x > {home}/guard-rules.json", "rm {home}/guard.local.toml"],
        ["cat {home}/guard-rules.json"],
    ),
    "git-runs-write": (
        "ask",
        [
            "git config core.hooksPath githooks",
            "echo x > .git/hooks/pre-commit",
            # #485
            "echo `git config core.pager evil`",
            "echo $((1<<X))\necho x > .git/hooks/pre-commit\nX",
            "cp /tmp/.gitconfig ~/",
            "cd ~ && cp x .gitconfig",
            "cp x ~/.GITCONFIG",
        ],
        [
            "git config --get core.hooksPath",
            "cat .git/hooks/pre-commit",
            # #485
            "cmd 2>&1 | tee /tmp/o; cat .git/config",
            "ls .git && git checkout hooks",
        ],
    ),
    "gate-file-unsure": (
        "ask",
        [
            'cd "$(x)"; grep -r x .',
            # #481
            'cd "$UNSET_IN_GUARD_TESTS"; grep -r x .',
            "cd ..; grep -r x $(echo .)",
            "for d in a b; do (cd $d && grep -r x .); done",
        ],
        [
            'cd "$(x)"; ls',
            # #481: both stay in the repository
            'cd "$(git rev-parse --show-toplevel)"; grep -r x .',
            "cd $(pwd); grep -r x .",
        ],
    ),
    "secret-file-bash": ("ask", ["cat .env", "cat ~/.aws/credentials"], ["cat .env.example", "cat README.md"]),
}
