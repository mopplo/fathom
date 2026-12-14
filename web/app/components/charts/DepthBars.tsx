export function DepthBars({
  bids,
  asks,
}: {
  bids: [number, number][];
  asks: [number, number][];
}) {
  const maxSize = Math.max(1, ...bids.map((b) => b[1]), ...asks.map((a) => a[1]));
  return (
    <div class="depth">
      <div class="depth-col">
        <div class="section-h">BIDS</div>
        {bids.length === 0 ? (
          <div class="muted">—</div>
        ) : (
          bids.map(([p, s]) => (
            <div key={`b-${p}`} class="depth-row">
              <span class="ok num">{p.toFixed(4)}</span>
              <span class="bar-wrap">
                <span class="bar ok-bar" style={{ width: `${(s / maxSize) * 100}%` }} />
              </span>
              <span class="num muted">{s.toFixed(2)}</span>
            </div>
          ))
        )}
      </div>
      <div class="depth-col">
        <div class="section-h">ASKS</div>
        {asks.length === 0 ? (
          <div class="muted">—</div>
        ) : (
          asks.map(([p, s]) => (
            <div key={`a-${p}`} class="depth-row">
              <span class="bad num">{p.toFixed(4)}</span>
              <span class="bar-wrap">
                <span class="bar bad-bar" style={{ width: `${(s / maxSize) * 100}%` }} />
              </span>
              <span class="num muted">{s.toFixed(2)}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
