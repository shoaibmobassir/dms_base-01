# Removed worktrees (28 Oct 2026)

These worktrees were removed to save space (≈1.8 GB) because every commit on them is on GitHub
(`git@github.com:Precentis/precentis_tech.git`, remote `precentis`) and none had uncommitted work or a running process.
What GitHub does not have — local document stores, backups, local `.env` files and git-ignored plan notes — was moved
here first. Recreate any of them with `git worktree add .claude/worktrees/<name> <branch>` and move its folders back.

| Worktree | Branch (also on GitHub) | Commit | Kept here | What it was for |
|---|---|---|---|---|
| auth-orgs | `auth-orgs` (merged into `mvp-v1-impl`, `mvp-v1`) | 243545b | `data/` (object store, backups, test accounts), `var/`, `.env` | Plan 25: firms, RLS, sign-in, SCIM, keys |
| email-phase1 | `email-phase6-advanced` (PRs #8–#12) | d3a0f05 | `data/object_store` (for DB `legal_memory_email`), `.env` | Plan 31 email phases; tenant/Outlook checks still pending |
| email-workflows | `email-workflows` | 44fc61d | `data/object_store` (48 KB), `.env` | Plan 31 phase 1 (superseded by email-phase1) |
| mvp-impl | `mvp-v1-impl` (merged into `mvp-v1`) | d85fed7 | `docs/plan/26_connectors.md` (git-ignored note, never committed), `.env` | Plan 21/23 MVP build |

Also moved for safety from `dummy-firm-dataset`: nothing (that worktree is kept; it has uncommitted changes and the
ignored note `docs/plan/29_aster_rowe.md`).

Kept worktrees and why: `agent-infra` (current, plan 34–35), `mvp-context` (its `var/` holds the object store behind
the `ctx_clean_tpl` test template), `ui-audit` (branch `plan-29-professional` is not on GitHub; servers run from it),
`workbench` (processes running from it), `research-authority-layer` and `dummy-firm-dataset` (uncommitted work).

`.venv` links in `agent-infra` and `mvp-context` were repointed from `mvp-impl/.venv` to the main checkout's `.venv`
(the same environment). `.env` files here contain database URLs; do not share them.
auth-orgs: auth-orgs 243545b
email-phase1: email-phase6-advanced d3a0f05
email-workflows: email-workflows 44fc61d
mvp-impl: mvp-v1-impl d85fed7
