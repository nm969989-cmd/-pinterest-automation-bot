// Cloudflare Pages Function: privacy-friendly edge event relay (/api/event -> Render site_events)
// Zero cookies, zero raw IP stored — only a daily rotating SHA-256 12-char hash prefix + country code.

const RENDER_EVENT_URL = "https://pinterest-automation-bot.onrender.com/api/site_event";
const ALLOWED_EVENTS = new Set(["pageview", "search", "zero_search", "buy_click", "oos_report"]);
const BOT_UA_RE = /bot|crawler|spider|slurp|headless|lighthouse|bingpreview|facebookexternalhit|twitterbot|whatsapp|telegrambot|uptimerobot/i;

async function makeVisitorKey(ip) {
  const day = new Date().toISOString().slice(0, 10);
  const raw = `${day}|${ip || "anon"}|animanoizing-edge`;
  try {
    const buf = new TextEncoder().encode(raw);
    const hash = await crypto.subtle.digest("SHA-256", buf);
    const hex = Array.from(new Uint8Array(hash))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
    return hex.slice(0, 12);
  } catch (_) {
    return "";
  }
}

const MAX_PAYLOAD_BYTES = 4096;

export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: {
      "Allow": "POST, OPTIONS",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    },
  });
}

export async function onRequestPost(context) {
  const headers = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
  };
  const clRaw = context.request.headers.get("Content-Length");
  if (clRaw !== null) {
    const cl = parseInt(clRaw, 10);
    if (!Number.isFinite(cl) || cl < 0 || cl > MAX_PAYLOAD_BYTES) {
      return new Response(null, { status: 413, headers });
    }
  }
  let rawText = "";
  try {
    rawText = await context.request.text();
  } catch (_) {
    return new Response(null, { status: 204, headers });
  }
  if (!rawText || new TextEncoder().encode(rawText).length > MAX_PAYLOAD_BYTES) {
    return new Response(null, { status: rawText ? 413 : 204, headers });
  }
  let body = null;
  try {
    body = JSON.parse(rawText);
  } catch (_) {
    return new Response(null, { status: 204, headers });
  }

  const ua = context.request.headers.get("User-Agent") || "";
  if (BOT_UA_RE.test(ua)) {
    return new Response(null, { status: 204, headers });
  }
  const eventType = String((body && body.event_type) || "").trim().toLowerCase();
  if (!ALLOWED_EVENTS.has(eventType)) {
    return new Response(null, { status: 204, headers });
  }

  const path = String((body && body.path) || "/").slice(0, 160);
  const query = String((body && body.query) || "").trim().slice(0, 80);
  const code = String((body && body.code) || "").trim().slice(0, 64);
  const country = String((context.request.cf && context.request.cf.country) || "").slice(0, 8);
  const ip = context.request.headers.get("CF-Connecting-IP") || "";
  const visitorKey = await makeVisitorKey(ip);

  const forward = fetch(RENDER_EVENT_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      event_type: eventType,
      path,
      query,
      code,
      country,
      visitor_key: visitorKey,
    }),
  }).catch(() => {});

  if (typeof context.waitUntil === "function") {
    context.waitUntil(forward);
  }

  return new Response(null, { status: 204, headers });
}

export async function onRequest() {
  return new Response(null, {
    status: 405,
    headers: {
      "Allow": "POST, OPTIONS",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
