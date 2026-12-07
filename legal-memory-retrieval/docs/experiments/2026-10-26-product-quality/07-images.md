# Screenshot and rendered-page evidence

**30 PNGs**, captured 26 October 2026. Desktop: 1440×1000; phone: 390×844. Document page images were rasterized from actual conversion output with Poppler. The images are evidence, not redesigned mockups.

Most UI images show the final corrected local font environment on port 8153. The two original font diagnostics are explicitly labeled. Screens may include records created during experiments; original-data counts come from the pre-experiment database snapshot. Text extracted for screenshot diagnostics includes decorative icon names even when the icons render correctly, so use the images to judge that detail.

## 01 partner matters

Partner matter list. EXP-QA records belong only to the isolated experiment snapshot; their empty Pending state is not part of the original baseline.

![01 partner matters](images/01-partner-matters.png)

## 02 new matter

Current compact creation form. Default lead is described, but there is no visible lead selector.

![02 new matter](images/02-new-matter.png)

## 03 shortcuts help

Contextual keyboard-help dialog opened with ?. The existing feature worked.

![03 shortcuts help](images/03-shortcuts-help.png)

## 04 search control

Ctrl+K opens global search in the tested Chrome environment.

![04 search control](images/04-search-control.png)

## 04 search meta

Cmd+K opens the same search interface.

![04 search meta](images/04-search-meta.png)

## 05 matter overview

Rendered financing overview, captured after the real matter number became visible. Repeated hearing deadlines conflict with the financing story.

![05 matter overview](images/05-matter-overview.png)

## 06 matter access

Access controls as an authorized matter lead. Labels and displayed permissions alone do not prove enforcement; API and RLS results are separate evidence.

![06 matter access](images/06-matter-access.png)

## 06 matter deadlines

Deadline view; content relevance still needs the story-aware seed checks.

![06 matter deadlines](images/06-matter-deadlines.png)

## 06 matter documents

Matter document list with the isolated synthetic upload present. Existing browser tests also verified filing from inside a matter.

![06 matter documents](images/06-matter-documents.png)

## 06 matter notes

Notes tab. This capture establishes its rendered state, not a complete editing journey.

![06 matter notes](images/06-matter-notes.png)

## 06 matter people

People view. Role/date editors, Make lead and removal controls are exposed in each row (F08). Removal does have a confirmation.

![06 matter people](images/06-matter-people.png)

## 06 matter related

Related view before the later directional-edge API experiment. See related-and-auth.json for that defect.

![06 matter related](images/06-matter-related.png)

## 06 matter timeline

Timeline tab. Rendered-state inspection only.

![06 matter timeline](images/06-matter-timeline.png)

## 07 document preview

Original DOCX converted to a paginated preview; the representative engagement letter preserves legal-page structure.

![07 document preview](images/07-document-preview.png)

## 08 network failure

Early two-second transport-failure capture. This is a loading/transitional frame, not proof of the final error UI. Use image 15 for that.

![08 network failure](images/08-network-failure.png)

## 09 mobile matter

390×844 viewport: readable matter overview, horizontal tab strip and bottom navigation. Root width stayed within 390 pixels.

![09 mobile matter](images/09-mobile-matter.png)

## 10 associate matters

Associate matter list has no New matter action, consistent with the server 403 (F01).

![10 associate matters](images/10-associate-matters.png)

## 11 restricted denial

Outsider receives an access-denied/not-found state without the restricted matter title.

![11 restricted denial](images/11-restricted-denial.png)

## 12 document sample 1

Converted witness statement, physical page 1 of 2. Extraction reported one page (F06). Source content still contains generic background wording.

![12 document sample 1](images/12-document-sample-1.png)

## 12 document sample 2

Converted short client letter. A short source legitimately produces one page.

![12 document sample 2](images/12-document-sample-2.png)

## 12 document sample 3

Converted offtake closing checklist. Layout is readable, but share-subscription and share-certificate steps mismatch the matter story (F10).

![12 document sample 3](images/12-document-sample-3.png)

## 12 document sample 4

Converted attendance note with a table before later source paragraphs, relevant to F07.

![12 document sample 4](images/12-document-sample-4.png)

## 13 fonts ready

Diagnostic from the initial default Vite configuration. Waiting for fonts did not fix HTTP 403 asset loads; icons-ready was set despite a failed font. Not a production screenshot.

![13 fonts ready](images/13-fonts-ready.png)

## 14 fonts corrected

Same local source after the temporary test-server filesystem allowance was corrected; fonts and icons load without an application change.

![14 fonts corrected](images/14-fonts-corrected.png)

## 15 network error after retries

After retries: a recoverable load error and Try again appear; breadcrumb incorrectly says Not found (F16).

![15 network error after retries](images/15-network-error-after-retries.png)

## 16 preview conversion failure

Simulated converter 415 produces an explicit unavailable-preview message and preserves original-download/Text choices. No silent extracted-text replacement.

![16 preview conversion failure](images/16-preview-conversion-failure.png)

## 17 ui created pending matter

Immediately after browser creation: Pending appears in the list, while the Matter opened toast is visible near the bottom. Navigation transition follows.

![17 ui created pending matter](images/17-ui-created-pending-matter.png)

## 18 created pending detail

The same browser-created matter after persisted details load. It is Pending and names the creator as lead.

![18 created pending detail](images/18-created-pending-detail.png)

## 19 new matter expanded

All optional creation fields expanded. There is still no lead selector or related-matter control in this form (F09 / proposed enhancement).

![19 new matter expanded](images/19-new-matter-expanded.png)

## diagnostic font 403 people

Original default-worktree font failure retained for comparison. Corrected People evidence is image 06; this is an experiment-environment artifact.

![diagnostic font 403 people](images/diagnostic-font-403-people.png)

