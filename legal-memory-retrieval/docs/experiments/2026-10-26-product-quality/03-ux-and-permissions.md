# Proposed workflows and permission contract

**Design proposals, not implemented or user-tested redesigns.** Keep working screens, identity, numbering and access abstractions. The findings support targeted repairs rather than replacing the application shell.

## Matter creation

Recommend a short progressive form before committing to a four-step wizard. The current required title/client/practice fields are manageable; the main problems are authority, taxonomy, responsibility and truthful feedback.

1. Choose an existing permitted active client, title, canonical practice and matter type. Provide a concise description and the firm's confidentiality default. A client needing intake goes through the existing conflict process.
2. Show **Lead: you**. An authorized Change action selects another eligible person and explains the creator's resulting membership. Add optional contributors without assigning professional titles as permission levels. Do not allow team entries to introduce a second Lead.
3. Offer optional related-matter search over accessible candidates, with a short reason and relation type. It may be deferred until after creation. Avoid displaying hidden matches or counts.
4. Save once using an operation key. Validate the selected lead, client eligibility, wall policy and required profile fields on the server. Commit matter, initial lead/team, access and domain event together.
5. Navigate to the saved matter. Show **Created — pending conflict clearance** when Pending; show **Matter opened** only when Open. Explain the permitted next actions: run/record conflict clearance, add people, attach permitted intake documents if firm policy allows, or add documents after opening.

States: initial; client unavailable; required information missing; saving; conflict/duplicate candidate warning; recoverable server failure; known saved result after a timeout; Pending; Open. Preserve user input on validation/network failure. A retry must not create a new matter when the original save succeeded.

The latest brief explicitly requires associates to create matters. The older product decision limiting creation to partners/Risk/admin is a policy conflict to resolve in favor of the latest approved requirement, without making associates administrators.

## Matter People

Default directory: name, firm title, matter responsibility and active/former status. Display effective access only where the viewer can inspect it. Keep professional title (Senior Associate), responsibility (Lead / Contributor / Reviewer) and access (Read / Edit / Manage) as distinct concepts.

An authorized contextual menu opens **Edit membership**. It stages responsibility and effective dates locally, explains access consequences, validates on save and then refreshes the directory. Removal is a separate deliberate action with the existing confirmation. Preserve historical work and audit attribution. A former member is visibly former; their old membership must not grant current access.

Lead handover uses one server operation, one transaction and one audit record. Show the proposed new lead and the previous lead's resulting responsibility before confirmation. A failed save retains the previous state; a stale dialog asks the user to refresh.

## Matter Documents

Open matter → Documents → Add documents → upload or select an existing accessible document → confirm metadata/folder → submit → per-file progress → readiness → preview/search.

For each file show separate persisted stages: received, validated/scanned, original stored, extracted, lexical index ready, semantic index ready, preview ready. A completed original upload is not a promise that every downstream stage succeeded. A failed embedding stage may leave lexical search usable, provided that partial readiness is communicated and semantic retry is durable.

Validate all file signatures and limits before misleading success. A duplicate references the existing authorized document or reports skipped. One invalid file must have a clear outcome; if validation rejects a whole batch, say that no file was accepted. Preserve original bytes and version hashes. Document removal from a matter is different from permanent disposal, which stays under records/hold rules.

A converter failure shows unavailable preview with an authorized original download and an explicitly lower-fidelity Text option. Retain version identity, page provenance and citations. Use search success only after the relevant index is ready; do not invent a progress percentage for unknown-duration work.

## Related matters

Use deterministic same-client, shared entity, explicit previous transaction or user-entered relationships first. Show accessible candidates with an understandable reason. Current relation types include related, follow_up_to, parallel_proceeding, appeal_of, same_transaction and precedent_for. Preserve source/target orientation for asymmetric types and display the inverse label at the other endpoint.

Ordinary authorized linking should not introduce approvals. The existing service requires edit access on both matters; retain that rule unless a specific alternative is approved. A person with source edit and target read can request the target's manager to approve a link if that feature is approved. The target manager decides only the target-side linkage; approval does not grant matter/content access. Rejection produces no edge and exposes no additional metadata. A person who cannot read the target cannot search for it or infer that a hidden request exists.

Recheck authorization at request, approval and display time. An inaccessible target disappears from related results without revealing its title, number, reason or hidden-result count. Removing a link changes the relationship, not either matter or its permissions.

## Search and navigation

Keep the existing contextual help dialog. `?` opens help outside text-entry contexts. Cmd+K and Ctrl+K open global search; Escape closes the dialog and restores focus. Global search should not execute local editor commands or steal ordinary typed characters. The current tested help/search interactions worked.

Search includes authorized matter/document hits, stable document numbers, relevant snippets and empty/error states. Newly filed text must be discoverable after lexical readiness; semantic readiness is a distinct status. Apply access before retrieval and suggestions, and again before opening or downloading a result. The same restriction applies to citations, cached results and related recommendations.

At 390 pixels the tested page did not overflow the viewport. Matter tabs scroll horizontally; do not infer they are absent from a cropped screenshot. Still test every action by keyboard and screen reader before claiming accessibility. Keep the calm wine/paper palette, serif headings, readable body typography, shared buttons and contextual dialogs; a design-system rewrite is not warranted by this pass.

## Proposed permission matrix

`A` = allowed within applicable firm policy. `M` = requires Manage on that matter. `E` = requires Edit. `R` = requires Read. `—` = no authority from that role alone. Explicit screens and ethical walls override grants; closed/archived restrictions apply after access. This is a proposed default, not a transcription of every currently configured role.

| Capability | Partner | Senior associate | Associate | Paralegal | Firm administrator | Restricted external collaborator |
|---|---|---|---|---|---|---|
| Create matter | A | A | A | Firm-configured; default off | A if assigned this business capability | — |
| Initial lead on own authorized creation | Default self | Default self | Default self | Only if creation and lead eligibility explicitly allowed | Explicit lead/self according to business role; never administration of existing files | — |
| View matter | R | R | R | R | R; admin title grants no content | Explicit R only, if product scope supports it |
| Edit matter metadata | M | M | M | M if explicitly granted | M only | — by default |
| Manage membership | M | M | M | M only if explicitly eligible | M only | — |
| Change lead | M plus eligibility check | M plus eligibility check | M plus eligibility check | Explicit delegated capability | M only; no override by title | — |
| Add document or version | E | E | E | E | E only | Explicit scope only; separate upload-request workflow preferred |
| Remove filing from matter | E plus records constraints | E plus records constraints | E plus records constraints | E plus records constraints | E only | — by default |
| Read confidential document | R plus document restrictions | R plus document restrictions | R plus document restrictions | R plus document restrictions | R plus document restrictions | Named grant only |
| Download original | R plus download policy | R plus download policy | R plus download policy | R plus download policy | Same; no blanket exemption | Separate explicit permission |
| Link/unlink matters | E on both endpoints | E on both endpoints | E on both endpoints | E on both endpoints | E on both endpoints | — |
| Close/reopen/archive | M plus lifecycle/hold rules | M plus lifecycle/hold rules | M plus lifecycle/hold rules | Explicit delegated capability | M only | — |
| Firm user/settings administration | — unless separate admin role | — | — | — | Assigned administrative capabilities | — |
| Ethical-wall oversight | Separate Risk capability | Separate Risk capability | — | — | Separate Risk capability, not automatic | — |

Read-only members are capped at Read regardless of membership. “Read-only” must not be confused with “view without download”; download restrictions need their own policy. Existing `fee_earner` can represent both associate seniorities; avoid unnecessary new roles just to match titles.

## Enforcement boundaries

| Boundary | Required checks / existing seam |
|---|---|
| Session/API identity | Authenticate credential, active person, firm binding, expiry/revocation; `app/auth/deps.py` and auth services |
| Tenant boundary | Request DB role, firm context and PostgreSQL RLS; owner credentials limited to system jobs |
| Matter content | Compiled ACL plus `matter_level`, date-valid staffing, screens and document-specific restrictions |
| Matter mutations | `matters.create`, Manage/Edit capability, lifecycle, concurrency precondition and transaction invariants |
| Search/retrieval | Access in candidate queries before results reach reranking or an LLM; firm/actor/access epoch in caches |
| Preview/download/export | Recheck document/version access and download policy, including signed-link expiry |
| Relationships | Access to both endpoints; edge direction; no hidden names/counts; approval cannot create a content grant |
| Processing workers | Persist firm/actor/source version, recheck eligibility at execution, idempotent jobs and auditable stage transitions |
| Administration | Separate role management, sign-in, records and Risk capabilities; no implied confidential-content access |
| Audit | Actor, firm, object, effective change, outcome and request ID; avoid document bodies/secrets in general logs |

Ownership records who created the matter. Lead identifies accountable responsibility. Membership identifies participation over time. Effective access is calculated from policy, grants, membership and barriers. Changing one must not silently rewrite the others.

The tested outsider could find the client directory entry “Acme Technologies Private Limited” while restricted matters/documents stayed hidden. Decide explicitly whether client identity belongs inside a wall. Do not label this safe or a leak until that policy is defined.
