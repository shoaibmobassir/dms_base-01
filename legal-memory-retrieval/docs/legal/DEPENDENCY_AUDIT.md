# Dependency licence audit

New runtime and build dependencies, checked before adding (CLAUDE.md: audit licences; no copyleft without review).
Versions are those in `frontend/package-lock.json` at the time of the check.

| Package | Version | Licence | Why | Checked |
| --- | --- | --- | --- | --- |
| @openuidev/react-lang | 1.2.0 | MIT | OpenUI renderer: generated cards in MatterOps and the Assistant (plan 48) | 2026-12-02 |
| @openuidev/lang-core | 1.2.0 | MIT | OpenUI parser/prompt; sends PostHog telemetry from Node unless `OPENUI_TELEMETRY_DISABLED=1 DO_NOT_TRACK=1` | 2026-12-02 |
| zod | 4.x | MIT | OpenUI component schemas | 2026-12-02 |
| @astryxdesign/core | 0.7.17 | MIT | Meta's Astryx design system (React 19, StyleX, pre-built CSS): app shell and components (UI rebuild, 2026-12-03) | 2026-12-03 |
| @astryxdesign/theme-neutral | 0.7.17 | MIT | Base theme the Precentis theme extends (`frontend/themes/precentis`) | 2026-12-03 |
| @astryxdesign/cli (dev) | 0.7.17 | MIT | Theme editor, component docs, templates | 2026-12-03 |
| @stylexjs/stylex | 0.19.x | MIT | Peer dependency of Astryx core (no build plugin used) | 2026-12-03 |
| intl-messageformat | 11.x | BSD-3-Clause | Dependency of Astryx core (permissive) | 2026-12-03 |
| @fontsource/inter | 5.3.0 | OFL-1.1 | Self-hosted Inter for the UI (font licence permits bundling) | 2026-12-03 |

Notes
- Astryx is in public beta (0.x). Pin exact versions and run `npx astryx upgrade --from <old> --apply` after a bump.
- No package above is copyleft. None is derived from the Mike project.
- Removed (no longer used after the redesign): @fontsource-variable/manrope, @fontsource/dm-serif-display, @fontsource/ibm-plex-mono.
