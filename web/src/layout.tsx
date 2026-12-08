import type { Child } from "hono/jsx";

const NAV: { href: string; label: string }[] = [
  { href: "/", label: "Overview" },
  { href: "/candidates", label: "Candidates" },
  { href: "/journal", label: "Journal" },
  { href: "/paper", label: "Paper" },
  { href: "/calibration", label: "Calibration" },
  { href: "/llm", label: "LLM spend" },
  { href: "/fills/new", label: "Log fill" },
];

export function Layout(props: { title: string; path?: string; children: Child }) {
  const path = props.path ?? "/";
  return (
    <html lang="en">
      <head>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>{props.title}</title>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin="" />
        <link
          href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap"
          rel="stylesheet"
        />
        <style>{`
          :root {
            color-scheme: dark;
            --bg: #0a1016;
            --bg-elevated: #0f1620;
            --surface: #141c27;
            --surface-2: #1a2431;
            --border: #2a3646;
            --border-strong: #3a4a5e;
            --fg: #e8eef4;
            --muted: #8d9aab;
            --accent: #3db8c5;
            --accent-dim: rgba(61, 184, 197, 0.14);
            --ok: #3ecf8e;
            --bad: #e86a73;
            --warn: #d4a017;
            --focus: #3db8c5;
            --radius: 6px;
            --font: "IBM Plex Sans", ui-sans-serif, system-ui, sans-serif;
            --mono: "IBM Plex Mono", ui-monospace, monospace;
          }
          * { box-sizing: border-box; }
          ::selection { background: var(--accent-dim); color: var(--fg); }
          html { scroll-behavior: smooth; }
          body {
            margin: 0;
            min-height: 100vh;
            font-family: var(--font);
            font-size: 15px;
            line-height: 1.45;
            background:
              radial-gradient(1200px 480px at 8% -10%, rgba(61, 184, 197, 0.07), transparent 55%),
              linear-gradient(180deg, #0c131b 0%, var(--bg) 40%, #080d12 100%);
            color: var(--fg);
          }
          a { color: var(--accent); text-decoration: none; }
          a:hover { text-decoration: underline; text-underline-offset: 3px; }
          :focus-visible {
            outline: 2px solid var(--focus);
            outline-offset: 2px;
          }
          .shell-header {
            position: sticky;
            top: 0;
            z-index: 20;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 0.75rem 1.25rem;
            padding: 0.85rem 1.25rem;
            background: color-mix(in srgb, var(--bg-elevated) 92%, transparent);
            border-bottom: 1px solid var(--border);
            backdrop-filter: blur(10px);
          }
          .brand {
            font-family: var(--mono);
            font-weight: 500;
            font-size: 1.05rem;
            letter-spacing: 0.06em;
            color: var(--fg);
            text-decoration: none;
          }
          .brand:hover { color: var(--accent); text-decoration: none; }
          .brand span { color: var(--accent); }
          nav.primary {
            display: flex;
            flex-wrap: wrap;
            gap: 0.15rem;
            flex: 1;
          }
          nav.primary a {
            color: var(--muted);
            text-decoration: none;
            padding: 0.35rem 0.65rem;
            border-radius: var(--radius);
            font-size: 0.9rem;
            font-weight: 500;
          }
          nav.primary a:hover {
            color: var(--fg);
            background: var(--surface);
            text-decoration: none;
          }
          nav.primary a[aria-current="page"] {
            color: var(--fg);
            background: var(--accent-dim);
            box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 35%, transparent);
          }
          main {
            padding: 1.5rem 1.25rem 3rem;
            max-width: 1120px;
            margin: 0 auto;
          }
          h1 {
            margin: 0 0 0.35rem;
            font-size: 1.45rem;
            font-weight: 600;
            letter-spacing: -0.02em;
            line-height: 1.25;
          }
          h2 {
            margin: 0 0 0.75rem;
            font-size: 1.05rem;
            font-weight: 600;
            letter-spacing: -0.01em;
          }
          .lede {
            margin: 0 0 1.25rem;
            color: var(--muted);
            max-width: 62ch;
          }
          .panel {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: var(--radius);
            padding: 1.1rem 1.15rem 1.2rem;
            margin-bottom: 1rem;
          }
          .panel + .panel { margin-top: 0; }
          .metrics {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.75rem;
            margin: 1rem 0 0;
          }
          @media (max-width: 640px) {
            .metrics { grid-template-columns: 1fr; }
          }
          .metric {
            background: var(--surface-2);
            border: 1px solid var(--border);
            border-radius: var(--radius);
            padding: 0.75rem 0.85rem;
          }
          .metric .label {
            display: block;
            font-size: 0.75rem;
            font-weight: 500;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            color: var(--muted);
            margin-bottom: 0.25rem;
          }
          .metric .value {
            font-family: var(--mono);
            font-size: 1.55rem;
            font-weight: 500;
            font-variant-numeric: tabular-nums;
            letter-spacing: -0.02em;
          }
          .table-wrap { overflow-x: auto; margin: 0 -0.15rem; }
          table {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.9rem;
          }
          th, td {
            text-align: left;
            padding: 0.55rem 0.5rem;
            border-bottom: 1px solid var(--border);
            vertical-align: top;
          }
          th {
            color: var(--muted);
            font-weight: 500;
            font-size: 0.75rem;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            white-space: nowrap;
          }
          td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
          td.mono, .mono {
            font-family: var(--mono);
            font-size: 0.84rem;
            font-variant-numeric: tabular-nums;
          }
          td.detail {
            max-width: 28rem;
            font-family: var(--mono);
            font-size: 0.78rem;
            color: var(--muted);
            word-break: break-word;
          }
          tbody tr:hover td { background: color-mix(in srgb, var(--accent) 4%, transparent); }
          .muted { color: var(--muted); }
          .ok { color: var(--ok); }
          .bad { color: var(--bad); }
          .warn { color: var(--warn); }
          .empty {
            margin: 0.5rem 0 0;
            padding: 0.85rem 0.95rem;
            border: 1px dashed var(--border-strong);
            border-radius: var(--radius);
            color: var(--muted);
            font-size: 0.9rem;
          }
          .alert {
            margin: 0.85rem 0 0;
            padding: 0.75rem 0.9rem;
            border-radius: var(--radius);
            border: 1px solid color-mix(in srgb, var(--bad) 45%, var(--border));
            background: color-mix(in srgb, var(--bad) 12%, var(--surface));
            color: var(--fg);
            font-size: 0.9rem;
          }
          .status {
            display: inline-block;
            font-family: var(--mono);
            font-size: 0.78rem;
            font-weight: 500;
            padding: 0.12rem 0.45rem;
            border-radius: 999px;
            border: 1px solid var(--border);
          }
          .status.ok {
            color: var(--ok);
            border-color: color-mix(in srgb, var(--ok) 40%, var(--border));
            background: color-mix(in srgb, var(--ok) 12%, transparent);
          }
          .status.bad {
            color: var(--bad);
            border-color: color-mix(in srgb, var(--bad) 40%, var(--border));
            background: color-mix(in srgb, var(--bad) 12%, transparent);
          }
          form {
            display: grid;
            gap: 0.75rem;
            max-width: 420px;
          }
          label {
            display: grid;
            gap: 0.3rem;
            font-size: 0.85rem;
            font-weight: 500;
            color: var(--muted);
          }
          input, select, button, textarea {
            font: inherit;
            padding: 0.55rem 0.65rem;
            border-radius: var(--radius);
            border: 1px solid var(--border-strong);
            background: var(--bg-elevated);
            color: var(--fg);
          }
          input:focus-visible, select:focus-visible, textarea:focus-visible {
            border-color: var(--accent);
            outline: none;
            box-shadow: 0 0 0 3px var(--accent-dim);
          }
          button {
            background: var(--accent);
            color: #041018;
            border: none;
            font-weight: 600;
            cursor: pointer;
            margin-top: 0.25rem;
          }
          button:hover { filter: brightness(1.06); }
          button:active { filter: brightness(0.96); }
        `}</style>
      </head>
      <body>
        <header class="shell-header">
          <a class="brand" href="/">
            Fathom<span>.</span>
          </a>
          <nav class="primary" aria-label="Primary">
            {NAV.map((item) => {
              const current =
                item.href === "/"
                  ? path === "/"
                  : path === item.href || path.startsWith(`${item.href}/`);
              return (
                <a href={item.href} aria-current={current ? "page" : undefined}>
                  {item.label}
                </a>
              );
            })}
          </nav>
        </header>
        <main>{props.children}</main>
      </body>
    </html>
  );
}
