// Cloudflare Pages Function: edge-cached dynamic OG share card (zero-dep SVG, 1200x630)
// Keeps zero npm/WASM build dependency on Git-connected Cloudflare Pages.
// Strictly escapes all text and accepts only verified numeric INR prices (omits when missing).

const CACHE_TTL_SEC = 3600;
const PRICE_RE = /^[0-9]{2,6}(?:\.[0-9]{1,2})?$/;

function escapeXml(raw) {
  return String(raw || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function cleanText(raw, maxLen, fallback = "") {
  const s = String(raw || "").replace(/[\u0000-\u001F\u007F]/g, " ").replace(/\s+/g, " ").trim();
  if (!s) return fallback;
  return s.length > maxLen ? s.slice(0, maxLen - 1).trimEnd() + "…" : s;
}

function wrapTitle(title, maxCharsPerLine = 34, maxLines = 2) {
  const words = title.split(" ").filter(Boolean);
  const lines = [];
  let cur = "";
  let truncated = false;
  for (let i = 0; i < words.length; i++) {
    const w = words[i];
    const next = cur ? `${cur} ${w}` : w;
    if (next.length <= maxCharsPerLine || !cur) {
      cur = next;
    } else if (lines.length < maxLines - 1) {
      lines.push(cur);
      cur = w;
    } else {
      truncated = true;
      break;
    }
  }
  if (cur) {
    const safeCur = cur.length > maxCharsPerLine ? `${cur.slice(0, Math.max(1, maxCharsPerLine - 1)).trimEnd()}…` : cur;
    lines.push(truncated ? `${safeCur.replace(/…$/, "").slice(0, Math.max(1, maxCharsPerLine - 1)).trimEnd()}…` : safeCur);
  }
  return lines;
}

function renderCardSvg({ title, series, category, price }) {
  const lines = wrapTitle(title, 34, 2);
  const titleSvg = lines
    .map(
      (line, idx) =>
        `<text x="80" y="${265 + idx * 72}" fill="#f5f5ff" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="56" font-weight="800" letter-spacing="-1">${escapeXml(line)}</text>`
    )
    .join("");
  const rawBadge = [series, category].filter(Boolean).join(" · ") || "CURATED ANIME FINDS";
  const badgeText = cleanText(rawBadge, 36, "CURATED ANIME FINDS");
  const priceBlock = price
    ? `<rect x="80" y="455" rx="14" width="240" height="72" fill="#7c5cff"/><text x="200" y="502" text-anchor="middle" fill="#ffffff" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="36" font-weight="800">&#8377;${escapeXml(price)}</text>`
    : `<rect x="80" y="455" rx="14" width="280" height="72" fill="#1e1c30" stroke="#7c5cff" stroke-width="2"/><text x="220" y="500" text-anchor="middle" fill="#d8d4ff" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="26" font-weight="700">VIEW LIVE DEALS</text>`;

  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-label="${escapeXml(title)}">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0d0c16"/>
      <stop offset="100%" stop-color="#19152b"/>
    </linearGradient>
    <radialGradient id="glow" cx="82%" cy="18%" r="55%">
      <stop offset="0%" stop-color="#7c5cff" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="#7c5cff" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect width="1200" height="630" fill="url(#bg)"/>
  <rect width="1200" height="630" fill="url(#glow)"/>
  <rect x="40" y="40" width="1120" height="550" rx="28" fill="none" stroke="#2c2748" stroke-width="2"/>
  <rect x="80" y="96" rx="999" width="${Math.min(540, Math.max(200, badgeText.length * 13 + 52))}" height="44" fill="#211d38" stroke="#7c5cff" stroke-opacity="0.6" stroke-width="1.5"/>
  <text x="108" y="125" fill="#c7bcff" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="20" font-weight="700" letter-spacing="1.2">${escapeXml(badgeText.toUpperCase())}</text>
  ${titleSvg}
  ${priceBlock}
  <text x="1120" y="502" text-anchor="end" fill="#9a95b8" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="24" font-weight="700">animanoizing.pages.dev</text>
</svg>`;
}

export async function onRequestGet(context) {
  const reqUrl = new URL(context.request.url);
  const title = cleanText(reqUrl.searchParams.get("title"), 80, "Animanoizing — Anime Merch Deals");
  const series = cleanText(reqUrl.searchParams.get("series"), 36, "");
  const category = cleanText(reqUrl.searchParams.get("cat"), 24, "");
  const rawPrice = String(reqUrl.searchParams.get("price") || "").replace(/,/g, "").trim();
  const price = PRICE_RE.test(rawPrice) ? rawPrice : "";

  const cache = typeof caches !== "undefined" ? caches.default : null;
  const cacheKeyUrl = new URL(reqUrl.origin + "/api/og");
  cacheKeyUrl.searchParams.set("title", title);
  if (series) cacheKeyUrl.searchParams.set("series", series);
  if (category) cacheKeyUrl.searchParams.set("cat", category);
  if (price) cacheKeyUrl.searchParams.set("price", price);
  const cacheKey = new Request(cacheKeyUrl.toString(), { method: "GET" });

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

  const svg = renderCardSvg({ title, series, category, price });
  const response = new Response(svg, {
    status: 200,
    headers: {
      "Content-Type": "image/svg+xml; charset=utf-8",
      "Content-Security-Policy": "default-src 'none'; sandbox",
      "Cache-Control": `public, max-age=${CACHE_TTL_SEC}, stale-while-revalidate=86400`,
      "X-Content-Type-Options": "nosniff",
      "X-Pages-Cache": "MISS",
    },
  });

  if (cache && typeof context.waitUntil === "function") {
    context.waitUntil(cache.put(cacheKey, response.clone()).catch(() => {}));
  }
  return response;
}
