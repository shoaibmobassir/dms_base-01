# 28 — Dummy firm dataset (Harbour International Chambers)

Status date: 18 October 2026. Branch `dummy-firm-dataset` (cut from `ui-audit`). Companion to plans 24 / 24a / 26 / 27a.

## 1. What this is

A rebuildable fictional firm for demos and UI tours. Data is created **through the API as the right people**, on a **clone database** (`legal_memory_dummy`) with its own object store. The shared `legal_memory` database and `dummy-firm/data` corpus files are not written.

Public PCIJ / UNSC / Indian regulatory material is **not** presented as Harbour client work. About forty public filings may be quoted in a Knowledge library as public sources; the firm's docket is seventy fictional matters with generated work product.

## 2. Conversion from the shared archive (written reason)

| Before (`legal_memory`) | After (clone) | Why |
|---|---|---|
| 170 corpus matters as if firm mandates | 70 fictional matters | Presenting Belgium / MSEDCL / UNSC years as clients violates "public material only" |
| ~3,081 public PDFs as matter docs | ~1,200 generated work-product files | Screens must show pleadings, SPAs, opinions — not a UN archive |
| 16 corridor lawyers + test leftovers | 24 people + plan-26 test accounts | Every demo role has ≥2 holders; read-only has 3 |
| Real state / utility client names | 30 fictional clients | No real client names |

## 3. How to build

```bash
# From this worktree: legal-memory-retrieval/
createdb -h localhost -p 55432 -U legal legal_memory_dummy   # empty; never TEMPLATE legal_memory
# Point .env DATABASE_URL / APP_DATABASE_URL / AUTH_DATABASE_URL at legal_memory_dummy
# OBJECT_STORE_ROOT=./var/dummy-firm-object-store
# DEFAULT_FIRM_ID=FIRM-00002 (or the harbour firm id after create_firm)

python scripts/migrate.py
python scripts/provision_roles.py --dev
python scripts/create_firm.py --name "Harbour International Chambers" --slug harbour \
  --admin-name "Clara Dufour" --admin-email clara.dufour@harbourchambers.int \
  --domain harbourchambers.int --office "The Hague"

# API on a free port (8070)
AUTH_ENABLED=false FEATURE_PROJECTS=true FEATURE_AI_REVIEW=true FEATURE_ASSISTANT=true \
  FEATURE_KNOWLEDGE=true WORKBENCH_ENABLED=true \
  .venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8070

python scripts/seed_dummy_firm.py --base http://127.0.0.1:8070
python scripts/dummy_firm_check.py --base http://127.0.0.1:8070
```

Idempotent: safe to run the seed twice (keyed by email / client name / matter title / document title).

## 4. How to reset

```bash
python scripts/reset_dummy_firm.py --yes --migrate
# then create_firm + seed again
```

Refuses any database name other than `legal_memory_dummy`. Deletes only `var/dummy-firm-object-store`.

## 5. Counts (targets)

| Entity | Target | Notes |
|---|---|---|
| People | 24 | + plan-26 Test Manager / Employee / Read-only |
| Clients | 30 | 1 declined (no row), 1 inactive, 1 unmerged duplicate pair |
| Matters | 70 | 8 Pending, 40 Open, 8 On hold, 10 Closed, 4 Archived |
| Documents | ~1,200 | Matter work product; libraries/templates extra |
| Emails | 150 | On 25 open matters |
| Deadlines | 120 | + 40 meetings |
| Projects | 14 | Libraries for 12 people; 30 firm templates |
| Arguments | 200 | Tied to matters |
| Gold questions | 25 + 5 abstain | `evals/dummy_firm_gold.jsonl` |

Stable ids after a run: `var/dummy-firm-ids.json`. Credentials: `var/dummy-firm-accounts.txt` and `var/test-accounts.txt` (gitignored). Dev password: `harbour-ledger-brief-4821`.

## 6. Demo flow ids (plan 24a)

| Role | Person | Notes |
|---|---|---|
| Partner | Helena Voss | Leads Acme Series B |
| Associate (walled) | Arjun Nair | Leads Northbridge; **404** on Acme |
| Risk / admin | Clara Dufour / Sofia Alvarez | Walls, records, intake |
| Flagship matter | Acme Technologies — Series B Financing | SPA, disclosure, email, share, checkout |
| Wall | Acme / Northbridge — Series B | Opposing-team wall |
| Pending | Acme Technologies — ESOP pool expansion | Intake demo |
| Duplicate merge | Meridian Grid Holdings Pte. Ltd. / Pte Ltd | Live merge in demo |

Exact `matter_id` / `client_id` values are in `var/dummy-firm-ids.json` after seeding.

 

- Full UNSC / PCIJ archive as matter documents (stays on disk under `dummy-firm/files`)
- Outlook / Office add-ins and co-authoring
- True past `created_at` timestamps (API has no backdate; business dates are spread)
- Checkout overdue at create time (API only accepts `days` 1–90 from now — `app/api/routers/editor.py` checkout)
- Truly expired share links (created short-lived instead)
- Embedding of every chunk on first seed if MiniLM is slow (keyword search still works; `embed.py` can backfill)

## 8. Product bugs found while seeding

| Issue | Evidence |
|---|---|
| Firm-scoped templates use ids like `TPL-LITIGATION-00002`; bare `TPL-LITIGATION` 404s on a second firm | `POST /api/matters` → "No such template" |
| `docs_chunks` / `docs_files` absent on empty DB; firms migrations failed until skip-missing | `20261016b_firms.sql` / `c` / `d` (patched in this branch) |
| Checkout cannot set a past due date | `app/api/routers/editor.py` checkout (`days` only) |
| People directory listed service accounts and `test.*` tour accounts | `app/api/routers/people.py` now excludes `is_service` and `test.%` emails |
| Webhook URLs must be `https://` even for local receivers | `POST /api/integrations/webhooks` 422 |
| Calendar GET requires `from`/`to`; no GET `/deadlines` | `firm.py` calendar_router |
| Client contacts/notes have POST but no dedicated GET list | `firm.py` clients_router |
| People list omits email (idempotent seed uses DB for email lookup) | `GET /api/people` |

## 9. Verify (ran 18 Oct 2026)

1. **Pytest on clone** (before and after seed): **12 failed, 849 passed, 715 skipped**. Failures differ from the shared-DB set named in the brief (`test_api_services` people/home/document, `test_chat_workspace`, `test_firm_tools`, `test_full_e2e` word add-in, `test_ingest_jobs_api`, `test_integrated_mike_features` auth handoff, `test_search_api` ranking, `test_security` production guard). Log: `var/pytest-after.txt`.
2. **`dummy_firm_check.py`**: green (counts, leftover-name scan, Arjun Acme 404, Helena Acme 200, restricted matter hidden).
3. **UI tour** on `AUTH_ENABLED=true` API `:8071`, built UI, `ensure_signin.py FIRM-00002`. Screens under `var/ui-tour/dummy-firm/` (43 PNGs: manager/employee/readonly × desk/phone + guest share). Notes from reading them:
   - Home / Matters / Acme documents / email / document / calendar / admin walls & governance / share page are populated; no empty flagship screens for manager after ACL fix.
   - Plan-26 titles still contain `(test)` by design (`Managing partner (test)`, `Associate (test)`).
   - Document titles are repetitive (`Agreement — Series B Financing (40).docx`) because packs are generated per matter; fine for volume demos.
   - `created_at` clusters on seed day (18 Oct 2026); business dates on deadlines span months.
   - Guest share (`/s/…`) shows Helena → Agreement, download disabled.
   - **Bug found:** `create_test_accounts.py` staffed Test Manager on the first two Open matters (Acme + Northbridge), which opposing-wall screens locked them out of both. Fixed to skip a second matter on the opposite client of a live opposing wall. Re-seed picks Acme + Helios. One-off SQL cleared the dual-side screens on this clone for the tour.
4. **24a on clone (API walk):** Helena opens Acme + documents; Arjun Acme **404**, Northbridge **200**; Sofia/Clara list walls; Pending `MTR-2026-10071` ESOP intake present; public share 200. Presenter still uses Helena / Arjun / Clara (not the plan-26 three) for the spoken demo.

## 10. Log

| Date | What |
|---|---|
| 2026-10-18 | Branch from ui-audit; clone DB; migrations patched for missing optional tables; seed / check / reset scripts. |
| 2026-10-18 | Seed complete on `legal_memory_dummy`: 27 members (24 roster + 3 plan-26), 29 clients, 76 matters (70 + intake Pendings), 1,829 documents, 150 emails, 144 deadlines, opposing wall 404 for Arjun. Check script green. Shared `legal_memory` untouched (52 members). |
| 2026-10-18 | Demo Pending title: `Acme Technologies — ESOP pool expansion (intake)` (`MTR-2026-10071`). SPA checkout by Priya; share links and short-lived link seeded. |
| 2026-10-18 | UI tour + 24a API walk on `:8071`; pytest 12f/849p on clone; `create_test_accounts` wall-aware matter pick. |
| 2026-10-19 | Polish pass: human deadline/meeting/library titles; no `Restricted:` prefixes; SPA OOXML tracked changes + Comments; Elena read grant on Acme; doc dates spread ~18 months; idempotent calendar/notes; test/svc off practice teams and out of People (`is_service` / `test.%` filter). |
| 2026-10-19 | Second polish: rename leftover `Meeting N:` and `Working notes — local.part`; test accounts use grants only (removed from `matter_members`). |
| 2026-10-19 | Third polish: deadline titles are the legal event (not the matter name); each library note has its own topic; facts, holds, outcomes and the conflict note no longer say "dummy firm" or "debug". |
| 2026-10-23 | Data-room CSVs (cap table, chronology, filing index, checklist). No .txt documents in the dummy set. `.txt` upload stays allowed. |
