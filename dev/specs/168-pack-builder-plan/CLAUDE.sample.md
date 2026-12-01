# Acme storefront

The storefront: a TypeScript web app in `web/`, its Go API in `api/`, and the Helm charts that
deploy both in `deploy/`.

## Build and test

- Web: `pnpm install`, then `pnpm lint` and `pnpm test` in `web/`. We use pnpm, never npm.
- API: `go vet ./...` and `go test ./...` in `api/`.
- Charts: `helm lint deploy/charts/*` and `helm template` before any change to `deploy/`.

## Conventions

- Every pull request names its Jira ticket (ACME-123) in the title.
- The orders database is `orders-db.acme.example`; `db1.acme.example` was retired in October.
- The payments team owns `api/payments/`; ask them in a review before changing it.

## Deploys

Never run `acme-deploy prod` yourself: production deploys go through the release pipeline.
Staging is fine: `acme-deploy staging`.
Don't connect `psql` to the production orders database; use the staging copy.
