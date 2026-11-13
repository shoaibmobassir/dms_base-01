# GenOffice in Precentis

`vendor/genoffice` is a submodule of **Precentis/genoffice**, a fork of github.com/genspark-ai/genoffice
(Apache-2.0; its `ee/` directory is under a separate licence and is never used). Precentis runs the Docs editor
(`apps/docs/src/renderer`) in the browser at `/ui/editor/word.html`. The Precentis side lives in our repository
(`frontend/src/genoffice`, `frontend/editor/word.html`, `app/api/routers/editor_ai.py`), never in the fork.

The fork carries only the patches below, on branch `precentis`. Each is written so the editor behaves exactly as
upstream when Precentis does not use it, so it could be offered upstream.

| Commit | Patch | Why |
|---|---|---|
| `c16f883` | `renderer/host-options.tsx`: `window.genofficeHost` sets the product name and mark on the AI entry points, and the Track Changes default; used in `Ribbon.tsx`, `AiPanel.tsx`, `file-actions.ts` | The Genspark/GenOffice names and marks are trademarks the licence does not grant; law firms track changes by default |
| `5597880` | `host-options.tsx` `withProductName`, used in `ai/docs-skill.ts` and `ai/doc-writer.ts`: the AI's system prompts carry the host's product name | Without it the model calls itself GenOffice Docs inside Precentis |
| `98cfbf1` | `host-options.tsx` `skills` (given the editor) and `ai/AiPanel.tsx`: an embedding host adds its own agent skills beside the editor's | Precentis's firm tools (defined-terms check, firm search and reading) for the editor's AI |
| `d5deaeb`, `6222a6e` | `host-options.tsx` `runEditorTool` and `ai/AiPanel.tsx`: a host skill runs one of the editor's own tools, always tracked | The Assistant's edit cards place their suggestions in the open editor as tracked changes |

**Updating:** `scripts/genoffice_sync.sh` merges upstream `main` into the fork's `precentis` branch, runs GenOffice's
own `docx-engine` tests and our type checks, and leaves the result for review. Then run the editor gates in
`docs/experiments/editor_engine_genoffice_2026-11.md` before moving the submodule pointer.

**Licence duties:** keep GenOffice's LICENSE and NOTICE with the editor build, list it and its fonts in the
third-party notices (`scripts/dependency_audit.py`), and do not show GenOffice or Genspark names or marks.
