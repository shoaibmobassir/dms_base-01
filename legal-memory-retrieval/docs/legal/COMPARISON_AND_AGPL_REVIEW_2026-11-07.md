# Mike comparison and licensing review — 7 November 2026

This is an engineering review, not a legal opinion or a certification of license compliance. The comparison uses the local Mike checkout at `1b58c7aa` plus its uncommitted additions, the 1 November reverse-engineering dossier, and Precentis platform `78ef030` together with assistant-flow `a1b62fa`. Mike's checkout was 651 commits behind its recorded remote tracking branch; it is not a comparison with current upstream. The dossier itself distinguishes source evidence from runtime evidence; its 169 public workflows are a separate MIT-licensed snapshot.

## Product comparison and status

| Journey | Mike evidence | Precentis on the combined branches | Remaining validation or work |
| --- | --- | --- | --- |
| Firm knowledge | Dossier describes document tools and per-resource access; local matter screens include prototypes | Hybrid retrieval, matter and permission-aware firm search, citations and grounding | Re-run retrieval, access-control and lawyer acceptance gates on the integrated branch; do not infer parity from route counts. |
| Documents | Upload, version history and Word redlines; dossier identifies mutable versions | Version allocation under lock, immutable version files, file hashes, version-pinned references, audit and lineage | Verify existing data backfill, storage integrity and concurrent saves against an isolated migrated database. |
| Assistant | Chat, document tools, workflows and model choices | Shared conversation UI, turn planning, resumable questions, file generation, templates, centrally approved models | Turn-plan precision and grounding evaluation; confirm full suite after integration. |
| Review and playbooks | Tabular reviews, workflow catalog and review chat | Durable review processing, source-change staleness, position-based flags with lawyer overrides, source-checked review citations, versioned playbooks | Lawyer-labelled review accuracy fixture and 30 independently authored, reviewed playbooks remain outstanding. |
| Web and authorities | CourtListener research in the dossier | Official-first Firecrawl, open-web LangSearch, snapshots, query guard, US CourtListener provider | The recorded live run cited official sources in 2/6 versus a 0.80 target; quota failures and truncated sources limit interpretation. Repeat with sufficient model quota, check confidentiality controls and obtain US lawyer review of binding rules. |
| Word | Word task pane and live revision workflow | Pane sign-in, live document context, tracked proposals, version save/file, generated manifest | Actual Word Windows, Mac and web matrix, tenant manifest validation and ribbon remain open. Stand-in evidence is not host evidence. |
| Platform | Export, authentication, connector and audit features described in dossier | Step-up, export/erasure registry, outbound guard, connector management, feedback, audit and schema-drift checks in source | Run isolated-database integration, security and recovery checks; connector-to-assistant integration is subject to the provenance review recorded in plan 38. |

The historical comparison matrix in the beyond-mike worktree describes an earlier `develop` baseline (`2916ccb`), not the current combined implementation. Its plan files are ignored by Git, so their presence in that worktree does not mean they are committed or present in another worktree.

## AGPL and provenance findings

1. The local Mike repository declares `AGPL-3.0-only` in package manifests and contains the AGPLv3 license. Modified AGPL programs that support remote network interaction carry the section 13 corresponding-source offer requirement; conveyance has further conditions. Whether Precentis contains a derivative work is a fact-specific legal question; product similarity, independent design notes, separate processes and HTTP APIs are not conclusive on their own. See [AGPLv3](https://www.gnu.org/licenses/agpl-3.0.html) and the [GNU FAQ](https://www.gnu.org/licenses/gpl-faq.html).
2. The origin record asserts independent implementation for plan 38 features, but those assertions were not independently verified here. The plan explicitly identifies a pending independent similarity review of the chat citations, quote handling, fences and tool schemas. Preserve version history, requirements, authorship and the dossier; arrange independent reviewer and qualified counsel review before making a proprietary-release claim. Avoid incorporating Mike code, distinctive expression or test fixtures while that question remains open.
3. The public workflow snapshot carries an MIT license and separate provenance. The dossier contains its text; the presence of that snapshot does not license Mike's AGPL application. If any MIT material is distributed or adapted, verify its exact source and retain required copyright and permission notices. No complete repository-wide similarity or copied-content scan has been completed here.
4. Firecrawl is called as a separate HTTP service, with no Firecrawl SDK evident in the web provider. Service separation alone does not establish a legal conclusion: confirm the actual deployed component, version, modifications, integration, applicable hosted terms and data processing terms. Verify LangSearch and CourtListener terms and data handling separately.
5. A metadata-only scan of the frontend lockfile found 325 package entries, including `jszip` declared `(MIT OR GPL-3.0-or-later)`, where MIT is an available license choice. No AGPL string appeared in that lockfile. This is not an exhaustive dependency audit: package metadata and dual-license choices need verification, bundled assets and notices need review, and Python locked dependencies, images, transitive binaries, services and deployment artifacts still need a version-specific SBOM and license review. The protocol's `DEPENDENCY_AUDIT.md` is not present at the stated location.

## Priority next steps

1. Independent provenance/similarity and legal review; produce a dependency SBOM and third-party notice inventory, including service and font/asset terms.
2. Test the combined branch against a private, fully migrated database; resolve failures and run the established retrieval, grounding, access and schema-drift gates.
3. Obtain model capacity, rerun web eval with the original scoring criteria, and document all failures rather than treating a small live sample as a pass.
4. Execute the Word host matrix before a pilot; review the generated manifest in a real tenant.
5. Prioritise lawyer-reviewed playbooks and the review-accuracy fixture for Precentis customers.

The API credentials were supplied in chat; rotate them and keep replacement values in the deployment secret store, not Git, logs or documentation.
