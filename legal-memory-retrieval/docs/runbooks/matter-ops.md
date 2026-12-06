# MatterOps runbook (plan 48)

## Switches and settings

| Env var | Default | What it does |
| --- | --- | --- |
| `FEATURE_MATTER_OPS` | true | `/api/ops`, the Today / Open a matter / Time / Billing screens, the matter Billing tab, the reminders loop |
| `FEATURE_OPS_AI` | true | "Paste the instruction" intake (model extraction; a careful rules parser when no model is configured) |
| `FEATURE_OPS_ASSISTANT` | false | Paid: "Ask about your practice" (tools over the firm's own data, answers as OpenUI cards) |
| `FEATURE_OPS_WHATSAPP` | false | Paid: WhatsApp intake webhook |
| `OPS_INTAKE_SECRET` | empty | Shared secret for `POST /api/ops-hooks/{firm_id}/email` and `/whatsapp` (`X-Intake-Secret`). Empty = webhooks refuse |
| `WHATSAPP_VERIFY_TOKEN` | empty | Meta webhook verification (`GET /api/ops-hooks/{firm_id}/whatsapp`) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | — | Sends an *approved* client reminder. Without them an approved reminder stays "approved" for a person to send |

Firm settings (Admin → Settings): `numbering.matter_code_format` (default `{practice4}/{office}/{n:05}/{year}` = the
codes the product already made), `numbering.firm_code`, `numbering.invoice_format` (`INV/{fy}/{seq:05}`),
`numbering.fy_start_month` (4 = April), `ops.currency`, `ops.tax_bps` (1800 = 18% GST), `ops.payment_terms_days`,
`ops.unbilled_alert_days`, `ops.time_increment_minutes` (6), `ops.kyc_required`, `ops.partner_review`, `ops.finance_review`.

Example code format from the concept note: `{firm}/{client_code}/{practice}/{year}/{firm_seq:04}` → `TRI/ABC/ENE/2026/0145`.

## Roles

New role **Finance** (`billing.manage`, `finance.manage`, `ops.firm_view`). Partners get `time.record`, `billing.manage`;
fee earners and paralegals `time.record`. Anyone on a matter's team records time on it; pending matters need `time.record`.
Firm administrators get the finance permissions too.

## Intake by email

Point an address (e.g. `newmatter@<firm domain>`) at a relay that POSTs JSON to
`https://<host>/api/ops-hooks/<FIRM-ID>/email` with header `X-Intake-Secret: $OPS_INTAKE_SECRET` and body
`{"from": "...", "subject": "...", "text": "..."}` (Cloudflare Email Routing → Worker, or SES → Lambda). The sender must be
an active member (matched on email); they get a notification linking to the draft. Nothing opens until they confirm.

## Intake by WhatsApp (paid)

Meta Cloud API webhook → `https://<host>/api/ops-hooks/<FIRM-ID>/whatsapp`; set `WHATSAPP_VERIFY_TOKEN` for the
subscription check. Members are matched on `members.phone` (last 10 digits). Put the intake secret in the relay header.

## OpenUI

- Library schema: `frontend/src/ops/openui/schema.ts` (single source of truth); renderers in `library.tsx`.
- After changing the schema: `npm run openui:export` (writes `app/ops/openui/library.json`: prompt + argument order).
- Contract check of captured programs: `npm run openui:check -- file1 file2` (SSE captures accepted).
- Telemetry: `@openuidev/lang-core` sends PostHog events from Node (install, prompt generation, sampled parses) unless
  `OPENUI_TELEMETRY_DISABLED=1` or `DO_NOT_TRACK=1`. Our scripts and the Dockerfile set both. Set them in your shell
  before `npm install` / `npm ci` on a developer machine. The browser bundle sends nothing.

## Local test recipe (this worktree)

- Test DB `legal_memory_p48t` (Harbour seed; template `legal_memory_p48t_tpl`): `source var/guardt.sh` then
  `$PY -m pytest tests/test_matter_ops.py`.
- Demo DB `legal_memory_p48` (clone of golden: Aster Rowe + Vinvere): `source var/guard.sh`;
  `$PY scripts/seed_matter_ops_demo.py --firm FIRM-00002 --allow legal_memory_p48`; `var/start_api.sh` (:8078);
  Vite `VITE_PORT=5278 VITE_API_PROXY=http://127.0.0.1:8078 npx vite --port 5278` → http://127.0.0.1:5278/ui/ops
- Both guards refuse any database but their own.

## Demo data and running the checks without hosted CI

**Fill a demo firm** (never the shared database; each script refuses a database name you did not pass in `--allow`):

    python scripts/seed_matter_ops_demo.py       --firm FIRM-00002 --allow <db>   # matters, rates, time, invoices, payments
    python scripts/seed_matter_ops_workflows.py  --firm FIRM-00002 --allow <db>   # deadlines, every invoice stage, intake drafts, expenses
    python scripts/seed_matter_ops_documents.py  --api http://127.0.0.1:8078      # real Word files for the editor and viewer

The second script refuses to run twice on a firm. The cloned demo documents have no stored original file, so the third
script is what makes the Word editor and the Pages view open something.

**Word editor** (`frontend/vendor/genoffice` submodule): run `scripts/setup_editor.sh`. `git submodule update --init` alone can
fail because the pinned commit is on the editor repository's `precentis` branch, which a shallow clone does not fetch.

**CI jobs on this machine** (hosted CI cannot run while billing is blocked): `scripts/ci_local.sh drift api isolation`
creates a throwaway Postgres on :55511, runs the same steps as `.github/workflows/ci.yml`, and removes it. The frontend job is
`cd frontend && npm ci && npm run build`.

**Pages view for Word files** needs a document converter (LibreOffice) on the server; without one the viewer says so and
offers Text, and the Word editor still opens the file.

## Word documents as pages

The page view of a Word file needs a converter and the original file. Run `scripts/demo_files.sh <golden object_store> --allow <db>` once: it starts Gotenberg (`gotenberg-demo`, :3055), copies the Aster Rowe files under `data/object_store` and repoints the cloned documents' `/app/data/...` paths at them. Start the API with `GOTENBERG_URL=http://127.0.0.1:3055`. Without it the viewer shows the text, as designed.

## Full browser run on its own database

The browser suite starts five API servers and needs far more connections than the shared Postgres allows. Use a throwaway container (`pgvector/pgvector:pg17 -c max_connections=500`), restore a dump of the test database, run `migrate.py`, `provision_roles.py --dev`, `seed_ci_minimal.py`, `seed_demo.py`, `seed_acme.py`, `build_matter_profiles.py`, then `CI=true E2E_BROWSER_CHANNEL=chromium E2E_DEV_MEMBER=MEM-00011 npx playwright test`. Do not set `GOTENBERG_URL` for it: one spec expects the no-converter message.
