# Contributing

Thanks for helping. Small, focused PRs are the easiest to review.

## Workflow

- `main` is what's deployed to Render. Never commit to it directly.
- Create a branch from `main`, named by type: `feat/…`, `fix/…`, `docs/…`,
  `chore/…`, `test/…`.
- Open a PR into `main`. CI must pass before merging.
- There's no separate staging environment. Test locally first
  (see [Local setup](README.md#local-setup)).

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/):
`fix: return 502 when a PDF download fails`. Keep each commit to one change.

## Before you push

```bash
npm run lint
npx tsc --noEmit -p tsconfig.app.json
npm run build

cd ai-service
ruff check .
python -m unittest discover tests
```

The backend auth tests need a **disposable local** Postgres database. They
insert and delete rows, and refuse to run against a remote host:

```bash
docker compose up -d postgres
docker compose exec postgres createdb -U postgres chronel_test
TEST_DATABASE_URL=postgresql://postgres:postgrespassword@localhost:5433/chronel_test npm run test:backend
```

## Rules

- **Never commit secrets.** `.env` files are git-ignored. Add new variables
  to the matching `.env.example` with a placeholder value.
- **Every number in the README must come from a script in this repo**, with
  its raw output committed next to it.
- **Never log note contents or user questions.**
- New dependencies need a reason in the PR description.
- Security problems go through [SECURITY.md](SECURITY.md), not public issues.
