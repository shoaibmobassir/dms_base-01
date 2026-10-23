# 27b — Round 2: findings merged into one ordered fix list

Status date: 17 October 2026. Input: seven reviews (`var/ui-tour/A…G/findings.md`, 192 findings: A 28, B 26, C 28,
D 30, E 26, F 37, G 17; none P0; 33 P1). Method and rules: `27a_ui_agent_playbook.md`. Round-1 record: `27_ui_ux_flow_audit.md`.
Scores before round 2 (areas, 0–40): A 22, B 25, C 24, D 24, E 25, F 24, G 26.

Work is in packages, in this order (what misleads or blocks first, then shared components, then polish). Each package
ends with `tsc`, a build, fresh screenshots as the three people and a log line in plan 27 §9. "Done" below means built
and seen in a screenshot, not only edited.

Status key: ✅ done · 🔄 doing · ⬜ to do · ⏸ waits for the owner

## Owner questions raised by round 2

- **Q4 (R2-C-14).** Risk (anyone with the walls right) can read, and see in Documents, every person's **un-shared library
  file** (plan 22 W0.6: privileged, audited). My library says "Only you see them". Keep the Risk oversight (then say so
  in My library and mark those rows in Documents) or remove it (changes the shared `doc_acl_compile` function and
  recompiles every library document)? Not changed in this round. ⏸
- **Q5 (R2-F-03).** Settings shows engineering facts (retrieval engine, index version, embeddings) to everyone. This
  round moves them to a "For your administrator" fold, visible only to people who manage settings. Say if they should go.

## Packages

| # | Package | Findings | Status |
|---|---|---|---|
| W1 | **Deadlines say the truth** everywhere: missed is missed (Home, bell, my work, matter overview/tab/list, calendar all views), Mark done / Reopen, formatted dates, counts | A-01 A-02 A-06 A-28 B-01 B-02 B-03 F-02 F-10 F-31 | ✅ (A-01 phone clipping fixed by min-width; B-02 ISO dates on Timeline/People tabs left) |
| W2 | **Palette (⌘K)**: pages and actions stay when typing and come first; Enter takes the best match; phone rows; hints | A-03 A-04 A-05 A-13 A-27 | ✅ (A-05 recent items left) |
| W3 | **Folder browser**: sorting, select-all, title never crushed (second line for chips), tags and place on row, Esc clears, reader gating, empty-filter copy, tooltips, menu groups, named dialogs and toasts, undo trash, copy naming | B-04 B-06…B-10 B-17 B-24 C-18 C-24 C-25 D-01 D-03…D-08 D-17…D-23 D-25 D-26 D-30 | ✅ (D-30 drag between folders, D-25 per-place tag list left) |
| W4 | **Dialogs and pickers**: project picker bug, Cancel/Done everywhere, close-button size, focus returns to the opener, share confirmation | D-02 D-13 D-16 C-27 F-22 G-01 G-04 | ✅ |
| W5 | **Document page**: header actions grouped, access line for readers, one version format, plain words, compare text, check-in reason shown, editors (text file, phone, raw id), visibility pill labelled | C-01…C-08 C-11 C-12 C-13 C-20…C-23 C-28 D-14 D-15 D-20 | 🔄 (C-01…C-04, C-20…C-23 done; C-07 compare text, C-08, C-11, C-13, C-28 left) |
| W6 | **Ask and Assistant**: picker clipped, retry on the not-checked card, scope text, remove-with-undo, plain words, raw id, 404 noise | E-01…E-04 E-13…E-26 | 🔄 (E-01, E-03, E-04, E-13…E-15, E-17, E-19, E-21 done; E-02 scope chip clear left on purpose: it would re-run the question; E-16, E-18, E-20, E-22…E-26 left) |
| W7 | **Shell, Home, search, sign-in, not-found**: Home length and order, one not-found design with a way on, search result place, top bar on phone, focus ring, sign-in first screen | A-07…A-12 A-14…A-26 B-14 B-15 B-22 G-07 G-16 G-17 | 🔄 (A-12, A-15, B-22, G-07, A-09, A-20 done; A-10, A-11, A-14, A-17…A-19 left) |
| W8 | **Matters**: header on two rows, duplicate Add, tab keys, list header/sort/targets, new-matter dialog, workbench words | B-05 B-11…B-13 B-16 B-18…B-23 B-25 B-26 D-10 D-29 | 🔄 (B-05, B-06, B-07 partly; B-11…B-13, B-16, B-18…B-21, B-23…B-26 left) |
| W9 | **Accessibility and themes**: tree semantics and roving focus, dark primary contrast, Lead badge, phone targets, landmarks, reduced motion, admin menu | G-02 G-03 G-05…G-15 | 🔄 (G-01, G-02, G-03, G-04, G-13, G-14, G-15 done; G-05, G-06, G-08…G-12, G-16, G-17 left) |
| W10 | **Admin and permissions safety**: role chips and matrix confirm, Destroy confirms, phone admin, Records filter/sort, forms with labels, words not codes, redirect address | F-05…F-08 F-25…F-30 F-35 | 🔄 (F-05, F-06, F-07, F-08 done; F-25…F-30, F-35 left) |
| W11 | **Calendar, Clients, People, Settings**: phone calendar, dialogs, event validation, Settings internals folded, sessions list, My access, merge Cancel, labels | F-01 F-03 F-04 F-09 F-11…F-24 F-32…F-34 F-36 F-37 | 🔄 (F-01, F-02, F-03, F-04, F-10, F-11, F-13…F-15, F-17, F-19, F-31 done; F-09, F-12, F-16, F-18, F-20…F-24, F-32…F-34, F-36, F-37 left) |
| W12 | **Eyebrow and polish sweep**: small-caps captions, tooltips on truncated text, empty-state copy, workbench cleanup | A-07 A-22 A-24 B-13 C-05 C-09 C-10 D-09 D-11 D-12 D-27 D-28 E-05…E-12 | 🔄 (captions are quiet sentence case everywhere; tooltips and remaining copy left) |

(Finding ids abbreviate R2-<area>-<nn>: `A-03` is R2-A-03.)

## Log

See plan 27 §9 for dated entries per package.
