// Cloudflare Pages Function: edge-cached read-only aggregate public stats (zero cookies, zero PII)
// Proxies aggregate non-PII counters from Render /api/platform_status with 300s edge cache + 600s SWR.

const RENDER_STATUS_URL = "https://pinterest-automation-bot.onrender.com/api/platform_status";
const CACHE_TTL_SEC = 300;
const STALE_SEC = 600;

export async function onRequestGet(context) {
  const reqUrl = new URL(context.request.url);
  const cache = typeof caches !== "undefined" ? caches.default : null;
  const cacheKey = new Request(reqUrl.origin + "/api/public-stats", { method: "GET" });

  if (cache) {
    try {
      const hit = await cache.match(cacheKey);
      if (hit) {
        const res = new Response(hit.body, hit);
        res.headers.set("X-Pages-Cache", "HIT");
        return res;
      }
    } catch (_) {
      // Non-fatal cache read error
    }
  }

  const baseHeaders = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": `public, max-age=${CACHE_TTL_SEC}, stale-while-revalidate=${STALE_SEC}`,
    "X-Content-Type-Options": "nosniff",
    "X-Pages-Cache": "MISS",
  };

  let timer = null;
  try {
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    timer = controller ? setTimeout(() => controller.abort(), 5000) : null;
    const upstream = await fetch(RENDER_STATUS_URL, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller ? controller.signal : undefined,
    });

    if (!upstream.ok) {
      return new Response(
        JSON.stringify({ ok: false, deals_total: null, pending_oos_24h: null, checked_daily: true }),
        { status: 200, headers: { ...baseHeaders, "Cache-Control": "public, max-age=60" } }
      );
    }

    const data = await upstream.json();
    const rawDeals = data && typeof data === "object" ? Number(data.deals_total) : NaN;
    const rawOos =
      data && typeof data === "object" && data.monitoring_24h
        ? Number(data.monitoring_24h.oos_non_test_reports)
        : NaN;
    const payload = {
      ok: true,
      deals_total: Number.isFinite(rawDeals) && rawDeals >= 0 ? Math.round(rawDeals) : 0,
      pending_oos_24h: Number.isFinite(rawOos) && rawOos >= 0 ? Math.round(rawOos) : 0,
      checked_daily: true,
    };

    const response = new Response(JSON.stringify(payload), {
      status: 200,
      headers: baseHeaders,
    });

    if (cache && typeof context.waitUntil === "function") {
      context.waitUntil(cache.put(cacheKey, response.clone()).catch(() => {}));
    }
    return response;
  } catch (_) {
    return new Response(
      JSON.stringify({ ok: false, deals_total: null, pending_oos_24h: null, checked_daily: true }),
      { status: 200, headers: { ...baseHeaders, "Cache-Control": "public, max-age=60" } }
    );
  } finally {
    if (timer) clearTimeout(timer);
  }
}
