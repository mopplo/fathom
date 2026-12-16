export function EmptyState({ title, reason }: { title: string; reason?: string }) {
  return (
    <div class="placeholder empty-state">
      <div>{title}</div>
      {reason ? (
        <div class="muted" style={{ marginTop: "0.5rem", maxWidth: "36rem" }}>
          {reason}
        </div>
      ) : null}
    </div>
  );
}
