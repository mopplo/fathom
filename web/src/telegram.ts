export function verifyTelegramSecret(
  headerValue: string | undefined,
  expected: string | undefined,
): boolean {
  if (!expected) return false;
  if (!headerValue) return false;
  return headerValue === expected;
}

/** Allowlist chat IDs for control commands. Empty/missing CSV → deny all. */
export function isAllowedChat(
  chatId: number | undefined,
  allowedCsv: string | undefined,
): boolean {
  if (chatId === undefined || !allowedCsv) return false;
  return allowedCsv
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .includes(String(chatId));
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

export type ExecTextCommand =
  | { type: "status" }
  | { type: "kill" }
  | { type: "pause"; strategy: string }
  | { type: "resume"; strategy: string };

/** Parse Telegram bot text commands: /status /kill /pause <strategy> /resume <strategy> */
export function parseExecTextCommand(text: string | undefined): ExecTextCommand | null {
  if (!text) return null;
  const trimmed = text.trim();
  const body = trimmed.startsWith("/") ? trimmed.slice(1) : trimmed;
  const [cmd, arg] = body.split(/\s+/, 2);
  const name = (cmd || "").split("@")[0]?.toLowerCase();
  if (name === "status") return { type: "status" };
  if (name === "kill") return { type: "kill" };
  if (name === "pause" && arg) return { type: "pause", strategy: arg };
  if (name === "resume" && arg) return { type: "resume", strategy: arg };
  return null;
}
