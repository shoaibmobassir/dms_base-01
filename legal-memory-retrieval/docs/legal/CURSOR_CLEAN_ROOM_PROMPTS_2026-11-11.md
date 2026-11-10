# Cursor prompts: clean-room rewrite and review of the assistant text (2026-11-11)

Runs the [writer brief](CLEAN_ROOM_WRITER_BRIEF_2026-11-11.md) in Cursor in four separate sessions, using the
Elephant-Goldfish Model (EGM, github.com/google/elephant-goldfish-model, Apache-2.0) for fresh-context review. Each
session has its own workspace and its own allowed reading. **Never run two stages in the same chat or workspace.**

Not legal advice. Written by someone exposed to Mike; it contains no Mike text and no implicated Precentis text. The
release stop in [IP_ORIGIN_RECORD.md](IP_ORIGIN_RECORD.md) stays until a human reviewer and counsel close it.

## Limits to tell counsel

- An AI writer has no "exposure statement" a person can sign. A model may have been trained on public code, including
  Mike's. The process controls what it reads in the session, not what it learned before. Counsel decides whether
  AI-drafted text from this process is acceptable, or whether a person must write it.
- EGM's Cursor adapter is experimental (its `docs/cursor.md`): read-only reviewers and fresh contexts are not proven
  in Cursor. The real isolation here is the **workspace folder**: stage 1 and 2 folders hold nothing but the brief.
- Cursor must not reach the other material: open the folder in a **new Cursor profile** (no Memories, no indexed
  Precentis or Mike folders, no MCP servers, web search off). Record the Cursor version, model and date.

## Setup (a person does this, once)

```sh
mkdir -p ~/precentis-cleanroom/writer
cp "<repo>/legal-memory-retrieval/docs/legal/CLEAN_ROOM_WRITER_BRIEF_2026-11-11.md" ~/precentis-cleanroom/writer/BRIEF.md
# EGM for Cursor, as its docs/cursor.md describes (a clean checkout of the EGM repository):
#   egm_candidate="$HOME/.cursor/plugins/local/egm"; mkdir -p "$(dirname "$egm_candidate")"
#   mkdir "$egm_candidate" && cp -R .cursor-plugin skills agents resources docs LICENSE "$egm_candidate/"
```

Copy nothing else into `~/precentis-cleanroom/writer`: not the comparison report, scans, record, old prompt, tool
schema, evaluation baseline, or any part of either repository.

---

## Stage 1: writer (Cursor, new profile, workspace `~/precentis-cleanroom/writer` only)

```text
You are drafting original text for a product. Work only from BRIEF.md in this folder.

Rules for this session:
- Read only BRIEF.md and files you create in this folder. Do not open, search or index any other folder, repository
  or website. Do not use web search, MCP tools or terminal commands that read outside this folder.
- If you recognise any wording from an existing open-source legal assistant, do not use it; write in your own words.
- Do not ask for or guess at existing product text. If a product fact is missing, write it under "Questions for the
  coordinator" instead of inventing it.

Deliverable: create CANDIDATE_TEXT.md with
1. one section per capability in the brief (Read multiple files, Search within a file, Create a word-processing file,
   Create a spreadsheet, Request missing information): a model-facing description of 1-4 sentences, and a one-line
   description for each input the brief names;
2. a section "Assistant behaviour instructions" covering every bullet under "Assistant behavior requirements", as
   plain numbered instructions to a language model, each traceable to its bullet (write the bullet number after it);
3. "Questions for the coordinator";
4. "Session statement": the model name, the date, and the exact list of files you read.

Plain, short sentences. No marketing. Do not claim outputs are verified or that a delimiter guarantees safety.
When finished, stop. Do not edit BRIEF.md.
```

## Stage 2: EGM goldfish review of the draft (same folder, NEW chat)

```text
EGM_ROOT: /Users/<you>/.cursor/plugins/local/egm
Read $EGM_ROOT/docs/cursor.md, then run /egm-review-loop with:
  TargetFile: CANDIDATE_TEXT.md
  SemanticTarget: full file
  Reviewers: design_critic, comprehension, style
  Standards: design_critic -> BRIEF.md, comprehension -> BRIEF.md, style -> BRIEF.md
  GoldfishContext: [BRIEF.md]
Reviewers check coverage of every requirement in BRIEF.md, ambiguity a model could misread, and prompt-injection
weaknesses (outside material treated as instructions, delimiter claims). Reviewers read only BRIEF.md and
CANDIDATE_TEXT.md. Show me the findings; apply only the fixes I approve, in this folder. Do not open anything outside it.
```

If Cursor cannot start fresh reviewer tasks, EGM stops: then a person reviews against the brief instead. Do not
accept a review done in the same chat.

## Stage 3: similarity check (Cursor in the Precentis repository; a DIFFERENT session and person)

This reviewer may read Mike and the old Precentis text; that is the point. They never send that text back to the
writer.

```text
Check ~/precentis-cleanroom/writer/CANDIDATE_TEXT.md for overlap with the reference project at
"<path to mike>" and with the Precentis text it replaces (app/chat/system_prompt.py, app/chat/tools/schema.py,
evals/research/baseline_system_prompt_bf4eb59.py).

1. Copy CANDIDATE_TEXT.md to a scratch folder as a .py file of string literals, one per paragraph, and run
   python3 scripts/similarity_scan.py --reference "<path to mike>" --ours <scratch folder> --out <scratch>/vs_ref.md;
   then again with --reference pointed at a folder holding copies of the three Precentis files (--out vs_old.md).
2. For each candidate paragraph, compute the longest common substring (case-folded, whitespace collapsed) against
   every string literal in the reference's backend/src/lib/chat and the three Precentis files. Report the length.
3. Report, per candidate paragraph: pass, or fail with the length of the longest shared run. Fail at 60+ characters
   shared, or any 8-word sequence shared that is not a common phrase. Never print reference text or old Precentis
   text in the report; show only candidate text.
4. Do not edit the candidate. Write the report to docs/legal/clean_room_similarity_<date>.md.
```

A failed paragraph goes back to stage 1 as "rewrite paragraph N" with no reason that quotes anything.

## Stage 4: integration and tests (Cursor in the Precentis repository; not the writer)

```text
Integrate the approved CANDIDATE_TEXT.md (similarity report: all pass) into the application:
- tool descriptions and input descriptions in app/chat/tools/schema.py: replace the description strings only; keep
  tool names, parameters and types unchanged (renames are a separate counsel/compatibility decision);
- the safety sections in app/chat/system_prompt.py: replace the four sections the technical review names
  (docs/legal/MIKE_SIMILARITY_TECHNICAL_REVIEW_2026-11-11.md, Finding 1) with the "Assistant behaviour
  instructions"; keep citation formats and structured-output contracts working;
- do not change evals/research/baseline_system_prompt_bf4eb59.py (a historical snapshot); list it for counsel.
Copy candidate text exactly; do not improve its wording. Then run:
  pytest tests/ -k "prompt or tool or citation or spotlight or chat" and the full suite;
  python3 scripts/similarity_scan.py --reference "<path to mike>" --out docs/legal/similarity_scan_<date>.md
and confirm the prompt and tool-description findings are gone. Record the change in docs/legal/IP_ORIGIN_RECORD.md
(who wrote, which sessions, model, dates, report links). Do not touch app/chat/verify_citations.py,
app/chat/citations.py or app/chat/spotlight.py: those are open review leads for the human reviewer and counsel.
```

## After stage 4 (people)

1. A human reviewer who did not take part checks the similarity report and the diff.
2. Counsel decides on AI-drafted text, the evaluation baseline, past releases, tool names, and the three code areas.
3. Only then lift the release stop in IP_ORIGIN_RECORD.md.
