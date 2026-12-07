export function verifyTelegramSecret(
  headerValue: string | undefined,
  expected: string | undefined,
): boolean {
  if (!expected) return false;
  if (!headerValue) return false;
  return headerValue === expected;
}

export function parseCallbackData(
  data: string,
): { action: "take" | "skip"; decisionId: number } | null {
  const [action, id] = data.split(":");
  if ((action !== "take" && action !== "skip") || !id) return null;
  const decisionId = Number(id);
  if (!Number.isFinite(decisionId)) return null;
  return { action, decisionId };
}
