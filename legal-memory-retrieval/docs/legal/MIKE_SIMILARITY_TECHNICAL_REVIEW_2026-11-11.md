# Mike similarity: technical review, 11 November 2026

**Status: open; release gate remains in force.** This is a technical comparison for the owner, the required independent reviewer and counsel. It is not legal advice, an independence certification, or a conclusion about copyright, derivation or licensing. The reviewer was already exposed to Mike source during earlier research and therefore cannot represent this review as independently performed. The reviewer has not authored replacement product text and must not serve as the unexposed writer. The separate human review, writer and counsel remain required.

## Scope and identities

- Precentis worktree: commit `09887c8e29b398e1b126ba212d8495d7212b0ed4`, inspected without application changes. The comparison uses the current tracked source and the historical Precentis commit `1e346f44` where identified below.
- Local Mike reference: commit `1b58c7aa0520ff185c44698cea1a9e0c96af50ab`; the five reference files named below have no local Git modifications. This is a local snapshot, not a claim about present upstream or Mike's contents on the historical Precentis commit date.
- Method: inspect each side's named source; parse Python string constants with `ast`; extract the relevant TypeScript literal; compare case-sensitive strings and SHA-256; rerun the existing similarity screen to a separate report; manually compare the relevant functional structure. No application or provider was executed and no legal determination was made.
- This report deliberately does not reproduce reference-source wording. The source-derived [mechanical scan](similarity_scan_2026-11-11.md) contains Precentis excerpts that may themselves match the reference. Do **not** provide it or the implicated files to the unexposed writer.

## Finding 1 — four consecutive prompt sections are exactly equal

In [Precentis system prompt](../../app/chat/system_prompt.py#L97) the safety string contains the same four consecutive sections as [Mike's prompt](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /mike/backend/src/lib/chat/prompts.ts:69>): document naming, reasoning trace presentation, untrusted input, and workflow instruction boundaries. Comparing the exact decoded strings from the beginning of the first heading up to the next `GENERAL GUIDANCE:` heading gives **2,334 characters, exactly equal**, including line breaks and punctuation. Both sides' UTF-8 SHA-256 for that selected range is:

`ad7f0d0c0fc6e638f0fdd8ea29ad0c1d3e907915973456cf7238c3c3a8cbcfe0`

The same exact range also appears in [the evaluation baseline](../../evals/research/baseline_system_prompt_bf4eb59.py#L66). The Precentis region in commit `1e346f44` equals the current Precentis range and has the same digest. This establishes presence at that commit; it does not by itself establish when Mike first had the text, the direction of copying, authorship, or intent.

The earlier scan's **82%** applies to its 8-word-shingle score for the larger safety literal, including content outside these four sections. It does **not** mean that only 82% of each individual section matches. The exact comparison narrows and strengthens the factual finding. The four sections are used by `build_system_prompt` in application chat; the baseline also has an evaluation use via `evals/research/lrb_bench.py`. Handle the evaluation copy in any approved remediation and in counsel's historical-distribution analysis; changing the production prompt alone would leave another copy in the repository.

## Finding 2 — five tool descriptions contain overlapping material

The existing screen reports 11 100%-score **Python string fragments**, not 11 complete tool descriptions. Comparing decoded full description fields in [Precentis schema](../../app/chat/tools/schema.py#L135) to the corresponding local [Mike schema](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /mike/backend/src/lib/chat/tools/toolSchemas.ts:14>) gives:

| Tool capability | Character comparison against named corresponding description |
| --- | --- |
| `fetch_documents` | Precentis description is an exact 168-character prefix of the 321-character Mike description. |
| `find_in_document` | Precentis description is an exact 245-character prefix of the 379-character Mike description. |
| `generate_docx` | Complete descriptions match exactly: 183 characters each. |
| `generate_excel` | Descriptions differ overall; an opening fragment matches exactly. |
| `ask_inputs` | Descriptions differ overall; an opening fragment matches exactly. |

The DOCX section-content **parameter description** also matches in wording except for a final full stop. Of the 11 reported lexical fragments, ten match a substring of the reference character-for-character after removing whitespace around the individual Python string token; the remaining parameter-description fragment differs by that punctuation. The scanner lowercases and ignores punctuation when making shingles, so a reported 100% is not itself a byte-equality test. Adjacent Python string tokens form one runtime description, which is why the screen's 11 fragments must not be counted as 11 whole descriptions.

The user-visible capability and parameters of each tool should be preserved or intentionally changed under product review; similar names (`ask_inputs`, `generate_docx`, `generate_excel` and others) are separately within the existing review scope. Do not rename APIs or claim a name is legally permissible solely on this technical evidence. Counsel and compatibility owners must decide treatment of names, old releases and history.

## Finding 3 — further code expression merits the planned independent review

The original plan names three implementation areas, not merely the tool descriptions. A focused side-by-side reading found material similarities in sequence and expression that the prose-only screen does not resolve:

1. [Precentis quote verification](../../app/chat/verify_citations.py#L114) and [Mike quote verification](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /mike/backend/src/lib/chat/verifyCitations.ts:25>) both use the same named three-tier progression, normalized-offset reconstruction, and similar page-break and ellipsis segmentation sequence. They have implementation differences, including language and normalization details. Similarity of an algorithm alone does not resolve the origin or legal treatment of a particular implementation.
2. [Precentis partial citation parsing](../../app/chat/citations.py#L207) and [Mike partial citation parsing](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /mike/backend/src/lib/chat/citations.ts:232>) use a closely corresponding ordered state machine for string/escape state, nesting depth, complete object extraction and JSON parsing; several names also match. Common parsing requirements are not themselves proof of copying, and origin has not been established.
3. [Precentis spotlighting](../../app/chat/spotlight.py#L17) and [Mike context builders](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /mike/backend/src/lib/chat/contextBuilders.ts:26>) use matching fence names, a random 16-byte nonce, nonce replacement, a corresponding fence-tag regex/escaping operation, and matching wrapper patterns. The descriptions and comments also show close similarities. A technical/legal reviewer should assess the actual expression, provenance and appropriate remedy rather than relying on the statement of independence in a source comment.

These are **review leads, not a legal conclusion or proof of independent authorship**. They may increase the remediation scope beyond descriptions and a prompt. The clean-room brief accompanying this report covers the five tool descriptions and prompt requirements only; it does not authorize an unexposed writer to implement new citation, matching or fencing code until the required reviewer and counsel define that scope. Do not treat the prompt/tool rewrite as clearing these code areas.

## Screen reproduced and limitations

On this snapshot the command below produced [the 11 November screen](similarity_scan_2026-11-11.md): 744 Precentis and 682 reference source files, 14 flagged literal entries and 671 shared identifier occurrences. The previous screen had 670 identifiers; the additional occurrence is a common `toLocaleDateString` identifier in `frontend/src/components/workbench/Playbooks.tsx`. The 14 flagged literals match the previous screen's set; one is a common sample governing-law sentence and still needs context rather than automatic attribution.

```bash
python3 scripts/similarity_scan.py --reference '/absolute/path/to/mike' --out /tmp/precentis-mike-similarity-review.md
```

The screen operates on selected source extensions and literal/identifier regexes, excludes some directories and literals, uses eight-word shingles and a 50% threshold, and truncates displayed excerpts. It counts each matching shingle against a **reference file's union of shingles**, not necessarily one literal despite the script's high-level description. It does not reliably recognize translated code or expression below its threshold, inspect all artifacts, or prove no overlap. Its identifier count is per name-and-Precentis-file occurrence, not a count of distinctive copied identifiers. A score is neither a legal finding nor a causal history.

## Source identity checks

| File | SHA-256 of inspected file bytes |
| --- | --- |
| `app/chat/system_prompt.py` | `b72e6bc0988a22cea74f6f12e6222d66830300121a3864afe51e8d7d5001b243` |
| `evals/research/baseline_system_prompt_bf4eb59.py` | `ad5ead60a3d039ef645603c94ec359d8a39420a3db4fdd896b9ff0cdaffe354a` |
| `app/chat/tools/schema.py` | `3e434c746fc6e3d459bb12d5b20415d35b00accb1fc2e7b92e97739022ec0eac` |
| `app/chat/citations.py` | `39797c5dbb2139085aa4fc6f03af59bcc6426b7f2fd92a1dda62b8c9e0663b32` |
| `app/chat/verify_citations.py` | `738d3950cb957b4185a2a37e1686009cc0c95ddc41822ce6d6c446f51437db82` |
| `app/chat/spotlight.py` | `ca568d0dd2874e87932ba5c69940b5f7b78d2db9a132882b0d14be877db97310` |
| Mike `backend/src/lib/chat/prompts.ts` | `1eedb4595d67a60fe28d2c4bfa4d056e06a88aa68f1b221c1386615952c6bca9` |
| Mike `backend/src/lib/chat/tools/toolSchemas.ts` | `321219dffdfc6b8c77b130d17625c58ccd57b99933bdd809d9e4d204dfba2707` |
| Mike `backend/src/lib/chat/verifyCitations.ts` | `b85155d0f7643a82f490b8303a3643a98797a270934e229457218de59c8c1dfe` |
| Mike `backend/src/lib/chat/citations.ts` | `05ba29c41325e6e1cd078e62b23ee293d5db6875ec2fe12a5dcb3f3df2677b70` |
| Mike `backend/src/lib/chat/contextBuilders.ts` | `c7e566b2e6b5aef98b573ef671f521a1a0747e0642e37355d399f2523d3f88f9` |

## Next roles and gate

1. A genuinely independent reviewer should verify the scope and this comparison, review the three code areas against the project plan, and record their own identity, methods and findings. They must not then write the replacement.
2. A separate person who has not read Mike's code/text or the matched Precentis material may use only the [isolated writer brief](CLEAN_ROOM_WRITER_BRIEF_2026-11-11.md) and separately supplied neutral product requirements. They should declare prior exposure and provide independently written candidate text. Their delivery is a proposed artifact, not an automatic clearance.
3. An integrator can separately map accepted candidate text to the existing interfaces and evaluate behavior, including prompt-injection regression cases and citations. If the reviewer/counsel expand the scope to implementations, prepare distinct neutral requirements and assign them to an eligible writer.
4. Counsel must advise on scope, historical versions and intended distribution. Record actual decisions and evidence; do not claim a person approved work they have not reviewed.
5. No release build containing the identified material should ship before the user's requested independent review, separate writer and counsel review. Preserve existing history and evidence; do not rewrite history to hide the issue.
