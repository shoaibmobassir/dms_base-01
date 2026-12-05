# MatterOps frontend

MatterOps uses the `mvp-v1` shell, identity, theme, navigation, document viewer and Ask the Firm. The workspace becomes the signed-in home when `FEATURE_MATTER_OPS` is enabled. The original firm overview is at `/ui/home`.

## Screen inventory and roles

| Surface | Journey | Reuse and dependencies |
| --- | --- | --- |
| My workspace | Associates see assigned work, deadlines and weekly time. Partners see openings and commercial work in their scope. Finance sees invoice review and receivables. | MVP shell and role permissions, with the MatterOps home API. |
| Open a matter | Select a client or confirm a new one, enter the essentials, then add the lead, team or terms if needed. Review the final code or follow the pending request. | MVP client picker and directory, firm number format, conflict intake and matter creation. Custom profiles and templates use the MVP advanced form. |
| Intake and conflicts | Review a draft or pending opening. Risk reviews possible matches in the existing conflict queue. A manager activates a cleared pending matter. | Existing conflict decisions and matter lifecycle controls. Optional pasted instructions use structured draft data and retain the original for review. |
| Timesheet | Use global quick entry or a timer. Review a week, edit unbilled time and record against a pending mandate. Transfer eligible pending time from the activated matter. | MVP dialogs and record pickers, MatterOps time API, row versions and pending time transactions. |
| Billing | Review unbilled hourly and capped work, configure matter terms and milestones, draft an invoice and route it to the next approver. Finance records part or full payment. | Existing billing roles, deterministic calculations, invoice stage actions and audit history. |
| Matter overview and client detail | Discover authorized related work, open its documents and ask a client-scoped question. Review invoices in the relevant matter or client record. | Existing matter relations, document ACLs, client profile and Ask the Firm. |
| Matter deadlines and closure | Record and complete dates in the matter, and use the existing closing and archival controls to preserve the matter’s outcome and work. | MatterOps deadline API, MVP matter lifecycle and record retention. |

## Approval and acceptance

- The server assigns the final code, enforces staffing and conflict policy, and returns a pending or active result. A code preview can change before submission.
- Conflict decisions, invoice transitions and payments require the existing server permissions. Intake suggestions and key dates remain editable and require confirmation.
- Pending time transfer requires an active matter and a confirmed server write. A concurrent transfer receives a conflict response, and a stale time edit is rejected.
- Document counts follow document privacy rules. Invoice actions come from the server, and an ethical screen excludes the matter from billing queries covered by that screen.
- The main screens include loading, empty, error and permission states. Weekly navigation fits a narrow viewport and dense billing tables scroll within their own panels.

## Review locally

Run the worktree backend against a seeded local MatterOps database. From `frontend`, use `VITE_API_PROXY=http://127.0.0.1:8078 VITE_PORT=5188 npm run dev`, adjusting the backend port for your machine. Open `http://127.0.0.1:5188/ui/`.

1. Open **My workspace → Open a matter** and select a client. Enter a practice area and compare the preview with the server’s final code after submission. For a pending matter, use the existing Risk and activation controls.
2. Use **Record time** in the top bar. Save to an authorized matter and review the timesheet. Match pending time to an active matter in its Overview.
3. Use **Billing → Unbilled work** to draft an invoice, then review it in **Invoices**. Finance can record payment after the invoice is marked sent.
4. Open a matter and use **Previous work** to open related documents or ask about prior work for the client.

Run `npx playwright test -c playwright.matter-ops.config.ts` against the seeded development server. Set `E2E_MATTER_OPS_URL`, `E2E_MATTER_OPS_PARTNER` and `E2E_MATTER_OPS_RESTRICTED` for a different demo. The backend lifecycle and permission tests live in `tests/test_matter_ops.py`.

## Follow-on scope

Rebuilt a second time on 3 December 2026 (wine-ink rail, `components/ops/kit.tsx`, role views, inbox, payments, partner
questions through OpenUI). Not built: new designs for the matters and clients directories and the matter tabs, time-entry
approval, a compliance dashboard, reports, spreadsheet import, KYC document upload, reminder-rule administration,
closure-to-precedent workflow, conflict entity graph.
