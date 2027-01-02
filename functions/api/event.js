// Cloudflare Pages Function: privacy-friendly edge event relay (/api/event -> Render site_events)
// D1 (env.EVENTS_DB) async buffer via shared helpers so events survive Render cold starts.
// Accepts page_not_found & redirect_click (matching catalog_policy.ALLOWED_SITE_EVENT_TYPES).
// Zero cookies, zero raw IP stored — only a daily rotating SHA-256 12-char hash prefix + country code.

import {
  ALLOWED_EVENTS,
  ALLOWED_SRC_RE,
  BOT_UA_RE,
  makeVisitorKey,
  sanitizeMerchant,
  scheduleD1Event,
} from "../_shared/edge_utils.js";

const RENDER_EVENT_URL = "https://pinterest-automation-bot.onrender.com/api/site_event";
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
    const bodyStream = context.request.body;
    if (bodyStream && typeof bodyStream.getReader === "function") {
      const reader = bodyStream.getReader();
      const chunks = [];
      let totalBytes = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunkLen = value ? value.byteLength || value.length || 0 : 0;
        totalBytes += chunkLen;
        if (totalBytes > MAX_PAYLOAD_BYTES) {
          try { await reader.cancel(); } catch (_) {}
          return new Response(null, { status: 413, headers });
        }
        if (value) chunks.push(value);
      }
      const merged = new Uint8Array(totalBytes);
      let offset = 0;
      for (const c of chunks) {
        merged.set(c, offset);
        offset += c.byteLength || c.length || 0;
      }
      rawText = new TextDecoder().decode(merged);
    } else {
      rawText = await context.request.text();
    }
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
  if (!ua.trim() || BOT_UA_RE.test(ua)) {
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

  // Durable D1 buffer via shared helper (env.EVENTS_DB)
  const merchant = sanitizeMerchant(body && body.merchant);
  const rawSrc = String((body && body.src) || "").trim().toLowerCase();
  const src = ALLOWED_SRC_RE.test(rawSrc) ? rawSrc : "web";
  scheduleD1Event(context, {
    event_type: eventType,
    path,
    query,
    code,
    merchant,
    src,
    country,
    visitor_key: visitorKey,
  });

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
