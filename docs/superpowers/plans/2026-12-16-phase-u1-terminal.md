# U1 institutional terminal

Visual system for the board: four background layers, hairline vs strong borders, separable up/down colors, tabular numbers. CSS is split into `web/app/styles/tokens.css`, `layout.css`, and `components.css`. `DESIGN.md` records the Operate terminal.

Board behavior in this pass: PRED tape sorts by edge, mid, or time-to-end; depth bars show cumulative size; the command palette lists lane and tool keys; the status bar shows milliseconds since the last successful refresh.
