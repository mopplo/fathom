import { test } from "node:test";
import assert from "node:assert/strict";
import {
  clearOverviewCache,
  isCachedRead,
  overviewCacheKey,
  readOverviewCache,
  writeOverviewCache,
} from "./overviewCache.ts";

test("overview cache expires and can be invalidated", async () => {
  const key = overviewCacheKey("https://example.com/api/overview?x=1");
  assert.equal(key, overviewCacheKey("https://example.com/api/overview"));
  await writeOverviewCache(key, '{"ok":true}', 1000);
  assert.equal((await readOverviewCache(key, 2000))?.body, '{"ok":true}');
  assert.equal(await readOverviewCache(key, 302000), null);
  await writeOverviewCache(key, '{"ok":true}', 400000);
  await clearOverviewCache("https://example.com/api/controls");
  assert.equal(await readOverviewCache(key, 400001), null);
});

test("dashboard reads are cached and other requests are not", () => {
  assert.equal(isCachedRead("https://example.com/api/board"), true);
  assert.equal(isCachedRead("https://example.com/api/orders?limit=50"), false);
  assert.notEqual(
    overviewCacheKey("https://example.com/api/equity?strategy=a"),
    overviewCacheKey("https://example.com/api/equity?strategy=b"),
  );
});
