export const OVERVIEW_CACHE_MS = 15_000;

type Entry = { body: string; at: number };

const memory = new Map<string, Entry>();

function edgeCache(): Cache | null {
  try {
    const storage = (globalThis as unknown as { caches?: { default?: Cache } }).caches;
    return storage?.default ?? null;
  } catch {
    return null;
  }
}

export function overviewCacheKey(requestUrl: string): string {
  return new URL("/api/overview?__cache=v1", requestUrl).toString();
}

export async function readOverviewCache(
  key: string,
  now = Date.now(),
): Promise<Entry | null> {
  const local = memory.get(key);
  if (local && now - local.at >= 0 && now - local.at < OVERVIEW_CACHE_MS) return local;
  memory.delete(key);
  try {
    const cached = await edgeCache()?.match(key);
    if (cached) {
      const at = Number(cached.headers.get("X-Fathom-Cached-At"));
      if (Number.isFinite(at) && now - at >= 0 && now - at < OVERVIEW_CACHE_MS) {
        const entry = { body: await cached.text(), at };
        memory.set(key, entry);
        return entry;
      }
    }
  } catch {
    // The edge cache is optional; load fresh data when it is unavailable.
  }
  return null;
}

export async function writeOverviewCache(
  key: string,
  body: string,
  now = Date.now(),
): Promise<void> {
  memory.set(key, { body, at: now });
  try {
    await edgeCache()?.put(
      key,
      new Response(body, {
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "public, max-age=15",
          "X-Fathom-Cached-At": String(now),
        },
      }),
    );
  } catch {
    // Keep serving the in-memory copy.
  }
}

export async function clearOverviewCache(key: string): Promise<void> {
  memory.delete(key);
  try {
    await edgeCache()?.delete(key);
  } catch {
    // Entries expire after the short cache lifetime.
  }
}

export function overviewResponse(entry: Entry, hit: boolean): Response {
  return new Response(entry.body, {
    status: 200,
    headers: {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      "X-Fathom-Cache": hit ? "HIT" : "MISS",
    },
  });
}
