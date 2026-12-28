import { test } from "node:test";
import assert from "node:assert/strict";
import {
  clearOverviewCache,
  overviewCacheKey,
  readOverviewCache,
  writeOverviewCache,
} from "./overviewCache.ts";

test("overview cache expires and can be invalidated", async () => {
  const key = overviewCacheKey("https://example.com/api/overview?x=1");
  assert.equal(key, overviewCacheKey("https://example.com/api/overview"));
  await writeOverviewCache(key, '{"ok":true}', 1000);
  assert.equal((await readOverviewCache(key, 2000))?.body, '{"ok":true}');
  assert.equal(await readOverviewCache(key, 16000), null);
  await writeOverviewCache(key, '{"ok":true}', 20000);
  await clearOverviewCache(key);
  assert.equal(await readOverviewCache(key, 20001), null);
});
