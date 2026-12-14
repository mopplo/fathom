import assert from "node:assert/strict";
import test from "node:test";
import { parseCallbackData, parseExecTextCommand, verifyTelegramSecret } from "./telegram.ts";

test("verifyTelegramSecret accepts matching secret", () => {
  assert.equal(verifyTelegramSecret("abc", "abc"), true);
  assert.equal(verifyTelegramSecret("abc", "xyz"), false);
  assert.equal(verifyTelegramSecret(undefined, "abc"), false);
});

test("parseCallbackData", () => {
  assert.deepEqual(parseCallbackData("take:12"), { action: "take", decisionId: 12 });
  assert.deepEqual(parseCallbackData("skip:3"), { action: "skip", decisionId: 3 });
  assert.equal(parseCallbackData("nope"), null);
});

test("parseExecTextCommand", () => {
  assert.deepEqual(parseExecTextCommand("/status"), { type: "status" });
  assert.deepEqual(parseExecTextCommand("/kill"), { type: "kill" });
  assert.deepEqual(parseExecTextCommand("/pause cex_ma_paper"), {
    type: "pause",
    strategy: "cex_ma_paper",
  });
  assert.deepEqual(parseExecTextCommand("/resume@MyBot cex_ma_paper"), {
    type: "resume",
    strategy: "cex_ma_paper",
  });
  assert.equal(parseExecTextCommand("/help"), null);
  assert.equal(parseExecTextCommand(undefined), null);
});
