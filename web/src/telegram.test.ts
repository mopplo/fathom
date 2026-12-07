import test from "node:test";
import assert from "node:assert/strict";
import { parseCallbackData, verifyTelegramSecret } from "./telegram.ts";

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
