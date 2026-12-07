import type { Child } from "hono/jsx";

export function Layout(props: { title: string; children: Child }) {
  return (
    <html lang="en">
      <head>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>{props.title}</title>
        <style>{`
          :root { color-scheme: light dark; --bg:#0f1419; --fg:#e7ecf1; --muted:#8b9aab; --card:#1a222c; --accent:#6db3f2; --ok:#3dd68c; --bad:#f07178; }
          body { margin:0; font-family: ui-sans-serif, system-ui, sans-serif; background:var(--bg); color:var(--fg); }
          a { color:var(--accent); text-decoration:none; }
          header { padding:1rem 1.25rem; border-bottom:1px solid #243040; display:flex; gap:1rem; align-items:center; flex-wrap:wrap; }
          header strong { letter-spacing:0.04em; }
          main { padding:1.25rem; max-width:1100px; margin:0 auto; }
          table { width:100%; border-collapse:collapse; font-size:0.92rem; }
          th, td { text-align:left; padding:0.55rem 0.4rem; border-bottom:1px solid #243040; vertical-align:top; }
          th { color:var(--muted); font-weight:600; }
          .card { background:var(--card); border-radius:10px; padding:1rem; margin-bottom:1rem; }
          .muted { color:var(--muted); }
          .ok { color:var(--ok); }
          .bad { color:var(--bad); }
          form { display:grid; gap:0.6rem; max-width:420px; }
          input, select, button, textarea { font:inherit; padding:0.5rem 0.6rem; border-radius:8px; border:1px solid #314255; background:#121820; color:var(--fg); }
          button { background:var(--accent); color:#041018; border:none; font-weight:600; cursor:pointer; }
        `}</style>
      </head>
      <body>
        <header>
          <strong>Fathom</strong>
          <a href="/">Overview</a>
          <a href="/candidates">Candidates</a>
          <a href="/journal">Journal</a>
          <a href="/paper">Paper</a>
          <a href="/calibration">Calibration</a>
          <a href="/llm">LLM spend</a>
          <a href="/fills/new">Log fill</a>
        </header>
        <main>{props.children}</main>
      </body>
    </html>
  );
}
