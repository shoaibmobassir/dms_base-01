# 27d — Round 4 (re-score on the polished dummy firm) and its fixes

Date: 19 October 2026. Three review agents re-scored the three areas after the round-3 fixes and the plan-28 data
polish (merged from `dummy-firm-dataset` f7b1d2b). Findings: `var/ui-tour/r4-1|2|3/findings.md`.

| Area | R3 | R4 | P1 | Notes |
|---|---|---|---|---|
| 1 Getting around (Home, bell, Updates, search, ⌘K, Ask, sign-in) | 27 | **30** | 2 | counts always agree; nina signs in |
| 2 Matters and documents | 24 | **27** | 1 | |
| 3 Workspaces, governance, settings | 25 | **28** | 0 | |

## Fixed after round 4

- P1s: withheld Ask answers are never saved or replayed (server + test); missed dates say what is due ("Filing: …");
  More hides trash and declare-record while someone else holds the check-out.
- One "can act" flag decides what waits on whom (bell, Updates, Home); Home no longer lists missed dates a reader
  cannot clear.
- Add documents files into the open folder from the header or the list; the list's Upload shows on matters.
- One not-found design for addresses, documents and records; breadcrumb says "Not found".
- Bell loads its list before it opens (keyboard focus lands on the first item); repeated news grouped ("· 4 times").
- ⌘K ranks open matters first and shows a non-open status.
- Ask evidence panel: no similarity scores, codes or capitals, dates formatted; nothing "cited" when the answer is withheld.
- Access tab: names not ids, actions in words, normal dates; a request for access already held offers "Close the request".
- Class "Uploaded" reads "Not classified yet"; honest empty Documents scopes; Related teaches linking; missed said once;
  "Share outside"; reader does not see editor check-out instructions.
- Phone: document actions wrap (nothing off the edge); calendar icons, missed note and controls fit; Risk marker on the
  name in Documents. Opaque sticky matter tabs.
- Admin: refused section is explained; walls headers spaced; Organization labels wrap, plain wording, formatted dates;
  "1 matter"; program roles (directory, integration) left out of people role tables, invites and team grants; wider
  permission column.
- Workspaces: share refreshes the owner's row; readers of a shared file get no copy/place/tag; Risk cannot star, follow
  or open More on an oversight read; folder create/delete toasts; merge has Cancel on its first step; legal-hold form
  labelled; workbench copy for readers; calendar "Not yet confirmed".
- CSP allows `data:` fonts (PDF pages embed them).

## Still open (next round)

- Three matter identifiers remain in places (search/Ask use the external reference code; email rows and Updates use
  the firm number; breadcrumbs fall back to ids). Needs one decision: show the firm number everywhere, the reference only on the matter page.
- Audit list words for every action code (generic "Area: action" today); privileged read + view = two audit rows.
- Empty ⌘K has no recent or pinned items; Search result counts ("All 60" vs 50+); tooltips on cut search titles.
- Phone matter header still about 430 px before documents; long-title matter header ⋯ wraps on desk.
- Calendar view not in the URL; "Mine" label; Week/Month on phone; time inputs follow the browser's locale.
- Folder list arrow keys; tag filter offers tags with no matches; Settings index lacks mailboxes; sign-in sessions list.
- Data (plan 28): deadline titles are the matter name; 24 identical "Working notes"; "Firm template NN"; "dummy firm"
  strings in facts and holds; "debug" conflict reason; example.invalid contacts; test people granted on matters.

Backend suite on a quiet database after these fixes: the 7 known failures + 3 webhook errors only (1,545 passed).
