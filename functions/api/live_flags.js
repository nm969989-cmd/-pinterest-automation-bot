// Cloudflare Pages Function: Edge-cached proxy for Render GET /api/live_flags.
// Shields Render free tier from visitor traffic spikes and cold starts using
// caches.default (120s TTL + 60s stale-while-revalidate).
// Never caches non-200 responses, errors, or timeouts. Zero cookies / zero PII.

const RENDER_LIVE_FLAGS_URL = "https://pinterest-automation-bot.onrender.com/api/live_flags";
const CACHE_TTL_SEC = 120;
const STALE_WHILE_REVALIDATE_SEC = 60;
const FETCH_TIMEOUT_MS = 4500;

function fallbackPayload() {
  return {
    ok: false,
    fallback: true,
    auto_freeze: false,
    amazon_price_tracking_approved: false,
    bundle_drops: [],
    coupons: {},
    disabled_partners: [],
    low30d_codes: [],
    price_gaps: [],
    restock_codes: [],
    sparklines: {},
    spotlight_code: null,
    store_winners: {},
    watch_bot_username: "",
  };
}

function buildJsonResponse(bodyText, status, cacheState, extraHeaders) {
  const headers = new Headers(extraHeaders || {});
  headers.set("Content-Type", "application/json; charset=utf-8");
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("X-Pages-Cache", cacheState);
  return new Response(bodyText, { status, headers });
}

export async function onRequestGet(context) {
  const reqUrl = new URL(context.request.url);
  // Normalize cache key to bare /api/live_flags so tracking query params never fragment cache
  const cacheKeyUrl = new URL("/api/live_flags", reqUrl.origin).toString();
  const cacheKey = new Request(cacheKeyUrl, { method: "GET" });
  const cache = typeof caches !== "undefined" && caches.default ? caches.default : null;

  if (cache) {
    try {
      const hit = await cache.match(cacheKey);
      if (hit) {
        const hitHeaders = new Headers(hit.headers);
        hitHeaders.set("X-Pages-Cache", "HIT");
        return new Response(hit.body, { status: hit.status, headers: hitHeaders });
      }
    } catch (_) {
      // Fall through to origin fetch on cache lookup error
    }
  }

  let controller = null;
  let timer = null;
  try {
    controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    if (controller) {
      timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    }
    const upstream = await fetch(RENDER_LIVE_FLAGS_URL, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller ? controller.signal : undefined,
    });

    if (upstream && upstream.status === 200) {
      const rawText = await upstream.text();
      let parsed = null;
      try {
        parsed = JSON.parse(rawText);
      } catch (_) {
        parsed = null;
      }
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed) && parsed.ok !== false) {
        const response = buildJsonResponse(rawText, 200, "MISS", {
          "Cache-Control": `public, max-age=${CACHE_TTL_SEC}, stale-while-revalidate=${STALE_WHILE_REVALIDATE_SEC}`,
        });
        if (cache) {
          const putTask = cache.put(cacheKey, response.clone()).catch(() => {});
          if (typeof context.waitUntil === "function") {
            context.waitUntil(putTask);
          }
        }
        return response;
      }
    }
  } catch (_) {
    // Non-fatal: fall through to safe fallback
  } finally {
    if (timer) clearTimeout(timer);
  }

  // Safe non-cached fallback so the browser never logs 5xx console errors during Render cold start
  return buildJsonResponse(JSON.stringify(fallbackPayload()), 200, "FALLBACK", {
    "Cache-Control": "no-store",
  });
}
