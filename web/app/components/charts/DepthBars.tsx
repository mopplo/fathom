function withCumulative(levels: [number, number][]) {
  let run = 0;
  return levels.map(([price, size]) => {
    run += size;
    return { price, size, cumulative: run };
  });
}

export function DepthBars({
  bids,
  asks,
}: {
  bids: [number, number][];
  asks: [number, number][];
}) {
  const bidRows = withCumulative(bids);
  const askRows = withCumulative(asks);
  const maxCum = Math.max(
    1,
    ...bidRows.map((row) => row.cumulative),
    ...askRows.map((row) => row.cumulative),
  );
  return (
    <div class="depth">
      <div class="depth-col">
        <div class="section-h">BIDS</div>
        {bidRows.length === 0 ? (
          <div class="muted">—</div>
        ) : (
          bidRows.map((row) => (
            <div key={`b-${row.price}`} class="depth-row">
              <span class="ok num">{row.price.toFixed(4)}</span>
              <span class="bar-wrap">
                <span class="bar ok-bar" style={{ width: `${(row.cumulative / maxCum) * 100}%` }} />
              </span>
              <span class="num muted">{row.cumulative.toFixed(1)}</span>
            </div>
          ))
        )}
      </div>
      <div class="depth-col">
        <div class="section-h">ASKS</div>
        {askRows.length === 0 ? (
          <div class="muted">—</div>
        ) : (
          askRows.map((row) => (
            <div key={`a-${row.price}`} class="depth-row">
              <span class="bad num">{row.price.toFixed(4)}</span>
              <span class="bar-wrap">
                <span class="bar bad-bar" style={{ width: `${(row.cumulative / maxCum) * 100}%` }} />
              </span>
              <span class="num muted">{row.cumulative.toFixed(1)}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
