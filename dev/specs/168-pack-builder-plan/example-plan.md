# Pack plan: acme-web
Status: proposed, not approved

## Identity
- Name: acme-web · Prefix: acme- · ID: acme/acme-web · Folder: acme-web
- Description: The Acme storefront team pack: chart checks, dated facts and deploy guard rules
- Audience and visibility: team, private
- Edited with: claude
- Naming check: `brainrc new pack 'acme-web' --to 'acme-web' --id 'acme/acme-web' --prefix 'acme-' --description 'The Acme storefront team pack: chart checks, dated facts and deploy guard rules' --harness 'claude' --ticket 'jira' --refs 'ACME-*' --host 'acme.atlassian.net' --yes --dry-run` → no errors

## Sources
| File | Becomes | Stays where it is |
|---|---|---|
| `CLAUDE.md` § Acme storefront | rule `acme-web` (what the repository holds) | no |
| `CLAUDE.md` § Build and test | used for the charts skill's Validate section only | yes: build commands stay in the repository |
| `CLAUDE.md` § Conventions | rule `conventions`; the database host goes to facts | no |
| `CLAUDE.md` § Deploys | guard rules; the staging command goes in the charts skill | no |

## Rules (every session)
| Rule | Why it applies wherever the pack does |
|---|---|
| `acme-web`: load `acme-facts` before naming a repository, host or team | facts beat memory in every Acme repository |
| `conventions`: name the Jira ticket in every PR title; payments team reviews `api/payments/` | applies to every Acme change |

## Domain rows
| Files | Skill | Offline checks | From |
|---|---|---|---|
| `` `deploy/**/*.yaml` ``, `` `deploy/charts/*` `` | `acme-charts` | `helm lint deploy/charts/*`, `helm template` | CLAUDE.md § Build and test |
| `` `web/**/*.ts` `` | enable `brainrc/node-ts` | its own | answer 3 |
| `` `api/**/*.go` `` | enable `brainrc/go` | its own | answer 3 |

## Facts topics
| Topic | Reference | Owner | Checked against | Audit claim |
|---|---|---|---|---|
| Repositories | `repositories.md`: acme/storefront, acme/storefront-charts | acme-storefront-team | GitHub | `gh api repos/{claim} --silent` |
| Hosts | `hosts.md`: orders-db.acme.example (orders database) | acme-platform-team | DNS | `host {claim}` |
| Teams | `teams.md`: payments team owns `api/payments/` | acme-storefront-team | CODEOWNERS | none: no lookup confirms it |

## Tripwires
| ID | Pattern | Message | Old value it stops |
|---|---|---|---|
| `home-folder-path` | `(?:/Users\|/home)/[A-Za-z][\w.-]*/` | write ~ instead | (written by `brainrc new pack`) |
| `retired-db1` | `\bdb1\.acme\.example\b` | db1 was retired in October; the orders database is orders-db.acme.example | `db1.acme.example` |

## Guard rules
| Deny or ask | Match, tool, path or host | Reason | Scope |
|---|---|---|---|
| deny | `acme-deploy prod` | production deploys go through the release pipeline | the pack's scope; near miss `acme-deploy staging` passes |
| ask | `psql *prod*` | connects to a production database | the pack's scope; near miss `psql -h orders-db.staging.acme.example` passes |

## Connector
Jira: connector `brainrc-ticket-jira`, refs `ACME-*`, host `acme.atlassian.net`.

## Scope
remotes `github.com/acme/*`, tickets `ACME-*`.

## Gates
- A change under `api/payments/` has a review from the payments team.

## Context cost
About 150 tokens (two short rules, two skill descriptions) against `max_always_tokens` 800.

## Open questions
None.
