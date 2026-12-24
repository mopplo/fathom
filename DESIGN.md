---
name: Fathom
description: Institutional dark terminal for multi-market research and paper execution
colors:
  bg: "#07080c"
  inset: "#0a0d12"
  panel: "#10151c"
  panel-2: "#171e28"
  line: "#1e2733"
  line-strong: "#314155"
  fg: "#e7eef6"
  muted: "#8b9bb0"
  accent: "#7ec8d3"
  ok: "#3ecf8e"
  bad: "#ef6a4c"
  warn: "#e0b15a"
  flash-up: "rgba(62, 207, 142, 0.14)"
  flash-down: "rgba(239, 106, 76, 0.14)"
typography:
  body:
    fontFamily: "IBM Plex Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.4
  label:
    fontFamily: "IBM Plex Mono, ui-monospace, monospace"
    fontSize: "11px"
    fontWeight: 500
    letterSpacing: "0.08em"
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
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
components:
  button:
    backgroundColor: "{colors.panel-2}"
    textColor: "{colors.fg}"
    rounded: "{rounded.sm}"
    padding: "4px 8px"
  button-active:
    backgroundColor: "{colors.panel-2}"
    textColor: "{colors.accent}"
  panel:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.fg}"
    rounded: "{rounded.sm}"
---

## Overview

Fathom's board is an Operate surface: a dense institutional terminal. The mark is the monospace `FATHOM.` word and a restrained cyan accent. Numbers are tabular. Motion is a short price flash and nothing else. Information density stays; hierarchy comes from four background layers and two border weights.

## Colors

- Stack: `bg` (app) → `inset` (gutters, inputs) → `panel` (working surface) → `panel-2` (headers, chips).
- `line` is a hairline. `line-strong` frames the top bar, status bar, and sticky headers.
- `ok` and `bad` differ in hue, not only lightness, so a red/green deficiency still separates up from down.
- Accent is for selection, focus, and the active sort. It is not a gradient and it does not glow.

## Typography

- Prose: IBM Plex Sans 13px.
- Labels: IBM Plex Mono 11px, tracked.
- Numbers, keys, status: IBM Plex Mono with `tabular-nums`.
- No display type on the board.

## Layout

- Full viewport: top bar, main, status. Nothing else stacks above the content.
- Top bar: brand, four pages (Today, Markets, Evidence, Ledger), market search, health light, execution mode. The health light names the worst job and opens the ops drawer (pipeline, funnel, LLM spend, exec controls).
- Pages are organized by job, not by market. Today answers "anything need me?" with three plain-English verdict lines, the strategy stage table, positions and fills. Markets holds the PRED / CRYPTO / CHAIN watchlist, tape and inspector as sub-tabs; PRED rows name the category and who priced them (LLM, blind LLM, volatility model). Evidence holds proof per lane: PRED reliability curve, weekly skill with its 95% band, skill by category and pricing source, and the large-disagreement subset; CRYPTO backtests vs buy-and-hold; CHAIN forward returns. Ledger holds money: equity and per-strategy PnL, open positions, the order blotter (click a row for its quote snapshot) and the journal.
- Every headline number sits next to a sentence that says what it means.
- Sticky tape headers. Columns sort in place.

## Elevation

- Flat panels. No glow, no stacked shadow, no glass.
- Price flash is a 280ms wash at low opacity.

## Shapes

- Radius 3px. No pills.

## Components

- Page tabs, market sub-tabs, verdict rows, stage chips (Collecting / No edge / Edge, waiting / Live / Idle), tape rows, inspector key-value grid, cumulative depth, SVG sparklines.
- Command palette groups pages and tools and shows the key.
- Status bar includes feed state and milliseconds since the last successful refresh.
- Empty states keep the reason string from `/api/overview`.

## Do's and Don'ts

- Do keep terminal density and monospace numerics.
- Do show pipeline health permanently, as the top-bar health light.
- Don't put raw counters or heartbeats on Today; they live in the ops drawer.
- Don't introduce a second typeface, purple themes, gradient text, or card stacks.
- Don't leave CHAIN as a silent placeholder once DexScreener is wired.
