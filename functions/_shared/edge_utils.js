// Cloudflare Pages Functions shared utilities (ES module)
// Centralizes event allowlists, redirect validation, privacy-safe visitor hashing,
// partner alias circuit-breaker lookups (env.DEAL_ROUTES), and async D1 logging (env.EVENTS_DB).

export const ALLOWED_EVENTS = new Set([
  "pageview",
  "search",
  "zero_search",
  "buy_click",
  "oos_report",
  "page_not_found",
  "redirect_click",
]);

export const BOT_UA_RE = /bot|crawler|spider|slurp|headless|lighthouse|bingpreview|facebookexternalhit|twitterbot|whatsapp|telegrambot|uptimerobot|curl|wget|python|go-http-client|axios|node-fetch|okhttp|pingdom|statuscake/i;
export const ALLOWED_SRC_RE = /^[a-z]{2,8}$/;

export const ALLOWED_REDIRECT_HOSTS = new Set([
  "amazon.in",
  "www.amazon.in",
  "amazon.com",
  "www.amazon.com",
  "fktr.in",
  "flipkart.com",
  "www.flipkart.com",
  "grbcsh.in",
  "ajio.com",
  "www.ajio.com",
  "myntra.com",
  "www.myntra.com",
  "bewakoof.com",
  "www.bewakoof.com",
  "thesouledstore.com",
  "www.thesouledstore.com",
  "displate.com",
  "animanoizing.pages.dev",
]);

export const PARTNER_ALIASES = {
  flipkart: ["flipkart", "earnkaro"],
  earnkaro: ["earnkaro", "flipkart"],
  ajio: ["ajio", "grabcash"],
  grabcash: ["grabcash", "ajio"],
};

export function sanitizeMerchant(raw) {
  return String(raw || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, "")
    .slice(0, 32);
}

export function inferMerchantFromHost(hostname) {
  const h = String(hostname || "").toLowerCase();
  if (h === "amazon.in" || h.endsWith(".amazon.in")) return "amazon_in";
  if (h === "amazon.com" || h.endsWith(".amazon.com")) return "amazon_us";
  if (h === "fktr.in" || h === "flipkart.com" || h.endsWith(".flipkart.com")) return "flipkart";
  if (h === "grbcsh.in" || h === "ajio.com" || h.endsWith(".ajio.com")) return "grabcash";
  if (h === "displate.com" || h.endsWith(".displate.com")) return "displate";
  return "";
}

export function validateRedirectUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.length > 2048) return null;
  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch (_) {
    return null;
  }
  if (parsed.protocol !== "https:") return null;
  if (parsed.username || parsed.password) return null;
  if (parsed.port) return null;
  const host = parsed.hostname.toLowerCase();
  if (!host) return null;
  for (const allowed of ALLOWED_REDIRECT_HOSTS) {
    if (host === allowed || host.endsWith("." + allowed)) {
      return parsed.toString();
    }
  }
  return null;
}

export async function makeVisitorKey(ip) {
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

export function scheduleD1Event(context, evt) {
  const db = context && context.env && context.env.EVENTS_DB;
  if (!db || typeof db.prepare !== "function") return;
  const eventType = String((evt && evt.event_type) || "").trim().toLowerCase();
  if (!ALLOWED_EVENTS.has(eventType)) return;

  const task = (async () => {
    try {
      const reqHeaders = (context.request && context.request.headers) || null;
      const ip = reqHeaders ? reqHeaders.get("CF-Connecting-IP") || "" : "";
      const visitorKey =
        evt && typeof evt.visitor_key === "string"
          ? evt.visitor_key.slice(0, 16)
          : await makeVisitorKey(ip);
      const ts = new Date().toISOString();
      await db
        .prepare(
          "INSERT INTO edge_events (ts, event_type, path, query, code, merchant, src, country, visitor_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        .bind(
          ts,
          eventType.slice(0, 32),
          String(evt.path || "").slice(0, 160),
          String(evt.query || "").slice(0, 80),
          String(evt.code || "").slice(0, 64),
          sanitizeMerchant(evt.merchant),
          String(evt.src || "cf").slice(0, 16),
          String(evt.country || "").slice(0, 8),
          visitorKey
        )
        .run();
    } catch (_) {
      // Non-fatal: never block or break edge redirects or event relays
    }
  })();

  if (typeof context.waitUntil === "function") {
    context.waitUntil(task);
  }
}

export async function isPartnerDisabled(env, partnerName) {
  const kv = env && env.DEAL_ROUTES;
  if (!kv || typeof kv.get !== "function") return false;
  const safeName = sanitizeMerchant(partnerName);
  if (!safeName) return false;
  const aliases = Object.prototype.hasOwnProperty.call(PARTNER_ALIASES, safeName)
    ? PARTNER_ALIASES[safeName]
    : [safeName];
  for (const alias of aliases) {
    try {
      const raw = await kv.get("__partner:" + alias);
      if (!raw || typeof raw !== "string") continue;
      const trimmed = raw.trim().toLowerCase();
      if (!trimmed) continue;
      if (trimmed === "disabled" || trimmed === '"disabled"') return true;
      if (trimmed.startsWith("{")) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object" && parsed.enabled === false) {
          return true;
        }
      }
    } catch (_) {
      // Non-fatal: continue checking remaining alias keys
    }
  }
  return false;
}

export function resolveGeoRegion(country) {
  const cc = String(country || "").trim().toUpperCase();
  if (cc === "IN") return "in";
  if (cc === "US") return "us";
  return "intl";
}

export function pickEdgeVariant(code, visitorKey, variants = ["a", "b"]) {
  const list = Array.isArray(variants) && variants.length > 0 ? variants : ["a"];
  const seed = `${String(code || "")}|${String(visitorKey || "anon")}`;
  // Fast deterministic FNV-1a 32-bit hash (cookieless, zero PII, zero crypto overhead)
  let h = 0x811c9dc5;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return list[(h >>> 0) % list.length];
}

export function formatVariantQuery(reqQuery, variant) {
  const cleanVar = String(variant || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, "").slice(0, 8);
  const q = String(reqQuery || "").trim();
  if (!cleanVar) return q.slice(0, 80);
  if (/(?:^|[?&])v=/.test(q)) return q.slice(0, 80);
  const suffix = (q ? (q.startsWith("?") ? "&" : "?") : "?") + "v=" + cleanVar;
  const maxBase = Math.max(0, 80 - suffix.length);
  return `${q.slice(0, maxBase)}${suffix}`;
}
