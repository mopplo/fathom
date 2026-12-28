import type { OpenPositionRow } from "../../api";

export function MarkTime({ position }: { position: OpenPositionRow }) {
  if (position.lane !== "PRED" || position.mark_stale === undefined) return null;
  const at = position.mark_at;
  return (
    <div class={`meta ${position.mark_stale ? "tone-warn" : ""}`}>
      {at
        ? `${position.mark_stale ? "stale price" : "price"} · ${at.replace("T", " ").slice(5, 16)} UTC`
        : "stale price · using entry cost"}
    </div>
  );
}
