import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import type { Env } from "./env";

/**
 * Supabase blocks `sb_secret_*` when User-Agent looks like a browser.
 * Cloudflare Workers / undici often send Mozilla; force a server UA.
 */
function workerFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers);
  headers.set("User-Agent", "fathom-worker/0.1");
  return fetch(input, { ...init, headers });
}

export function supabase(env: Env): SupabaseClient {
  const url = (env.SUPABASE_URL || "").trim().replace(/\/$/, "");
  const key = (env.SUPABASE_SERVICE_ROLE_KEY || "").trim();
  return createClient(url, key, {
    auth: { persistSession: false, autoRefreshToken: false, detectSessionInUrl: false },
    global: {
      fetch: workerFetch,
      headers: { "X-Client-Info": "fathom-worker/0.1" },
    },
  });
}
