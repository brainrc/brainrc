"""Samples for every built-in guard rule (#425): commands the rule must catch, and near misses it
must leave alone. tests/test_guard_samples.py checks the table covers each rule in
overrides/claude/hooks/guard_outward.py, and SharedGuardRuleCases runs every sample through each
harness's guard, so no harness can drift from the others. A risky sample asks in every guard mode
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
