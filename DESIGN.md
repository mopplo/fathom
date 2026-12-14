---
name: Fathom
description: Dark terminal ops board for multi-market research and paper execution
colors:
  bg: "#070b10"
  panel: "#0d131a"
  panel-2: "#121a24"
  line: "#243041"
  fg: "#dce6f0"
  muted: "#7f8d9e"
  accent: "#3db8c5"
  ok: "#3ecf8e"
  bad: "#e86a73"
  warn: "#d4a017"
  flash-up: "rgba(62, 207, 142, 0.22)"
  flash-down: "rgba(232, 106, 115, 0.22)"
typography:
  body:
    fontFamily: "IBM Plex Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.35
  mono:
    fontFamily: "IBM Plex Mono, ui-monospace, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.3
  brand:
    fontFamily: "IBM Plex Mono, ui-monospace, monospace"
    fontSize: "13px"
    fontWeight: 600
    letterSpacing: "0.08em"
rounded:
  sm: "3px"
spacing:
  xs: "0.2rem"
  sm: "0.35rem"
  md: "0.7rem"
  lg: "1rem"
components:
  button:
    backgroundColor: "{colors.panel-2}"
    textColor: "{colors.fg}"
    rounded: "{rounded.sm}"
    padding: "0.25rem 0.5rem"
  button-active:
    backgroundColor: "{colors.panel-2}"
    textColor: "{colors.accent}"
  panel:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.fg}"
    rounded: "{rounded.sm}"
---

## Overview

Fathom's board is an **Operate** surface: dense, keyboard-first, dark terminal. Brand signal is the monospace `FATHOM.` mark and cyan accent. Information density beats decoration; motion is limited to price flash rows.

## Colors

- Background stack: `bg` → `panel` → `panel-2`.
- Semantic: `ok` / `bad` / `warn` for PnL, connection, halt.
- Accent cyan for selection, focus, and active lane tabs — not purple gradients.

## Typography

- UI copy: IBM Plex Sans 13px.
- Numbers, keys, status: IBM Plex Mono.
- Avoid oversized display type on the board.

## Layout

- Full-viewport grid: topbar → system pulse → main → status.
- Main: watchlist | tape | inspector on PRED; full-width tape on CRYPTO/CHAIN; Overview as multi-panel home.
- Prefer hairline borders (`line`) over cards with heavy shadow.

## Elevation & Depth

- Flat panels; no multi-layer shadows or glow stacks.
- Flash backgrounds for tick updates only.

## Shapes

- Radius 3px everywhere. No pill clusters.

## Components

- Lane tabs, exec chips, tape rows, inspector kv grid, SVG sparklines/depth.
- Empty states must include a concrete reason string from `/api/overview`.

## Do's and Don'ts

- Do keep terminal density and monospace numerics.
- Do show pipeline health and funnel counts permanently.
- Don't introduce Inter/Roboto, purple themes, or card-heavy dashboards.
- Don't leave CHAIN as a silent placeholder once DexScreener is wired.
