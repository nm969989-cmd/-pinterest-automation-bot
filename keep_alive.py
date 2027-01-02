import os
import time
import datetime
import threading
from flask import Flask, jsonify
from threading import Thread
import logging
from logger import get_logger

logger = get_logger(__name__)

# Disable noisy Flask access logs
logging.getLogger('werkzeug').setLevel(logging.ERROR)

app   = Flask(__name__)
_start_time = datetime.datetime.now(datetime.timezone.utc)

# Pass 47: Batched Render 5 GB/mo outbound bandwidth meter (flushes every 60s to quota_guard)
_BW_LOCK = threading.Lock()
_BW_PENDING_BYTES = 0
_BW_LAST_FLUSH_TS = 0.0


@app.after_request
def _track_render_outbound_bytes(response):
    global _BW_PENDING_BYTES, _BW_LAST_FLUSH_TS
    try:
        cl = response.calculate_content_length()
        if cl and cl > 0:
            now_ts = time.monotonic()
            flush_mb = 0.0
            with _BW_LOCK:
                _BW_PENDING_BYTES += int(cl)
                if (now_ts - _BW_LAST_FLUSH_TS) >= 60.0 and _BW_PENDING_BYTES > 0:
                    flush_mb = _BW_PENDING_BYTES / (1024.0 * 1024.0)
                    _BW_PENDING_BYTES = 0
                    _BW_LAST_FLUSH_TS = now_ts
            if flush_mb > 0.0:
                from quota_guard import record_usage
                record_usage("render", "bandwidth_mb", amount=flush_mb)
    except Exception:
        pass
    return response

_IP_CLICK_CACHE: dict[tuple[str, str], float] = {}
_IP_CLICK_LOCK = threading.Lock()


def _fallback_cfg_url(attr_name: str) -> str:
    """Read a merchant URL from config.<attr_name>, falling back to os.getenv."""
    try:
        import config as _cfg
        val = getattr(_cfg, attr_name, "")
        if val:
            return str(val).strip()
    except Exception:
        pass
    return os.getenv(attr_name, "").strip()


def _is_ip_rate_limited(ip: str, link_code: str, window_seconds: float = 60.0) -> bool:
    """Prevents same client IP from spamming click records and alerts within window_seconds."""
    if not ip:
        return False
    now = time.time()
    key = (ip, link_code)
    with _IP_CLICK_LOCK:
        last = _IP_CLICK_CACHE.get(key, 0.0)
        if (now - last) < window_seconds:
            return True
        _IP_CLICK_CACHE[key] = now
        if len(_IP_CLICK_CACHE) > 5000:
            cutoff = now - window_seconds
            to_del = [k for k, ts in _IP_CLICK_CACHE.items() if ts < cutoff]
            for k in to_del:
                _IP_CLICK_CACHE.pop(k, None)
    return False

@app.route('/')
def home():
    import html as _html
    from flask import request
    uptime = datetime.datetime.now(datetime.timezone.utc) - _start_time
    h = int(uptime.total_seconds() // 3600)
    m = int((uptime.total_seconds() % 3600) // 60)
    verify_token = ""
    try:
        from runtime_config import get_effective_domain_verify
        verify_token = get_effective_domain_verify()
    except Exception as e:
        logger.debug(f"[KeepAlive] get_effective_domain_verify failed: {e}")
    accept = (request.headers.get("Accept") or "").lower()
    if "application/json" not in accept:
        p_meta = ""
        if verify_token:
            safe_tok = _html.escape(verify_token, quote=True)
            p_meta = f"<meta name='p:domain_verify' content='{safe_tok}' />"
        html_home = (
            "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8' />"
            '<meta name="cuelinks-verification" content="VERIFY-CL-UQH1XXPZ">'
            f"{p_meta}"
            "<title>Animanoizing</title></head>"
            f"<body><h1>Animanoizing</h1><p>Status: OK · Uptime: {h}h {m}m</p>"
            "<p><a href='/feed.xml'>RSS Feed</a> · <a href='/deals'>Deals</a> · <a href='https://animanoizing.pages.dev/'>Static Deals Hub</a> · <a href='/privacy'>Privacy Policy</a></p>"
            "</body></html>"
        )
        return html_home, 200, {"Content-Type": "text/html; charset=utf-8"}
    return jsonify({
        "status":  "ok",
        "service": "Animanoizing Pinterest Bot",
        "uptime":  f"{h}h {m}m",
    }), 200


@app.route('/pinterest-<token>.html')
def pinterest_verify_file(token):
    """Serve Pinterest HTML-file domain verification when configured."""
    import html as _html
    try:
        from runtime_config import get_effective_domain_verify
        expected = get_effective_domain_verify()
    except Exception:
        expected = ""
    if not expected or (token != expected and not (len(token) >= 8 and expected.startswith(token))):
        return "Not Found", 404
    safe_tok = _html.escape(expected, quote=True)
    body = (
        f"<!DOCTYPE html><html><head><meta name='p:domain_verify' content='{safe_tok}'/></head>"
        "<body>Pinterest domain verification</body></html>"
    )
    return body, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route('/ping')
def ping():
    """Ultra-lightweight keep-alive endpoint for cron-job.org."""
    return "pong", 200

@app.route('/health')
def health():
    """Rich health check — used by cron-job.org and Render."""
    try:
        from crash_protection import get_memory_mb, get_disk_usage_mb
        from database import get_queue_counts, count_posts_today
        import datetime as dt
        # Use IST date — matches our count_posts_today IST offset fix
        now_ist = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)
        today_ist = now_ist.strftime("%Y-%m-%d")
        mem  = round(get_memory_mb(), 1)
        disk = round(get_disk_usage_mb("downloads") + get_disk_usage_mb("processed"), 1)
        q    = get_queue_counts()
        posted_today = count_posts_today(today_ist)
        uptime = datetime.datetime.now(datetime.timezone.utc) - _start_time

        return jsonify({
            "status":      "ok",
            "uptime_min":  int(uptime.total_seconds() // 60),
            "memory_mb":   mem,
            "disk_mb":     disk,
            "posted_today": posted_today,
            "queue":       q,
            "warning":     "HIGH MEMORY" if mem > 400 else None,
        }), 200
    except Exception as e:
        return jsonify({"status": "ok", "error": str(e)}), 200

def _confirm_image_is_gone(url: str, timeout: float = 4.0) -> bool:
    """
    Confirm an image URL is truly deleted (HTTP 404 or 410) before clearing DB image_url.
    Returns False on 200, 403, 429, 5xx, timeouts, or invalid URLs so transient blocks
    never wipe live product thumbnails.
    """
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        return False
    import urllib.request
    import urllib.error
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AnimanoizingImageCheck/1.0)"}
    for method in ("HEAD", "GET"):
        req_headers = dict(headers)
        if method == "GET":
            req_headers["Range"] = "bytes=0-0"
        try:
            req = urllib.request.Request(target, headers=req_headers, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", 200)
                return code in (404, 410)
        except urllib.error.HTTPError as he:
            if he.code in (404, 410):
                return True
            if method == "HEAD" and he.code in (403, 405):
                continue
            return False
        except Exception:
            return False
    return False


def get_visitor_country(req) -> str:
    """
    Extracts visitor country code from reverse proxy / CDN headers (Cloudflare, Render, etc.).
    Returns uppercase 2-letter ISO country code (e.g., 'IN', 'US') or empty string if unknown.
    """
    country = (
        req.headers.get("CF-IPCountry")
        or req.headers.get("X-Country-Code")
        or req.headers.get("X-GeoIP-Country")
        or ""
    ).strip().upper()
    if country in ("XX", "T1", "UNKNOWN", "NONE"):
        return ""
    return country[:2]


def _extract_amazon_asin(url: str) -> str:
    """Extracts a 10-character Amazon ASIN from /dp/ or /gp/product/ URLs."""
    import re as _re
    m = _re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)", str(url or ""))
    return m.group(1) if m else ""


def _normalize_amazon_tag(url: str, target_domain: str, amz_tag: str) -> str:
    """
    Ensures an Amazon URL uses the resolved storefront's affiliate tag
    (e.g., animeasthet-20 on amazon.com, animeasthet06-21 on amazon.in)
    and fixes legacy sort=review-rank -> s=review-rank.
    """
    import urllib.parse as _up
    if not url or not url.startswith(("http://", "https://")) or not amz_tag:
        return url
    try:
        parsed = _up.urlsplit(url)
        host = (parsed.hostname or "").lower()
        target_host = (target_domain or "").lower()
        if not host or (target_host and host != target_host and not host.endswith(target_host.replace("www.", ""))):
            return url
        params = _up.parse_qsl(parsed.query, keep_blank_values=False)
        clean_params = []
        for k, v in params:
            if k.lower() == "tag":
                continue
            if k.lower() == "sort" and v == "review-rank":
                clean_params.append(("s", "review-rank"))
                continue
            clean_params.append((k, v))
        clean_params.append(("tag", amz_tag))
        return _up.urlunsplit((parsed.scheme or "https", parsed.netloc, parsed.path, _up.urlencode(clean_params), ""))
    except Exception:
        return url


def _build_clean_amazon_search_query(anime_name: str, title: str) -> str:
    """
    Builds a concise, clean Amazon search query without mid-word truncation,
    pipe suffixes, emojis, wallpaper boilerplate, or irrelevant appended keywords.
    """
    import re as _re
    raw_anime = (anime_name or "").strip()
    raw_title = (title or "").strip()

    # Prefer part before "|" to strip SEO/art tags like "| Aesthetic Art - Epic Anime Poster"
    core = raw_title.split("|", 1)[0].strip() if raw_title else ""
    # Strip emojis & non-word symbols except spaces, colons, apostrophes, hyphens
    core = _re.sub(r"[^\w\s:'\-]", " ", core, flags=_re.UNICODE)
    core = _re.sub(
        r"\b(hd\s*wallpaper|4k\s*wallpaper|oled\s*lockscreen|minimalist\s*oled|aesthetic\s*art|epic\s*anime\s*poster|fan\s*art|anime\s*art|free|cleanest\s*blade\s*in\s*the\s*corps|1\s*pack|single\s*box|mystery|collectible\s*figures|prepainted|plastic|free\s*shipping|starting\s*life\s*in\s*another\s*world|memory'?s\s*journey|anime\s*product|anime\s*merchandise)\b",
        " ",
        core,
        flags=_re.IGNORECASE,
    )
    core = _re.sub(r"[\s\-:]+", " ", core).strip()

    is_generic_anime = (not raw_anime) or raw_anime.lower() in ("anime", "curated", "general", "unknown")
    words = []
    seen = set()
    if not is_generic_anime:
        for w in _re.sub(r"[^\w\s:]", " ", raw_anime).split():
            lw = w.lower()
            if lw not in seen:
                seen.add(lw)
                words.append(w)
    for w in core.split():
        lw = w.lower()
        if lw in ("the", "and", "for", "with", "in", "of", "a", "an", "to"):
            continue
        if lw not in seen:
            seen.add(lw)
            words.append(w)
        if len(words) >= 6:
            break

    if not words:
        return "anime figure collectible"
    has_product_noun = any(
        w.lower() in ("figure", "statue", "pvc", "figma", "nendoroid", "hoodie", "shirt", "tee", "manga", "poster", "plush", "stickers", "sticker", "blind", "box", "mat", "controller", "keychain")
        for w in words
    )
    query = " ".join(words)
    if not has_product_noun and len(words) <= 4:
        query = f"{query} anime figure"
    return query.strip()


def _resolve_amazon_storefront(country: str, explicit_merchant: str = "") -> tuple[str, str, str, str]:
    """
    Resolves visitor country / explicit merchant to (merchant_key, domain, tag, display_name).
    Supports IN, DE, GB/UK, CA, JP, FR when their regional tag is configured,
    falling back to Amazon US (amazon.com) for OneLink / global traffic.
    """
    import config as _cfg
    tag_us = getattr(_cfg, "AMAZON_AFFILIATE_TAG_US", "") or getattr(_cfg, "AMAZON_AFFILIATE_TAG", "") or "animeasthet-20"
    tag_in = getattr(_cfg, "AMAZON_AFFILIATE_TAG_IN", "") or "animeasthet06-21"

    cc = (country or "").strip().upper()
    if explicit_merchant.startswith("amazon_") and len(explicit_merchant) == 9:
        cc = explicit_merchant[7:].upper()
    elif explicit_merchant == "amazon_uk":
        cc = "GB"

    regional_map = {
        "IN": ("amazon_in", "www.amazon.in",    tag_in, "Amazon India"),
        "DE": ("amazon_de", "www.amazon.de",    getattr(_cfg, "AMAZON_AFFILIATE_TAG_DE", ""), "Amazon DE"),
        "GB": ("amazon_uk", "www.amazon.co.uk", getattr(_cfg, "AMAZON_AFFILIATE_TAG_UK", ""), "Amazon UK"),
        "UK": ("amazon_uk", "www.amazon.co.uk", getattr(_cfg, "AMAZON_AFFILIATE_TAG_UK", ""), "Amazon UK"),
        "CA": ("amazon_ca", "www.amazon.ca",    getattr(_cfg, "AMAZON_AFFILIATE_TAG_CA", ""), "Amazon CA"),
        "JP": ("amazon_jp", "www.amazon.co.jp", getattr(_cfg, "AMAZON_AFFILIATE_TAG_JP", ""), "Amazon JP"),
        "FR": ("amazon_fr", "www.amazon.fr",    getattr(_cfg, "AMAZON_AFFILIATE_TAG_FR", ""), "Amazon FR"),
    }

    if cc in regional_map and explicit_merchant != "amazon_us":
        m_key, domain, r_tag, disp = regional_map[cc]
        if r_tag:
            return m_key, domain, r_tag, disp

    return "amazon_us", "www.amazon.com", tag_us, "Amazon US"


def _infer_merch_category(title: str) -> str:
    """Infer merch category slug via catalog_policy.infer_merch_category() with thin fallback."""
    t = (title or "").strip()
    if not t:
        return ""
    try:
        from catalog_policy import infer_merch_category as _cp_infer
        cat = str(_cp_infer(t) or "").strip()
        return "" if cat == "under-999" else cat
    except Exception:
        tl = t.lower()
        for cat, kws in (
            ("wall-stickers", ("wall sticker", "wall decal", "sticker", "decal", "vinyl sticker")),
            ("wall-paint", ("wall paint", "painting", "canvas", "tapestry", "wall art", "mural", "framed", "scroll", "poster")),
            ("hoodies", ("hoodie", "sweatshirt", "jacket", "pullover")),
            ("dresses", ("dress", "skirt", "kimono", "yukata", "haori", "gown", "frock", "cosplay", "t-shirt", "tshirt", "shirt", "kurti", "saree")),
            ("keychains", ("keychain", "key chain", "keyring", "key ring", "lanyard", "charm", "pendant", "acrylic stand", "badge")),
            ("desk-setup", ("mousepad", "mouse pad", "desk mat", "keyboard", "wrist rest", "lamp")),
        ):
            if any(k in tl for k in kws):
                return cat
        return ""


def _is_trusted_redirect(url: str) -> bool:
    """Defense-in-depth redirect target guard backed by catalog_policy.is_trusted_redirect_url()."""
    raw = str(url or "").strip()
    if not raw:
        return False
    try:
        from catalog_policy import is_trusted_redirect_url
        if is_trusted_redirect_url(raw):
            return True
    except Exception:
        pass
    try:
        import urllib.parse as _up
        parsed = _up.urlsplit(raw)
        if parsed.scheme.lower() != "https" or parsed.username or parsed.password:
            return False
        host = (parsed.hostname or "").lower().rstrip(".")
        extra_suffixes = (
            "amazon.de", "amazon.co.uk", "amazon.ca", "amazon.co.jp", "amazon.fr",
            "amazon.in", "amazon.com", "flipkart.com", "fktr.in", "grbcsh.in",
            "ajio.com", "myntra.com", "bewakoof.com", "thesouledstore.com",
            "displate.com", "animanoizing.pages.dev",
            "invl.io", "invle.co", "invol.co", "aliexpress.com",
            "shopee.com", "shopee.sg", "shopee.com.my", "shopee.co.id",
            "shopee.co.th", "shopee.ph", "shopee.vn", "shope.ee",
            "cuelinks.com", "clnk.in", "extrape.com", "extp.in",
            "impact.com", "sjv.io", "pxf.io", "ojrq.net",
        )
        return any(host == s or host.endswith("." + s) for s in extra_suffixes)
    except Exception:
        return False


def _client_ip_from_headers(req) -> str:
    """Prefer CF-Connecting-IP; otherwise take rightmost X-Forwarded-For hop (hardened against spoofing)."""
    cf_ip = (req.headers.get("CF-Connecting-IP") or "").strip()
    if cf_ip:
        return cf_ip
    xff = (req.headers.get("X-Forwarded-For") or "").strip()
    if xff:
        hops = [h.strip() for h in xff.split(",") if h.strip()]
        if hops:
            return hops[-1]
    return req.remote_addr or ""


@app.route('/r/<code>')
def redirect_link(code):
    """
    Multi-Merchant & Geo-Targeted Affiliate Link Tracker and Redirector.
    Supports query param `?m=amazon|amazon_in|amazon_us|displate|wallpaper`.
    Automatically detects visitor country (Cloudflare CF-IPCountry) and dual-routes:
      - 🇮🇳 India visitors -> Amazon India with tag animeasthet06-21 (₹ INR)
      - 🇺🇸 US/Global visitors -> Amazon US with tag animeasthet-20 ($ USD)
    """
    from flask import redirect, request
    explicit_merchant = request.args.get('m', '').strip().lower()
    is_ping = (request.args.get('ping', '').strip() == '1')
    direct_mode = (request.args.get('direct', '').strip() == '1') or is_ping
    try:
        from runtime_config import get_effective_bridge_mode
        BRIDGE_MODE_ENABLED = get_effective_bridge_mode()
    except Exception:
        try:
            from config import BRIDGE_MODE_ENABLED
        except Exception:
            BRIDGE_MODE_ENABLED = False

    if not direct_mode:
        if explicit_merchant == "wallpaper":
            return wallpaper_download_page(code)
        if BRIDGE_MODE_ENABLED and not explicit_merchant:
            return bridge_page(code)

    merchant   = explicit_merchant or 'amazon'
    raw_ua     = request.headers.get('User-Agent', '')
    visitor_ua = (request.headers.get('X-Visitor-UA') or '').strip() if is_ping else ''
    user_agent = visitor_ua or raw_ua
    referrer   = request.referrer or ''
    if is_ping and not referrer:
        ref_host = (request.args.get('ref') or '').strip()[:64]
        if ref_host and '.' in ref_host and ' ' not in ref_host and '/' not in ref_host:
            referrer = f"https://{ref_host}/"
    cc_param = (request.args.get('cc') or '').strip().upper()[:2] if is_ping else ''
    country = cc_param if (len(cc_param) == 2 and cc_param.isalpha() and cc_param not in ("XX", "T1")) else get_visitor_country(request)
    client_ip  = _client_ip_from_headers(request)
    vk_param = (request.args.get("vk") or "").strip().lower()[:16] if is_ping else ""
    rate_key = f"vk:{vk_param}" if (vk_param and all(ch in "0123456789abcdef" for ch in vk_param)) else client_ip
    is_flood = _is_ip_rate_limited(rate_key, code, window_seconds=60.0)

    try:
        from database import record_link_click, count_clicks_today, get_tracked_link_data
        from config import AMAZON_AFFILIATE_TAG_IN, AMAZON_AFFILIATE_TAG_US, AMAZON_AFFILIATE_TAG
        tag_in = AMAZON_AFFILIATE_TAG_IN or "animeasthet06-21"
        tag_us = AMAZON_AFFILIATE_TAG_US or AMAZON_AFFILIATE_TAG or "animeasthet-20"

        link_data = get_tracked_link_data(code)
        target_amazon_url = link_data.get("target_url", "")
        anime_name        = link_data.get("anime_name", "Anime")
        title             = link_data.get("title", "Anime Merchandise")
        image_url         = link_data.get("image_url", "")

        # Dynamic Link Redirection & Stock Healer: skip on edge ?ping=1 beacons
        if not is_ping:
            try:
                from link_healer import resolve_or_heal_link
                target_amazon_url = resolve_or_heal_link(
                    code, fallback_anime=anime_name, fallback_title=title, current_url=target_amazon_url
                )
            except Exception:
                pass

        # Resolve geo-targeted Amazon storefront (IN, DE, UK, CA, JP, FR -> local tag, else US)
        m_key, amz_domain, amz_tag, display_amz = _resolve_amazon_storefront(country, explicit_merchant)
        effective_merchant = merchant
        if merchant == "amazon" or merchant.startswith("amazon_"):
            effective_merchant = m_key
        elif merchant == "shopee" or merchant.startswith("shopee_"):
            from involve_asia import get_shopee_country_offer
            s_key, _, _ = get_shopee_country_offer(country, explicit_merchant=merchant)
            if s_key:
                effective_merchant = s_key

        # Bot and crawler filtering: prevent social preview bots (Pinterest, Bluesky, Mastodon, Telegram)
        from pinterest_analytics import is_bot_user_agent
        is_bot = is_bot_user_agent(user_agent)
        is_fallback_code = (
            anime_name == "Anime"
            and title in ("Anime Merchandise", "Anime Product", "")
            and not image_url
        )

        if not is_bot and not is_flood:
            raw_src = (request.args.get("src") or "").strip().lower()
            if raw_src in ("cf", "pin", "tg", "web"):
                click_source = raw_src
            elif "pinterest" in (referrer or "").lower():
                click_source = "pin"
            else:
                click_source = "web"
            # Record click with merchant, country code, and source for real human visitors (throttled)
            record_link_click(
                code, user_agent, referrer,
                merchant=effective_merchant, country=country, click_source=click_source,
            )
            try:
                from database import is_unenriched_dp_row, enqueue_pin_enrich
                if is_unenriched_dp_row(code, link_data):
                    enqueue_pin_enrich(code, reason=click_source)
            except Exception:
                pass
            try:
                from database import get_metadata
                hook_variant = get_metadata(f"hook_var_{code}", "")
                if hook_variant:
                    from ifttt_hooks import record_hook_click
                    record_hook_click(hook_variant)
            except Exception:
                pass
            today_total = count_clicks_today()

            source = _extract_traffic_source(referrer)

            # Notify admin via Telegram if enabled (suppress noisy generic fallback alerts for unknown codes)
            from config import CLICK_NOTIFICATION
            if CLICK_NOTIFICATION and not is_fallback_code:
                try:
                    from telegram_bot import notify_link_clicked
                    display_merchant = display_amz if effective_merchant.startswith("amazon") else effective_merchant.capitalize()
                    notify_link_clicked(
                        anime_name=f"{anime_name} ({display_merchant})",
                        title=title,
                        today_count=today_total,
                        source=source,
                        country=country
                    )
                except Exception:
                    pass
        else:
            logger.debug(f"[Tracker] Filtered bot/crawler redirect for '{code}' (UA: {user_agent[:60]})")

        if not is_bot and not is_flood and (request.args.get("oos") == "1" or is_fallback_code):
            try:
                from database import record_site_event
                record_site_event("oos_report", path=f"/r/{code}", code=code, country=country)
            except Exception:
                pass
        if is_ping:
            return "", 204

        if merchant == "displate":
            from amazon_search import build_displate_url
            displate_url = build_displate_url(anime_name=anime_name, title=title)
            if displate_url and _is_trusted_redirect(displate_url):
                return redirect(displate_url, code=302)

        elif merchant == "aliexpress":
            from amazon_search import build_aliexpress_involve_url
            ali_url = build_aliexpress_involve_url(anime_name=anime_name, title=title)
            if ali_url and _is_trusted_redirect(ali_url):
                return redirect(ali_url, code=302)
            # Fall back to Amazon below if Involve Asia link is not configured yet

        elif merchant == "shopee" or merchant.startswith("shopee_"):
            from involve_asia import get_shopee_country_offer
            _, _, shopee_url = get_shopee_country_offer(country, explicit_merchant=merchant)
            if shopee_url and _is_trusted_redirect(shopee_url):
                return redirect(shopee_url, code=302)
            # Fall back to Amazon below if Shopee offer URL is not configured

        elif merchant in ("earnkaro", "flipkart"):
            try:
                from runtime_config import get_anime_in_link, get_cat_in_link, get_effective_earnkaro_url
                ek_url = (
                    get_anime_in_link(anime_name, "earnkaro")
                    or get_cat_in_link(_infer_merch_category(title), "earnkaro")
                    or get_effective_earnkaro_url()
                )
            except Exception:
                ek_url = _fallback_cfg_url("EARNKARO_IN_URL")
            if ek_url and _is_trusted_redirect(ek_url):
                return redirect(ek_url, code=302)
            # Fall back to Amazon below if EarnKaro link is not configured

        elif merchant == "cuelinks":
            try:
                from runtime_config import get_effective_cuelinks_url
                cl_url = get_effective_cuelinks_url()
            except Exception:
                cl_url = _fallback_cfg_url("CUELINKS_URL")
            if cl_url and _is_trusted_redirect(cl_url):
                return redirect(cl_url, code=302)
            # Fall back to Amazon below if Cuelinks link is not configured

        elif merchant == "grabcash":
            try:
                from runtime_config import get_anime_in_link, get_cat_in_link, get_effective_grabcash_url
                gc_url = (
                    get_anime_in_link(anime_name, "grabcash")
                    or get_cat_in_link(_infer_merch_category(title), "grabcash")
                    or get_effective_grabcash_url()
                )
            except Exception:
                gc_url = _fallback_cfg_url("GRABCASH_URL")
            if gc_url and _is_trusted_redirect(gc_url):
                return redirect(gc_url, code=302)
            # Fall back to Amazon below if GrabCash link is not configured

        elif merchant == "extrape":
            try:
                from runtime_config import get_effective_extrape_url
                ep_url = get_effective_extrape_url()
            except Exception:
                ep_url = _fallback_cfg_url("EXTRAPE_URL")
            if ep_url and _is_trusted_redirect(ep_url):
                return redirect(ep_url, code=302)
            # Fall back to Amazon below if ExtraPe link is not configured

        elif merchant == "impact":
            try:
                from runtime_config import get_effective_impact_url
                im_url = get_effective_impact_url()
            except Exception:
                im_url = _fallback_cfg_url("IMPACT_GLOBAL_URL")
            if im_url and _is_trusted_redirect(im_url):
                return redirect(im_url, code=302)
            # Fall back to Amazon below if Impact/Global link is not configured

        elif merchant == "ad":
            import config as _cfg
            try:
                from runtime_config import get_effective_ad_direct_url
                ad_url = get_effective_ad_direct_url()
            except Exception:
                ad_url = getattr(_cfg, "BRIDGE_AD_DIRECT_URL", "").strip()
            if not ad_url:
                ad_url = ""
            if ad_url and ad_url.startswith(("http://", "https://")):
                return redirect(ad_url, code=302)
            # Fall back to Amazon below if direct ad URL is not configured

        elif merchant == "wallpaper":
            if image_url and image_url.startswith(("http://", "https://")):
                return redirect(image_url, code=302)
            if (
                target_amazon_url
                and target_amazon_url.startswith(("http://", "https://"))
                and f"/r/{code}" not in target_amazon_url
                and f"/p/{code}" not in target_amazon_url
                and "onrender.com" not in target_amazon_url
                and _is_trusted_redirect(target_amazon_url)
            ):
                return redirect(target_amazon_url, code=302)
            # Fall back to Amazon below if no safe wallpaper/target URL exists

        # Amazon (Geo-Targeted) — also serves as safe fallback when another merchant URL is empty
        import urllib.parse as _up
        dest = target_amazon_url or ""
        if "/r/" in dest or "/p/" in dest or f"/r/{code}" in dest or f"/p/{code}" in dest or "onrender.com" in dest:
            from database import get_tracked_target_url
            dest = get_tracked_target_url(dest)
        is_safe_dest = (
            bool(dest)
            and dest.startswith(("http://", "https://"))
            and "/r/" not in dest
            and "/p/" not in dest
            and "onrender.com" not in dest
        )
        dest_asin = _extract_amazon_asin(dest) if is_safe_dest else ""
        dest_host = (_up.urlsplit(dest).hostname or "").lower() if is_safe_dest else ""
        is_same_storefront = is_safe_dest and (dest_host == amz_domain.lower() or dest_host == amz_domain.lower().replace("www.", ""))

        if amz_domain != "www.amazon.com":
            # Regional storefront (IN, DE, UK, CA, JP, FR):
            # 1) If target URL already belongs to this regional storefront, go straight to the real product page!
            if is_same_storefront and dest_asin:
                return redirect(f"https://{amz_domain}/dp/{dest_asin}?tag={amz_tag}&linkCode=ogi&th=1&psc=1", code=302)
            if is_same_storefront:
                return redirect(_normalize_amazon_tag(dest, amz_domain, amz_tag), code=302)
            # 2) Otherwise (US-only ASIN that may 404 on regional store), use a clean keyword search (no truncation / noise)
            clean_q = _build_clean_amazon_search_query(anime_name, title)
            encoded = _up.quote_plus(clean_q)
            regional_url = f"https://{amz_domain}/s?k={encoded}&tag={amz_tag}&s=review-rank"
            return redirect(regional_url, code=302)
        else:
            # Amazon US / Global in $ USD — preserve /dp/<ASIN> ONLY when dest already belongs to amazon.com.
            # Foreign storefront ASINs (e.g. amazon.in products like DUDEME) frequently 404 on amazon.com,
            # so route those to a clean tagged US search URL with review-rank sorting instead.
            if is_same_storefront and dest_asin:
                return redirect(f"https://www.amazon.com/dp/{dest_asin}?tag={amz_tag}&linkCode=ogi&th=1&psc=1", code=302)
            if is_same_storefront:
                return redirect(_normalize_amazon_tag(dest, "www.amazon.com", amz_tag), code=302)
            clean_q = _build_clean_amazon_search_query(anime_name, title)
            encoded = _up.quote_plus(clean_q)
            return redirect(f"https://www.amazon.com/s?k={encoded}&tag={amz_tag}&s=review-rank", code=302)

    except Exception as e:
        from config import AMAZON_AFFILIATE_TAG_US, AMAZON_AFFILIATE_TAG
        tag = AMAZON_AFFILIATE_TAG_US or AMAZON_AFFILIATE_TAG or "animeasthet-20"
        return redirect(
            f"https://www.amazon.com/s?k=anime+figure+collectible&tag={tag}&s=review-rank",
            code=302
        )


def _extract_traffic_source(referrer: str) -> str:
    """Derives human-readable traffic source from HTTP referrer."""
    ref_lower = (referrer or "").lower()
    if "pinterest" in ref_lower:
        return "Pinterest"
    if "t.me" in ref_lower or "telegram" in ref_lower:
        return "Telegram"
    if "bsky" in ref_lower or "bluesky" in ref_lower:
        return "Bluesky"
    if "mastodon" in ref_lower:
        return "Mastodon"
    if ref_lower:
        return ref_lower.split("/")[2] if "://" in ref_lower else ref_lower[:25]
    return "Direct"


def _notify_bridge_or_ad_view(req, code: str, anime_name: str, title: str, page_label: str = "Bridge") -> None:
    """Sends a rate-limited Telegram alert when a real human views the bridge or 4K download ad page."""
    try:
        from pinterest_analytics import is_bot_user_agent
        from config import CLICK_NOTIFICATION
        if not CLICK_NOTIFICATION:
            return
        if (anime_name or "Anime") == "Anime" and (title or "") in ("Anime Merchandise", "Anime Product", ""):
            return
        user_agent = req.headers.get("User-Agent", "")
        if is_bot_user_agent(user_agent):
            return
        client_ip = _client_ip_from_headers(req)
        if _is_ip_rate_limited(client_ip, f"view_{code}_{page_label}", window_seconds=300.0):
            return
        from database import count_clicks_today, count_bridge_visits_today
        from telegram_bot import notify_bridge_view
        country = get_visitor_country(req)
        source = _extract_traffic_source(req.referrer or "")
        views_today = count_bridge_visits_today()
        clicks_today = count_clicks_today()
        notify_bridge_view(
            anime_name=anime_name,
            title=title,
            views_today=views_today,
            clicks_today=clicks_today,
            source=source,
            country=country,
            page_label=page_label,
        )
    except Exception as e:
        logger.debug(f"[KeepAlive] _notify_bridge_or_ad_view failed: {e}")


def _build_ad_slot_html(cfg, base: str = "", code: str = "") -> str:
    """
    Build optional direct partner CTA button for /p/<code> and /dl/<code>
    when BRIDGE_AD_DIRECT_URL is set via /setad or env.
    Third-party HTML/JS banner injection (Adsterra) is removed.
    """
    import html as _html

    parts = []
    try:
        from runtime_config import get_effective_ad_direct_url
        direct_url = get_effective_ad_direct_url()
    except Exception:
        direct_url = (getattr(cfg, "BRIDGE_AD_DIRECT_URL", "") or "").strip()
    ad_label = (getattr(cfg, "BRIDGE_AD_LABEL", "") or "Sponsored Anime Deals & Drops").strip()

    if direct_url and direct_url.startswith(("http://", "https://")):
        cta_href = f"{base}/r/{code}?m=ad" if (base and code) else direct_url
        safe_href = _html.escape(cta_href, quote=True)
        safe_label = _html.escape(ad_label)
        parts.append(f"""
        <a class="btn-option btn-ad-direct" href="{safe_href}" rel="sponsored noopener" target="_blank">
          <span class="icon">⚡</span>
          <span class="btn-text">
            <span class="btn-title">{safe_label}</span>
            <span class="btn-sub">Sponsored Partner Offer · Opens in New Tab</span>
          </span>
        </a>""")

    return "\n".join(parts)


def _resolve_stub_deal_hub_link(anime_name: str, title: str) -> tuple[str, str]:
    """Return a clean category/fandom deals page URL and label on animanoizing.pages.dev."""
    a_low = (anime_name or "").strip().lower()
    fandom_map = (
        (("naruto", "shippuden", "boruto"), "naruto", "Naruto Deals"),
        (("jujutsu", "jjk", "gojo", "sukuna"), "jujutsu-kaisen", "Jujutsu Kaisen Deals"),
        (("one piece", "luffy", "zoro"), "one-piece", "One Piece Deals"),
        (("demon slayer", "kimetsu", "tanjiro", "nezuko"), "demon-slayer", "Demon Slayer Deals"),
        (("attack on titan", "aot", "levi", "eren"), "attack-on-titan", "Attack on Titan Deals"),
    )
    for keys, slug, label in fandom_map:
        if any(k in a_low for k in keys):
            return f"https://animanoizing.pages.dev/deals/{slug}", label
    cat_slug = _infer_merch_category(title)
    cat_labels = {
        "hoodies": "Anime Hoodies",
        "dresses": "Anime Apparel",
        "keychains": "Anime Keychains",
        "wall-stickers": "Wall Stickers",
        "wall-paint": "Wall Art & Posters",
        "desk-setup": "Desk Setup Deals",
    }
    if cat_slug in cat_labels:
        return f"https://animanoizing.pages.dev/deals/{cat_slug}", cat_labels[cat_slug]
    return "https://animanoizing.pages.dev/deals/under-999", "Deals Under ₹999"


def _is_unenriched_bridge_stub(code: str, title: str, stored_price, image_url: str) -> bool:
    """Detect generic/stub Pinterest-created dp_* entries needing a clean fallback card."""
    if stored_price is not None:
        return False
    t_low = (title or "").strip().lower()
    if t_low in ("", "anime", "anime product", "anime merchandise", "anime merch", "anime art"):
        return True
    import re as _re
    if _re.search(r"[-—|]\s*epic anime poster\s*$", t_low):
        return True
    if str(code or "").startswith("dp_") and not (image_url or "").strip():
        return True
    return False


@app.route('/p/<code>')
def bridge_page(code):
    """
    🌉 Multi-Merchant Showcase Landing Page (Amazon + Displate + 4K Wallpaper).
    Bypasses Pinterest affiliate detection while tripling conversion opportunities.
    """
    from flask import request
    user_agent = request.headers.get('User-Agent', '')
    referrer   = request.referrer or ''

    try:
        from database import get_tracked_link_data
        link_data = get_tracked_link_data(code)
        target_amazon_url = link_data.get("target_url", "")
        anime_name        = link_data.get("anime_name", "Anime")
        title             = link_data.get("title", "Anime Merchandise")
        image_url         = link_data.get("image_url", "")
    except Exception:
        target_amazon_url = ""
        anime_name = "Anime"
        title = "Anime Merchandise"
        image_url = ""

    if not (image_url or "").strip():
        try:
            from lowprice_catalog import LOW_PRICE_ITEMS, LEGACY_IMAGE_BACKFILL
            _fallback_img = LEGACY_IMAGE_BACKFILL.get(code, "")
            if not _fallback_img:
                for _it in LOW_PRICE_ITEMS:
                    if _it.get("code") == code and _it.get("image_url"):
                        _fallback_img = str(_it["image_url"]).strip()
                        break
            if _fallback_img:
                image_url = _fallback_img
        except Exception:
            pass

    if not target_amazon_url:
        from config import AMAZON_AFFILIATE_TAG
        tag = AMAZON_AFFILIATE_TAG or "animeasthet-20"
        target_amazon_url = f"https://www.amazon.com/s?k=anime+merchandise+poster+figure&tag={tag}&sort=review-rank"
    else:
        # Pre-resolve / heal Amazon product link before rendering showcase buttons
        try:
            from link_healer import resolve_or_heal_link
            target_amazon_url = resolve_or_heal_link(
                code, fallback_anime=anime_name, fallback_title=title, current_url=target_amazon_url
            )
        except Exception:
            pass

    # Record bridge visit for funnel analytics
    try:
        from pinterest_analytics import record_bridge_visit, is_bot_user_agent
        country = get_visitor_country(request)
        if not is_bot_user_agent(user_agent):
            record_bridge_visit(code, anime_name, title, user_agent, referrer, country=country)
            # Debounced check if this visit crossed a viral surge threshold (max once per 5 min)
            from viral_radar import trigger_debounced_radar_check
            trigger_debounced_radar_check()
            _notify_bridge_or_ad_view(request, code, anime_name, title, page_label="Bridge")
    except Exception as e:
        logger.debug(f"[KeepAlive] /p/ visit tracking failed: {e}")

    # Dynamic URLs through tracker (logs merchant click)
    import html as _html
    import urllib.parse as _urlparse
    from config import APP_BASE_URL
    base = (APP_BASE_URL or "").rstrip("/")
    encoded_code = _urlparse.quote(code, safe="")
    country = get_visitor_country(request)
    is_india = (country == "IN")

    safe_anime = _html.escape(anime_name or "Anime", quote=True)
    safe_title = _html.escape(title or "Anime Merchandise", quote=True)
    safe_img_url = _html.escape(image_url, quote=True) if image_url and image_url.startswith(("http://", "https://")) else ""

    target_is_amazon_in = "amazon.in/" in (target_amazon_url or "").lower()
    target_is_direct_us_dp = bool(_extract_amazon_asin(target_amazon_url)) and "amazon.com/" in (target_amazon_url or "").lower()
    amazon_in_similar_html = ""
    if is_india and target_is_direct_us_dp:
        # Real product ASIN is on Amazon.com (US) — make primary button open the EXACT product page,
        # and offer a clearly labeled "Search Similar on Amazon India" button right below!
        amazon_cta = f"{base}/r/{encoded_code}?m=amazon_us" if base else target_amazon_url
        amazon_btn_title = "View Exact Product on Amazon.com ($)"
        amazon_btn_sub = "Exact Item Shown · Direct Product Page"
        in_search_cta = f"{base}/r/{encoded_code}?m=amazon_in" if base else f"https://www.amazon.in/s?k={_urlparse.quote_plus(_build_clean_amazon_search_query(anime_name, title))}"
        safe_in_search_cta = _html.escape(in_search_cta, quote=True)
        amazon_in_similar_html = f"""
        <!-- Amazon India Similar Search -->
        <a class="merchant-row" href="{safe_in_search_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#f59e0b;color:#111;">IN</span>
          <span class="btn-text">
            <span class="btn-title">Search Similar on Amazon India (₹)</span>
            <span class="btn-sub">Fast India Delivery · COD &amp; UPI Available</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""
    elif is_india:
        amazon_cta = f"{base}/r/{encoded_code}?m=amazon_in" if base else target_amazon_url
        amazon_btn_title = "Buy on Amazon India (₹)"
        amazon_btn_sub = "UPI, COD &amp; Bank Offers Available"
    else:
        _cat_subs = {
            "hoodies": "Hoodies &amp; Anime Apparel",
            "dresses": "Cosplay, Dresses &amp; Tees",
            "keychains": "Keychains &amp; Bag Charms",
            "wall-stickers": "Wall Stickers &amp; Vinyl Decals",
            "wall-paint": "Framed Prints &amp; Posters",
        }
        amazon_cta = f"{base}/r/{encoded_code}?m=amazon_us" if base else target_amazon_url
        amazon_btn_title = "Shop on Amazon.com (US Shipping)"
        amazon_btn_sub = f"Global Shipping · {_cat_subs.get(_infer_merch_category(title), 'Curated Anime Merchandise')}"
    safe_amazon_cta = _html.escape(amazon_cta, quote=True)

    from amazon_search import build_displate_url, build_aliexpress_involve_url
    raw_displate = build_displate_url(anime_name=anime_name, title=title)
    displate_cta = f"{base}/r/{encoded_code}?m=displate" if base else raw_displate
    safe_displate_cta = _html.escape(displate_cta, quote=True)

    raw_aliexpress = build_aliexpress_involve_url(anime_name=anime_name, title=title)
    aliexpress_btn_html = ""
    if raw_aliexpress:
        aliexpress_cta = f"{base}/r/{encoded_code}?m=aliexpress" if base else raw_aliexpress
        safe_ali_cta = _html.escape(aliexpress_cta, quote=True)
        aliexpress_btn_html = f"""
        <!-- Involve Asia: AliExpress Global -->
        <a class="merchant-row" href="{safe_ali_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#ef4444;color:#fff;">AE</span>
          <span class="btn-text">
            <span class="btn-title">Shop on AliExpress (Global)</span>
            <span class="btn-sub">Worldwide Shipping · Figures, Lamps &amp; Decor</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

    from involve_asia import get_shopee_country_offer
    shopee_key, shopee_label, raw_shopee = get_shopee_country_offer(country)
    shopee_btn_html = ""
    if raw_shopee:
        shopee_cta = f"{base}/r/{encoded_code}?m={shopee_key}" if base else raw_shopee
        safe_shopee_cta = _html.escape(shopee_cta, quote=True)
        shopee_btn_html = f"""
        <!-- Involve Asia: Geo-Targeted Shopee SEA -->
        <a class="merchant-row" href="{safe_shopee_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#f97316;color:#fff;">SH</span>
          <span class="btn-text">
            <span class="btn-title">Shop on {_html.escape(shopee_label)}</span>
            <span class="btn-sub">Local SEA Shipping · Vouchers &amp; Cash on Delivery</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

    earnkaro_btn_html = ""
    cuelinks_btn_html = ""
    grabcash_btn_html = ""
    extrape_btn_html = ""
    impact_btn_html = ""
    if not is_india:
        try:
            from runtime_config import get_effective_impact_url
            raw_im = get_effective_impact_url()
        except Exception:
            raw_im = _fallback_cfg_url("IMPACT_GLOBAL_URL")
        if raw_im and raw_im.startswith(("http://", "https://")):
            im_cta = f"{base}/r/{encoded_code}?m=impact" if base else raw_im
            safe_im_cta = _html.escape(im_cta, quote=True)
            impact_btn_html = f"""
        <!-- Global Anime Partner (Impact / CJ / Awin) -->
        <a class="merchant-row" href="{safe_im_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#ec4899;color:#fff;">GP</span>
          <span class="btn-text">
            <span class="btn-title">Official Anime Store Deals</span>
            <span class="btn-sub">Worldwide Shipping · Collector Merch &amp; Figures</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""
    if is_india:
        try:
            from runtime_config import get_anime_in_link, get_cat_in_link, get_effective_earnkaro_url
            raw_ek = (
                get_anime_in_link(anime_name, "earnkaro")
                or get_cat_in_link(_infer_merch_category(title), "earnkaro")
                or get_effective_earnkaro_url()
            )
        except Exception:
            raw_ek = _fallback_cfg_url("EARNKARO_IN_URL")
        if raw_ek and raw_ek.startswith(("http://", "https://")):
            ek_cta = f"{base}/r/{encoded_code}?m=earnkaro" if base else raw_ek
            safe_ek_cta = _html.escape(ek_cta, quote=True)
            earnkaro_btn_html = f"""
        <!-- EarnKaro India (Flipkart / Indian Deals) -->
        <a class="merchant-row" href="{safe_ek_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#10b981;color:#052e16;">EK</span>
          <span class="btn-text">
            <span class="btn-title">Check Price on Flipkart (via EarnKaro)</span>
            <span class="btn-sub">India Shipping · COD, UPI &amp; Bank Offers</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

        try:
            from runtime_config import get_effective_cuelinks_url
            raw_cl = get_effective_cuelinks_url()
        except Exception:
            raw_cl = _fallback_cfg_url("CUELINKS_URL")
        if raw_cl and raw_cl.startswith(("http://", "https://")):
            cl_cta = f"{base}/r/{encoded_code}?m=cuelinks" if base else raw_cl
            safe_cl_cta = _html.escape(cl_cta, quote=True)
            cuelinks_btn_html = f"""
        <!-- Cuelinks India (Partner Store Deals) -->
        <a class="merchant-row" href="{safe_cl_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#0ea5e9;color:#fff;">CL</span>
          <span class="btn-text">
            <span class="btn-title">More Indian Anime Store Deals (₹)</span>
            <span class="btn-sub">Curated Partner Offers · Bank &amp; UPI Checkout</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

        try:
            from runtime_config import get_anime_in_link, get_cat_in_link, get_effective_grabcash_url
            raw_gc = (
                get_anime_in_link(anime_name, "grabcash")
                or get_cat_in_link(_infer_merch_category(title), "grabcash")
                or get_effective_grabcash_url()
            )
        except Exception:
            raw_gc = _fallback_cfg_url("GRABCASH_URL")
        if raw_gc and raw_gc.startswith(("http://", "https://")):
            gc_cta = f"{base}/r/{encoded_code}?m=grabcash" if base else raw_gc
            safe_gc_cta = _html.escape(gc_cta, quote=True)
            grabcash_btn_html = f"""
        <!-- GrabCash India (Deals & Offers) -->
        <a class="merchant-row" href="{safe_gc_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#f59e0b;color:#111;">GC</span>
          <span class="btn-text">
            <span class="btn-title">GrabCash Anime Deals (₹)</span>
            <span class="btn-sub">India Shopping · UPI &amp; Bank Checkout</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

        try:
            from runtime_config import get_effective_extrape_url
            raw_ep = get_effective_extrape_url()
        except Exception:
            raw_ep = _fallback_cfg_url("EXTRAPE_URL")
        if raw_ep and raw_ep.startswith(("http://", "https://")):
            ep_cta = f"{base}/r/{encoded_code}?m=extrape" if base else raw_ep
            safe_ep_cta = _html.escape(ep_cta, quote=True)
            extrape_btn_html = f"""
        <!-- ExtraPe India (Deals & Offers) -->
        <a class="merchant-row" href="{safe_ep_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#8b5cf6;color:#fff;">EP</span>
          <span class="btn-text">
            <span class="btn-title">ExtraPe Anime Deals (₹)</span>
            <span class="btn-sub">India Shopping · UPI &amp; Bank Offers</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

    wallpaper_cta = f"{base}/dl/{encoded_code}" if base else f"/dl/{encoded_code}"
    safe_wallpaper_cta = _html.escape(wallpaper_cta, quote=True)

    # Optional Monetization Slots (Ad / Telegram Channel)
    import config as _cfg
    ad_slot_html = _build_ad_slot_html(_cfg, base=base, code=encoded_code)

    tg_ch_url = getattr(_cfg, "TELEGRAM_PUBLIC_CHANNEL_URL", "")
    tg_btn_html = ""
    if tg_ch_url and tg_ch_url.startswith(("http://", "https://")):
        safe_tg = _html.escape(tg_ch_url, quote=True)
        tg_btn_html = f"""
        <a class="merchant-row" href="{safe_tg}" rel="noopener" target="_blank">
          <span class="m-badge" style="background:#0ea5e9;color:#fff;">TG</span>
          <span class="btn-text">
            <span class="btn-title">Join Daily 4K Wallpaper Channel</span>
            <span class="btn-sub">Free HD Anime Drops on Telegram</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""

    # Fetch optional last_price, prev_price, drop_pct + real price_currency for Pinterest Rich-Pin metadata & display
    rich_price_meta = ""
    stored_price = None
    stored_prev_price = None
    stored_drop_pct = 0.0
    stored_cur = "USD"
    try:
        from database import _get_conn
        with _get_conn() as conn:
            try:
                pr = conn.execute(
                    "SELECT last_price, prev_price, COALESCE(drop_pct, 0), price_currency "
                    "FROM tracked_links WHERE code = ?", (code,)
                ).fetchone()
            except Exception:
                try:
                    pr = conn.execute(
                        "SELECT last_price, NULL, 0, price_currency FROM tracked_links WHERE code = ?", (code,)
                    ).fetchone()
                except Exception:
                    pr = conn.execute(
                        "SELECT last_price, NULL, 0, '' FROM tracked_links WHERE code = ?", (code,)
                    ).fetchone()
            if pr and pr[0] and float(pr[0]) > 0:
                stored_price = float(pr[0])
                if pr[1] is not None and float(pr[1]) > stored_price:
                    stored_prev_price = float(pr[1])
                    raw_drop = float(pr[2] or 0)
                    stored_drop_pct = (
                        raw_drop
                        if raw_drop > 0
                        else round(((stored_prev_price - stored_price) / stored_prev_price) * 100.0, 1)
                    )
                raw_cur = str(pr[3] or "").strip().upper()
                stored_cur = raw_cur if raw_cur in ("USD", "EUR", "GBP", "INR", "CAD", "JPY") else "USD"
                rich_price_meta = (
                    f'\n  <meta property="product:price:amount" content="{stored_price:.2f}" />'
                    f'\n  <meta property="product:price:currency" content="{stored_cur}" />'
                )
    except Exception:
        rich_price_meta = ""

    is_unenriched_stub = _is_unenriched_bridge_stub(code, title, stored_price, image_url)
    fallback_hub_url, fallback_hub_label = _resolve_stub_deal_hub_link(anime_name, title)
    safe_fallback_hub_url = _html.escape(fallback_hub_url, quote=True)
    safe_fallback_hub_label = _html.escape(fallback_hub_label, quote=True)

    # Clickable artwork preview with Obsidian studio pedestal for Amazon white-bg cutouts
    is_amazon_img = "m.media-amazon.com" in (image_url or "").lower()
    stage_cls = "art-stage studio" if is_amazon_img else "art-stage dark"
    if safe_img_url:
        preview_img_html = f"""
        <a class="art-preview-link" href="{safe_amazon_cta}" rel="sponsored noopener" target="_blank">
          <div class="{stage_cls}">
            <span class="verified-pill">VERIFIED</span>
            <img src="{safe_img_url}" alt="{safe_title}" loading="lazy" />
          </div>
          <span class="preview-caption">Click image to open product / preview ↗</span>
        </a>
        """
    elif is_unenriched_stub:
        preview_img_html = f"""
        <a class="art-preview-link" href="{safe_amazon_cta}" rel="sponsored noopener" target="_blank">
          <div class="art-stage dark art-monogram">
            <span class="verified-pill">AMAZON INDIA</span>
            <span class="mono-series">{safe_anime}</span>
            <span class="mono-sub">Live price &amp; photos on Amazon India</span>
          </div>
          <span class="preview-caption">Tap to open live product photos &amp; price ↗</span>
        </a>
        """
    else:
        preview_img_html = f"""
        <a class="art-preview-link" href="{safe_amazon_cta}" rel="sponsored noopener" target="_blank">
          <div class="art-stage dark art-monogram">
            <span class="verified-pill">VERIFIED</span>
            <span class="mono-series">{safe_anime}</span>
            <span class="mono-sub">Curated Anime Merch</span>
          </div>
          <span class="preview-caption">Click to view live listing ↗</span>
        </a>
        """

    try:
        usd_to_inr = float(os.getenv("USD_TO_INR_RATE", "93.70"))
    except ValueError:
        usd_to_inr = 93.70
    eur_to_inr = 99.45
    eur_to_usd = 1.06

    default_cur = "INR" if (is_india or target_is_amazon_in or stored_cur == "INR") else "USD"
    has_real_savings = bool(
        stored_price is not None
        and stored_prev_price is not None
        and stored_prev_price > stored_price > 0
    )
    mrp_html = ""
    save_pill_html = ""
    callout_html = ""
    prev_attr = f"{stored_prev_price:.2f}" if has_real_savings else "0"
    if stored_price is not None:
        sym = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "CA$", "JPY": "¥", "INR": "₹"}.get(stored_cur, f"{stored_cur} ")
        if stored_cur == "INR":
            price_main_html = f"₹{stored_price:,.0f}"
            price_sub_html = "Verified India store price"
            if has_real_savings:
                save_amt = stored_prev_price - stored_price
                mrp_html = f'<span class="price-mrp" id="priceMrp">MRP ₹{stored_prev_price:,.0f}</span>'
                save_pill_html = f'<span class="save-pill" id="savePill">Save ₹{save_amt:,.0f} (-{int(round(stored_drop_pct))}%)</span>'
        elif is_india and stored_cur == "USD":
            inr_est = stored_price * usd_to_inr
            price_main_html = f"~₹{inr_est:,.0f}"
            price_sub_html = f"${stored_price:,.2f} USD · Approx. live rate"
            if has_real_savings:
                prev_inr = stored_prev_price * usd_to_inr
                save_inr = prev_inr - inr_est
                mrp_html = f'<span class="price-mrp" id="priceMrp">MRP ~₹{prev_inr:,.0f}</span>'
                save_pill_html = f'<span class="save-pill" id="savePill">Save ~₹{save_inr:,.0f} (-{int(round(stored_drop_pct))}%)</span>'
        elif is_india and stored_cur == "EUR":
            inr_est = stored_price * eur_to_inr
            price_main_html = f"~₹{inr_est:,.0f}"
            price_sub_html = f"€{stored_price:,.2f} EUR · Approx. live rate"
            if has_real_savings:
                prev_inr = stored_prev_price * eur_to_inr
                save_inr = prev_inr - inr_est
                mrp_html = f'<span class="price-mrp" id="priceMrp">MRP ~₹{prev_inr:,.0f}</span>'
                save_pill_html = f'<span class="save-pill" id="savePill">Save ~₹{save_inr:,.0f} (-{int(round(stored_drop_pct))}%)</span>'
        else:
            price_main_html = f"{sym}{stored_price:,.2f}"
            price_sub_html = f"Last verified {stored_cur} price"
            if has_real_savings:
                save_amt = stored_prev_price - stored_price
                mrp_html = f'<span class="price-mrp" id="priceMrp">MRP {sym}{stored_prev_price:,.2f}</span>'
                save_pill_html = f'<span class="save-pill" id="savePill">Save {sym}{save_amt:,.2f} (-{int(round(stored_drop_pct))}%)</span>'
        if has_real_savings:
            callout_html = (
                '<div class="discount-callout">'
                'Verified Discount · Shop here for live Amazon India UPI/Bank offers &amp; COD — zero ads'
                '</div>'
            )
        price_block_html = (
            f'<div class="price-box" id="priceBox" data-price-num="{stored_price:.2f}" '
            f'data-prev-num="{prev_attr}" data-drop-pct="{stored_drop_pct:.1f}" data-price-cur="{stored_cur}">'
            f'<div class="price-main-row">'
            f'<span class="price-main" id="priceMain">{price_main_html}</span>'
            f'{mrp_html}{save_pill_html}'
            f'</div>'
            f'<span class="price-sub" id="priceSub">{price_sub_html}</span>'
            f'{callout_html}'
            f'</div>'
        )
    elif is_unenriched_stub:
        price_block_html = (
            '<div class="price-box price-empty">'
            '<span class="price-main">Live price &amp; photos on Amazon India</span>'
            '<span class="price-sub">Verified Amazon product link · Stock, UPI &amp; COD options update live</span>'
            f'<a href="{safe_fallback_hub_url}" style="width:100%;margin-top:8px;font-size:0.8rem;font-weight:600;color:#a5b4fc;text-decoration:none;">'
            f'Or browse verified {safe_fallback_hub_label} →</a>'
            '</div>'
        )
    else:
        price_block_html = (
            '<div class="price-box price-empty">'
            '<span class="price-main">Check live price at store</span>'
            '<span class="price-sub">Opens verified product listing</span>'
            '</div>'
        )
    safe_page_url = _html.escape(f"{base}/p/{encoded_code}" if base else f"/p/{encoded_code}", quote=True)
    og_image_meta = (
        f'\n  <meta property="og:image" content="{safe_img_url}" />'
        if safe_img_url
        else ""
    )

    # Smart Merchant-Priority Ordering: Amazon ALWAYS first; secondary ordered by country
    displate_btn_html = f"""
        <!-- Displate Metal Poster -->
        <a class="merchant-row" href="{safe_displate_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:#06b6d4;color:#082f49;">DP</span>
          <span class="btn-text">
            <span class="btn-title">Metal Wall Poster (Displate)</span>
            <span class="btn-sub">20-Year Steel Canvas · Magnetic Wall Mount</span>
          </span>
          <span class="m-chev">→</span>
        </a>"""
    if target_is_amazon_in:
        global_opts_inner = "\n".join(
            s for s in (aliexpress_btn_html, displate_btn_html, shopee_btn_html) if s and s.strip()
        )
        global_more_html = (
            f'\n<details class="global-more">'
            f'<summary>Shipping outside India? Global options</summary>'
            f'<div class="global-more-body">{global_opts_inner}</div>'
            f'</details>'
            if global_opts_inner
            else ""
        )
        secondary_merchants_html = (
            f"{earnkaro_btn_html}\n{cuelinks_btn_html}\n{grabcash_btn_html}\n"
            f"{extrape_btn_html}\n{global_more_html}"
        )
    elif country in ("MY", "SG", "PH", "ID"):
        secondary_merchants_html = f"{shopee_btn_html}\n{aliexpress_btn_html}\n{impact_btn_html}\n{displate_btn_html}"
    elif is_india:
        secondary_merchants_html = f"{amazon_in_similar_html}\n{earnkaro_btn_html}\n{cuelinks_btn_html}\n{grabcash_btn_html}\n{extrape_btn_html}\n{aliexpress_btn_html}\n{displate_btn_html}"
    else:
        secondary_merchants_html = f"{impact_btn_html}\n{aliexpress_btn_html}\n{shopee_btn_html}\n{displate_btn_html}"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title} | Anime Merch &amp; Art Hub</title>
  <meta name="description" content="Explore official {safe_anime} merchandise, steel posters, and 4K wallpaper." />
  <meta property="og:site_name" content="Animanoizing" />
  <meta property="og:title" content="{safe_title}" />
  <meta property="og:description" content="Shop official {safe_anime} figures, metal posters &amp; download 4K wallpaper." />
  <meta property="og:url" content="{safe_page_url}" />
  <meta property="og:type" content="product" />{og_image_meta}{rich_price_meta}
  <meta property="product:availability" content="instock" />
  <meta name="twitter:card" content="summary_large_image" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet" />
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    :root {{
      --bg:      #09090b;
      --card:    #111114;
      --surface: #16161b;
      --hover:   #1c1c22;
      --border:  #27272a;
      --indigo:  #6366f1;
      --violet:  #8b5cf6;
      --emerald: #10b981;
      --text:    #f4f4f5;
      --sub:     #a1a1aa;
      --muted:   #71717a;
    }}
    body {{
      font-family: 'Inter', -apple-system, sans-serif;
      background:
        radial-gradient(640px 360px at 50% -40px, rgba(99,102,241,0.16), transparent 70%),
        var(--bg);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 18px 16px 52px;
    }}
    .topbar {{
      width: 100%;
      max-width: 980px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 18px;
      flex-wrap: wrap;
    }}
    .back-link {{
      color: var(--sub);
      text-decoration: none;
      font-size: 13px;
      font-weight: 500;
      padding: 7px 12px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--card);
      transition: background .15s, color .15s;
    }}
    .back-link:hover {{ background: var(--hover); color: var(--text); }}
    .topbar-right {{
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .trust-pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 11px;
      font-weight: 600;
      color: #6ee7b7;
      background: rgba(16,185,129,0.1);
      border: 1px solid rgba(16,185,129,0.28);
      padding: 6px 11px;
      border-radius: 999px;
    }}
    .trust-dot {{
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--emerald);
      box-shadow: 0 0 8px var(--emerald);
    }}
    .cur-toggle {{
      display: inline-flex;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 2px;
    }}
    .cur-btn {{
      border: none;
      background: transparent;
      color: var(--sub);
      font-size: 12px;
      font-weight: 600;
      padding: 4px 10px;
      border-radius: 999px;
      cursor: pointer;
      transition: background .15s, color .15s;
    }}
    .cur-btn.active {{
      background: linear-gradient(135deg, var(--indigo), var(--violet));
      color: #fff;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 20px;
      max-width: 980px;
      width: 100%;
      display: grid;
      grid-template-columns: 48% 52%;
      overflow: hidden;
      box-shadow: 0 28px 80px rgba(0,0,0,.6);
    }}
    .col-left {{
      padding: 24px;
      display: flex;
      flex-direction: column;
      justify-content: center;
      border-right: 1px solid var(--border);
      background: #0d0d11;
    }}
    .art-preview-link {{
      display: block;
      text-decoration: none;
      cursor: pointer;
    }}
    .art-stage {{
      position: relative;
      width: 100%;
      min-height: 360px;
      max-height: 460px;
      border-radius: 16px;
      overflow: hidden;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 18px;
      border: 1px solid rgba(255,255,255,0.06);
    }}
    .art-stage.studio {{
      background: #f4f4f5;
    }}
    .art-stage.dark {{
      background: #0d0d12;
    }}
    .art-stage img {{
      max-width: 100%;
      max-height: 420px;
      width: auto;
      height: auto;
      object-fit: contain;
      display: block;
      border-radius: 10px;
      transition: transform .25s ease;
    }}
    .art-preview-link:hover .art-stage img {{
      transform: scale(1.03);
    }}
    .art-monogram {{
      flex-direction: column;
      gap: 8px;
      background: linear-gradient(145deg, #16161f, #0d0d12);
    }}
    .mono-series {{
      font-family: 'Space Grotesk', sans-serif;
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--text);
      text-align: center;
    }}
    .mono-sub {{
      font-size: 12px;
      color: var(--sub);
      letter-spacing: .06em;
      text-transform: uppercase;
    }}
    .verified-pill {{
      position: absolute;
      top: 12px;
      left: 12px;
      font-size: 10px;
      font-weight: 700;
      letter-spacing: .08em;
      color: #6ee7b7;
      background: rgba(9,9,11,0.82);
      border: 1px solid rgba(16,185,129,0.4);
      padding: 4px 9px;
      border-radius: 999px;
    }}
    .preview-caption {{
      display: block;
      margin-top: 10px;
      text-align: center;
      font-size: 12px;
      color: var(--muted);
    }}
    .col-right {{
      padding: 28px 28px 26px;
      display: flex;
      flex-direction: column;
    }}
    .eyebrow {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: .09em;
      text-transform: uppercase;
      color: #a5b4fc;
      margin-bottom: 8px;
    }}
    .pin-title {{
      font-family: 'Space Grotesk', sans-serif;
      font-size: 1.55rem;
      font-weight: 700;
      line-height: 1.24;
      color: var(--text);
      margin-bottom: 14px;
    }}
    .price-box {{
      display: flex;
      align-items: baseline;
      gap: 10px;
      flex-wrap: wrap;
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--surface);
      border: 1px solid var(--border);
      margin-bottom: 18px;
    }}
    .price-main {{
      font-family: 'Space Grotesk', sans-serif;
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--text);
    }}
    .price-empty .price-main {{
      font-size: 1.05rem;
      color: var(--sub);
    }}
    .price-sub {{
      font-size: 12px;
      color: var(--muted);
    }}
    .options-grid {{
      display: flex;
      flex-direction: column;
      gap: 9px;
    }}
    .merchant-row {{
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--surface);
      border: 1px solid var(--border);
      text-decoration: none;
      color: var(--text);
      transition: background .15s, border-color .15s, transform .15s;
    }}
    .merchant-row:hover {{
      background: var(--hover);
      border-color: #3f3f46;
      transform: translateY(-1px);
    }}
    .merchant-row.primary {{
      border-color: rgba(99,102,241,0.55);
      background: linear-gradient(135deg, rgba(99,102,241,0.16), rgba(139,92,246,0.10));
      box-shadow: 0 0 0 1px rgba(99,102,241,0.18), 0 8px 24px rgba(99,102,241,0.16);
    }}
    .merchant-row.primary:hover {{
      border-color: rgba(129,140,248,0.85);
      background: linear-gradient(135deg, rgba(99,102,241,0.24), rgba(139,92,246,0.16));
    }}
    .m-badge {{
      width: 34px;
      height: 34px;
      border-radius: 9px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 11px;
      font-weight: 800;
      letter-spacing: .02em;
      flex-shrink: 0;
    }}
    .btn-text {{
      display: flex;
      flex-direction: column;
      text-align: left;
      min-width: 0;
      flex: 1;
    }}
    .btn-title {{
      font-weight: 600;
      font-size: 0.92rem;
      color: var(--text);
    }}
    .btn-sub {{
      font-size: 0.74rem;
      color: var(--sub);
      margin-top: 2px;
    }}
    .m-chev {{
      color: var(--muted);
      font-size: 15px;
      flex-shrink: 0;
    }}
    .btn-wallpaper-outline {{
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      margin-top: 6px;
      padding: 12px 14px;
      border-radius: 12px;
      border: 1px solid rgba(16,185,129,0.45);
      background: rgba(16,185,129,0.08);
      color: #6ee7b7;
      font-weight: 600;
      font-size: 0.9rem;
      text-decoration: none;
      transition: background .15s, border-color .15s;
    }}
    .price-main-row {{
      display: flex;
      align-items: baseline;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .price-mrp {{
      font-size: 0.9rem;
      color: var(--muted);
      text-decoration: line-through;
    }}
    .save-pill {{
      font-size: 0.72rem;
      font-weight: 700;
      color: #34d399;
      background: rgba(16,185,129,0.14);
      border: 1px solid rgba(16,185,129,0.35);
      padding: 2px 8px;
      border-radius: 999px;
      letter-spacing: 0.02em;
    }}
    .discount-callout {{
      margin-top: 8px;
      padding: 8px 10px;
      border-radius: 8px;
      background: rgba(99,102,241,0.10);
      border: 1px solid rgba(99,102,241,0.28);
      color: #c7d2fe;
      font-size: 0.76rem;
      line-height: 1.4;
    }}
    .global-more {{
      margin-top: 4px;
      border: 1px solid var(--border);
      border-radius: 12px;
      background: var(--surface);
      padding: 8px 12px;
    }}
    .global-more summary {{
      cursor: pointer;
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--sub);
      list-style: none;
    }}
    .global-more summary::-webkit-details-marker {{ display: none; }}
    .global-more-body {{
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin-top: 10px;
    }}
    .btn-wallpaper-outline:hover {{
      background: rgba(16,185,129,0.15);
      border-color: rgba(16,185,129,0.75);
    }}
    .ad-slot {{
      margin: 14px 0 4px;
      padding: 10px;
      border-radius: 12px;
      background: var(--surface);
      border: 1px dashed var(--border);
      text-align: center;
      min-height: 54px;
      overflow: hidden;
    }}
    .disclosure {{
      margin-top: 14px;
      font-size: .71rem;
      color: var(--muted);
      line-height: 1.45;
    }}
    footer {{
      margin-top: 22px;
      font-size: .74rem;
      color: var(--muted);
      text-align: center;
    }}
    @media (max-width: 780px) {{
      .card {{ grid-template-columns: 1fr; }}
      .col-left {{ border-right: none; border-bottom: 1px solid var(--border); padding: 18px; }}
      .art-stage {{ min-height: 260px; max-height: 360px; }}
      .col-right {{ padding: 20px 18px 22px; }}
      .pin-title {{ font-size: 1.32rem; }}
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
      <a class="back-link" href="https://animanoizing.pages.dev/">← Back to Animanoizing Deals</a>
      <a class="back-link" href="https://animanoizing.pages.dev/gallery/">🖼️ 4K Gallery</a>
    </div>
    <div class="topbar-right">
      <span class="trust-pill"><span class="trust-dot"></span>IN UPI · Global</span>
      <div class="cur-toggle" role="group" aria-label="Currency">
        <button class="cur-btn {'active' if default_cur == 'INR' else ''}" type="button" data-cur="INR">₹</button>
        <button class="cur-btn {'active' if default_cur == 'USD' else ''}" type="button" data-cur="USD">$</button>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="col-left">
      {preview_img_html}
    </div>
    <div class="col-right">
      <div class="eyebrow">🎌 {safe_anime}</div>
      <h1 class="pin-title">{safe_title}</h1>
      {price_block_html}
      <div class="options-grid">
        <!-- Option 1: Amazon Merch (ALWAYS first) -->
        <a class="merchant-row primary" href="{safe_amazon_cta}" rel="sponsored noopener" target="_blank">
          <span class="m-badge" style="background:linear-gradient(135deg,#6366f1,#8b5cf6);color:#fff;">AZ</span>
          <span class="btn-text">
            <span class="btn-title">{amazon_btn_title}</span>
            <span class="btn-sub">{amazon_btn_sub}</span>
          </span>
          <span class="m-chev">→</span>
        </a>
        {secondary_merchants_html}

        <!-- Free 4K Wallpaper -->
        <a class="btn-wallpaper-outline" href="{safe_wallpaper_cta}">
          ⬇️ Download 4K Wallpaper (Free)
        </a>
        {tg_btn_html}
      </div>

      {ad_slot_html}

      <p class="disclosure">
        #ad — As an Amazon Associate &amp; affiliate partner, we may earn commissions from qualifying purchases. Artwork curated for anime fans worldwide.
      </p>
    </div>
  </div>
  <footer>Animanoizing · Anime Art &amp; Merch Community</footer>
  <script>
    (function() {{
      var rateUsdInr = {usd_to_inr:.4f};
      var ratesToInr = {{USD: rateUsdInr, EUR: {eur_to_inr:.2f}, GBP: 118.50, CAD: 68.50, JPY: 0.62}};
      var ratesToUsd = {{USD: 1.0, EUR: {eur_to_usd:.2f}, GBP: 1.26, CAD: 0.73, JPY: 0.0066}};
      var syms = {{USD:'$',EUR:'€',GBP:'£',CAD:'CA$',JPY:'¥'}};
      var box = document.getElementById('priceBox');
      var mainEl = document.getElementById('priceMain');
      var subEl = document.getElementById('priceSub');
      var mrpEl = document.getElementById('priceMrp');
      var saveEl = document.getElementById('savePill');
      var btns = document.querySelectorAll('.cur-btn');
      function applyCur(cur) {{
        btns.forEach(function(b) {{ b.classList.toggle('active', b.getAttribute('data-cur') === cur); }});
        if (!box || !mainEl || !subEl) return;
        var num = parseFloat(box.getAttribute('data-price-num') || '0');
        var prev = parseFloat(box.getAttribute('data-prev-num') || '0');
        var dropPct = Math.round(parseFloat(box.getAttribute('data-drop-pct') || '0'));
        var stored = (box.getAttribute('data-price-cur') || 'USD').toUpperCase();
        if (!(num > 0)) return;
        var sym = syms[stored] || (stored + ' ');
        var hasPrev = prev > num;
        if (stored === 'INR') {{
          if (cur === 'USD') {{
            var usdVal = num / rateUsdInr;
            mainEl.textContent = '~$' + usdVal.toFixed(2);
            subEl.textContent = '₹' + Math.round(num).toLocaleString('en-IN') + ' INR · Approx. live rate';
            if (hasPrev && mrpEl && saveEl) {{
              var prevUsd = prev / rateUsdInr;
              mrpEl.textContent = 'MRP ~$' + prevUsd.toFixed(2);
              saveEl.textContent = 'Save ~$' + (prevUsd - usdVal).toFixed(2) + (dropPct > 0 ? ' (-' + dropPct + '%)' : '');
            }}
          }} else {{
            mainEl.textContent = '₹' + Math.round(num).toLocaleString('en-IN');
            subEl.textContent = 'Verified India store price';
            if (hasPrev && mrpEl && saveEl) {{
              mrpEl.textContent = 'MRP ₹' + Math.round(prev).toLocaleString('en-IN');
              saveEl.textContent = 'Save ₹' + Math.round(prev - num).toLocaleString('en-IN') + (dropPct > 0 ? ' (-' + dropPct + '%)' : '');
            }}
          }}
          return;
        }}
        if (cur === 'INR' && ratesToInr[stored]) {{
          var inr = Math.round(num * ratesToInr[stored]);
          mainEl.textContent = '~₹' + inr.toLocaleString('en-IN');
          subEl.textContent = sym + num.toFixed(2) + ' ' + stored + ' · Approx. live rate';
          if (hasPrev && mrpEl && saveEl) {{
            var prevInr = Math.round(prev * ratesToInr[stored]);
            mrpEl.textContent = 'MRP ~₹' + prevInr.toLocaleString('en-IN');
            saveEl.textContent = 'Save ~₹' + Math.max(0, prevInr - inr).toLocaleString('en-IN') + (dropPct > 0 ? ' (-' + dropPct + '%)' : '');
          }}
        }} else if (cur === 'USD' && stored !== 'USD' && ratesToUsd[stored]) {{
          var usd = num * ratesToUsd[stored];
          mainEl.textContent = '~$' + usd.toFixed(2);
          subEl.textContent = sym + num.toFixed(2) + ' ' + stored + ' · Approx. live rate';
          if (hasPrev && mrpEl && saveEl) {{
            var pUsd = prev * ratesToUsd[stored];
            mrpEl.textContent = 'MRP ~$' + pUsd.toFixed(2);
            saveEl.textContent = 'Save ~$' + (pUsd - usd).toFixed(2) + (dropPct > 0 ? ' (-' + dropPct + '%)' : '');
          }}
        }} else {{
          mainEl.textContent = sym + num.toFixed(2);
          subEl.textContent = 'Last verified ' + stored + ' price';
          if (hasPrev && mrpEl && saveEl) {{
            mrpEl.textContent = 'MRP ' + sym + prev.toFixed(2);
            saveEl.textContent = 'Save ' + sym + (prev - num).toFixed(2) + (dropPct > 0 ? ' (-' + dropPct + '%)' : '');
          }}
        }}
      }}
      btns.forEach(function(b) {{
        b.addEventListener('click', function() {{
          var cur = b.getAttribute('data-cur');
          try {{ localStorage.setItem('anim_cur', cur); }} catch(e) {{}}
          applyCur(cur);
        }});
      }});
      try {{
        var saved = localStorage.getItem('anim_cur');
        if (saved === 'INR' || saved === 'USD') {{
          applyCur(saved);
        }} else {{
          var tz = (Intl.DateTimeFormat().resolvedOptions().timeZone || '');
          if (tz === 'Asia/Kolkata' || tz === 'Asia/Calcutta') applyCur('INR');
        }}
      }} catch(e) {{}}
    }})();
  </script>
</body>
</html>"""
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route('/dl/<code>')
def wallpaper_download_page(code):
    """
    4K Wallpaper Download Interstitial with ad slot, short countdown, and merch CTA.
    Monetizes wallpaper-only traffic that previously bounced or bypassed ads.
    """
    import html as _html
    from flask import request
    import config as _cfg

    try:
        from database import get_tracked_link_data
        link_data = get_tracked_link_data(code)
        target_amazon_url = link_data.get("target_url", "")
        anime_name = link_data.get("anime_name", "Anime")
        title = link_data.get("title", "4K Anime Wallpaper")
        image_url = link_data.get("image_url", "")
    except Exception:
        target_amazon_url = ""
        anime_name = "Anime"
        title = "4K Anime Wallpaper"
        image_url = ""

    safe_anime = _html.escape(anime_name or "Anime", quote=True)
    safe_title = _html.escape(title or "4K Anime Wallpaper", quote=True)
    safe_img_url = _html.escape(image_url, quote=True) if image_url and image_url.startswith(("http://", "https://")) else ""
    wait_sec = max(0, min(15, int(getattr(_cfg, "BRIDGE_DOWNLOAD_WAIT_SEC", 3))))

    country = get_visitor_country(request)
    try:
        from pinterest_analytics import record_bridge_visit, is_bot_user_agent
        ua = request.headers.get("User-Agent", "")
        if not is_bot_user_agent(ua):
            record_bridge_visit(code, anime_name, title, ua, request.referrer or "", country=country)
    except Exception as e:
        logger.debug(f"[KeepAlive] /dl/ record_bridge_visit failed: {e}")

    _notify_bridge_or_ad_view(request, code, anime_name, title, page_label="4K Download")

    import urllib.parse as _urlparse
    encoded_code = _urlparse.quote(code, safe="")
    base = (getattr(_cfg, "APP_BASE_URL", "") or "").rstrip("/")
    is_india = (country == "IN")
    amazon_cta = (
        f"{base}/r/{encoded_code}?m=amazon_in" if (base and is_india)
        else (f"{base}/r/{encoded_code}?m=amazon_us" if base else (target_amazon_url or "https://www.amazon.com"))
    )
    safe_amazon_cta = _html.escape(amazon_cta, quote=True)
    from amazon_search import build_displate_url, build_aliexpress_involve_url
    raw_displate = build_displate_url(anime_name=anime_name, title=title)
    displate_cta = f"{base}/r/{encoded_code}?m=displate" if base else raw_displate
    safe_displate_cta = _html.escape(displate_cta, quote=True)

    raw_aliexpress = build_aliexpress_involve_url(anime_name=anime_name, title=title)
    aliexpress_btn_html = ""
    if raw_aliexpress:
        ali_href = _html.escape(f"{base}/r/{encoded_code}?m=aliexpress" if base else raw_aliexpress, quote=True)
        aliexpress_btn_html = (
            f'<a class="btn btn-aliexpress" href="{ali_href}" rel="sponsored noopener" target="_blank">'
            f'🛍️ Shop {safe_anime} on AliExpress (Global)</a>'
        )

    from involve_asia import get_shopee_country_offer
    shopee_key, shopee_label, raw_shopee = get_shopee_country_offer(country)
    shopee_btn_html = ""
    if raw_shopee:
        sh_href = _html.escape(f"{base}/r/{encoded_code}?m={shopee_key}" if base else raw_shopee, quote=True)
        shopee_btn_html = (
            f'<a class="btn btn-shopee" href="{sh_href}" rel="sponsored noopener" target="_blank">'
            f'🧡 Shop on {_html.escape(shopee_label)}</a>'
        )

    ad_slot_html = _build_ad_slot_html(_cfg, base=base, code=encoded_code)

    dl_href = safe_img_url or safe_amazon_cta
    preview_html = (
        f'<a class="art-preview" href="{dl_href}" target="_blank" rel="noopener"><img src="{safe_img_url}" alt="{safe_title}" /></a>'
        if safe_img_url else ""
    )

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Download {safe_title} | 4K Anime Wallpaper</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Inter', -apple-system, sans-serif;
      background: radial-gradient(640px 360px at 50% -40px, rgba(99,102,241,0.16), transparent 70%), #09090b;
      color: #f4f4f5;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 24px 16px 48px;
    }}
    .card {{
      background: #111114;
      border: 1px solid #27272a;
      border-radius: 20px;
      max-width: 480px;
      width: 100%;
      overflow: hidden;
      box-shadow: 0 28px 80px rgba(0,0,0,.65);
    }}
    .hdr {{
      background: #16161b;
      border-bottom: 1px solid #27272a;
      padding: 10px 20px;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: .08em;
      text-transform: uppercase;
      color: #6ee7b7;
      display: flex;
      justify-content: space-between;
    }}
    .art-preview {{ display: block; width: 100%; max-height: 300px; overflow: hidden; background: #0d0d12; cursor: pointer; }}
    .art-preview img {{ width: 100%; height: 100%; object-fit: cover; display: block; transition: transform .25s ease; }}
    .art-preview:hover img {{ transform: scale(1.03); }}
    .body {{ padding: 22px 20px 26px; text-align: center; }}
    h1 {{ font-size: 1.25rem; font-weight: 700; margin-bottom: 8px; color: #f4f4f5; }}
    .sub {{ font-size: .85rem; color: #a1a1aa; margin-bottom: 16px; }}
    .ad-slot {{
      margin: 14px 0;
      padding: 10px;
      border-radius: 12px;
      background: #16161b;
      border: 1px dashed #27272a;
      min-height: 60px;
      overflow: hidden;
    }}
    .btn {{
      display: block;
      width: 100%;
      padding: 13px 16px;
      border-radius: 12px;
      font-weight: 600;
      font-size: .94rem;
      text-decoration: none;
      color: #f4f4f5;
      margin-top: 10px;
      border: 1px solid #27272a;
      background: #16161b;
    }}
    .btn:hover {{ background: #1c1c22; }}
    .btn-dl {{ background: linear-gradient(135deg, #10b981, #059669); border-color: transparent; color: #fff; font-weight: 700; }}
    .btn-dl.disabled {{ opacity: 0.6; pointer-events: none; }}
    .btn-merch {{ background: linear-gradient(135deg, #6366f1, #8b5cf6); border-color: transparent; color: #fff; font-weight: 700; }}
    .btn-displate, .btn-aliexpress, .btn-shopee {{ background: #16161b; border-color: #27272a; color: #f4f4f5; }}
    .btn-ad-direct {{
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 13px 16px;
      border-radius: 12px;
      text-decoration: none;
      color: #f4f4f5;
      text-align: left;
      margin-top: 10px;
      background: #16161b;
      border: 1px solid #27272a;
    }}
    .btn-ad-direct .icon {{ font-size: 22px; }}
    .btn-ad-direct .btn-text {{ display: flex; flex-direction: column; }}
    .btn-ad-direct .btn-title {{ font-weight: 800; font-size: .95rem; }}
    .btn-ad-direct .btn-sub {{ font-size: .75rem; opacity: 0.88; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="hdr"><span>🎌 {safe_anime}</span><span>4K WALLPAPER</span></div>
    {preview_html}
    <div class="body">
      <h1>{safe_title}</h1>
      <p class="sub">Preparing your full-resolution wallpaper…</p>
      {ad_slot_html}
      <a id="dl-btn" class="btn btn-dl {'disabled' if wait_sec > 0 else ''}" href="{dl_href}" download rel="noopener">
        {'⏳ Unlocking 4K Download in ' + str(wait_sec) + 's…' if wait_sec > 0 else '⬇️ Download 4K Wallpaper Now'}
      </a>
      {shopee_btn_html}
      <a class="btn btn-merch" href="{safe_amazon_cta}" rel="sponsored noopener" target="_blank">
        🛒 Shop {safe_anime} Figures &amp; Merch
      </a>
      {aliexpress_btn_html}
      <a class="btn btn-displate" href="{safe_displate_cta}" rel="sponsored noopener" target="_blank">
        🖼️ Metal Wall Poster (Displate)
      </a>
    </div>
  </div>
  <script>
    (function() {{
      var sec = {wait_sec};
      var btn = document.getElementById('dl-btn');
      if (!btn || sec <= 0) return;
      var t = setInterval(function() {{
        sec -= 1;
        if (sec <= 0) {{
          clearInterval(t);
          btn.classList.remove('disabled');
          btn.textContent = '⬇️ Download 4K Wallpaper Now';
        }} else {{
          btn.textContent = '⏳ Unlocking 4K Download in ' + sec + 's…';
        }}
      }}, 1000);
    }})();
  </script>
</body>
</html>"""
    return page_html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route('/feed.xml')
def rss_feed_route():
    """
    Public master RSS 2.0 feed of the latest curated anime pins (unlimited, 0 credits).
    Connected directly to Pinterest Auto-Publish RSS (up to 200 Pins/day).
    """
    import config as _cfg
    from rss_feeds import build_rss_xml

    base = (getattr(_cfg, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    rss_xml, _ = build_rss_xml(base_url=base, genre="", limit=30)
    return rss_xml, 200, {"Content-Type": "application/rss+xml; charset=utf-8"}


@app.route('/feed/drops.xml')
def rss_drops_feed_route():
    """Public RSS 2.0 feed containing only verified price drops (15%+ off)."""
    import config as _cfg
    from rss_feeds import build_drops_rss_xml

    base = (getattr(_cfg, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    rss_xml, _ = build_drops_rss_xml(base_url=base, limit=30)
    return rss_xml, 200, {"Content-Type": "application/rss+xml; charset=utf-8"}


@app.route('/sitemap.xml')
def sitemap_xml_route():
    """Public XML sitemap for search engines."""
    import config as _cfg
    from seo_routes import build_sitemap_xml

    base = (getattr(_cfg, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    return build_sitemap_xml(base), 200, {"Content-Type": "application/xml; charset=utf-8"}


@app.route('/robots.txt')
def robots_txt_route():
    """Public robots.txt allowing crawling of pages/feeds and disallowing /api/."""
    import config as _cfg
    from seo_routes import build_robots_txt

    base = (getattr(_cfg, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    return build_robots_txt(base), 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.route('/feed/<genre>.xml')
def rss_genre_feed_route(genre):
    """Niche multi-board RSS 2.0 feed for a specific anime genre (e.g., /feed/shonen.xml)."""
    import config as _cfg
    from rss_feeds import SUPPORTED_GENRES, build_rss_xml

    g = (genre or "").strip().lower()
    if g not in SUPPORTED_GENRES:
        return "Unknown RSS genre", 404
    base = (getattr(_cfg, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    rss_xml, _ = build_rss_xml(base_url=base, genre=g, limit=30)
    return rss_xml, 200, {"Content-Type": "application/rss+xml; charset=utf-8"}


@app.route('/privacy')
@app.route('/animanoizing/privacy')
def privacy_policy_route():
    """Public Privacy Policy page (required for Pinterest Developer App review)."""
    privacy_html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Privacy Policy | Animanoizing</title>
  <style>
    body {
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif;
      background: #0b0b12;
      color: #f0f0f8;
      margin: 0;
      padding: 40px 20px;
      line-height: 1.65;
    }
    .wrap {
      max-width: 720px;
      margin: 0 auto;
      background: #151522;
      border: 1px solid rgba(255,255,255,0.08);
      border-radius: 16px;
      padding: 32px;
    }
    h1 { margin-top: 0; font-size: 1.75rem; color: #fff; }
    h2 { font-size: 1.1rem; color: #a5b4fc; margin-top: 24px; }
    p, li { color: #c7c7dc; font-size: 0.95rem; }
    a { color: #60a5fa; }
    .meta { font-size: 0.85rem; color: #8c8ca6; margin-bottom: 20px; }
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Privacy Policy — Animanoizing</h1>
    <p class="meta">Last updated: December 19, 2026</p>

    <p>Animanoizing is a personal content publishing and analytics tool used exclusively by its owner to schedule anime artwork posts, organize boards, and review account performance metrics on Pinterest.</p>

    <h2>1. Information We Access</h2>
    <p>When authorized by the account owner via OAuth, this application accesses only the owner's own Pinterest account data:</p>
    <ul>
      <li>Basic profile information (<code>user_accounts:read</code>)</li>
      <li>Boards and Pins owned by the account (<code>boards:read</code>, <code>boards:write</code>, <code>pins:read</code>, <code>pins:write</code>)</li>
      <li>Account-level analytics and reporting metrics (<code>ads:read</code> where applicable)</li>
    </ul>

    <h2>2. How We Use Information</h2>
    <p>All accessed data is used solely to publish original curated anime content to the owner's own boards and monitor post performance. We do not access other users' Pinterest data, and we do not sell, rent, or share personal information with third parties.</p>

    <h2>3. Visitor Analytics &amp; Affiliate Links</h2>
    <p>When visitors open our showcase or wallpaper pages, basic non-personally-identifiable telemetry (timestamp, approximate country code, HTTP referrer, and user agent) is logged to measure traffic and prevent automated abuse. Outbound product links may be affiliate links (such as Amazon Associates or Involve Asia).</p>

    <h2>4. Data Retention &amp; Revocation</h2>
    <p>OAuth access tokens are stored securely and may be revoked at any time from your Pinterest account settings under <em>Apps &amp; Permissions</em>.</p>

    <h2>5. Contact</h2>
    <p>For questions about this privacy policy or data requests, contact the site owner via <a href="https://in.pinterest.com/muthelyrics/">in.pinterest.com/muthelyrics</a>.</p>
  </div>
</body>
</html>"""
    return privacy_html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route('/verify_public/<pin_id>')
def verify_pin_public_route(pin_id):
    """
    🔍 Ghost Pin Inspector — checks if a Pinterest pin is publicly visible.
    Usage: GET /verify_public/<pin_id>
    Returns JSON with visibility status.
    """
    try:
        from ghost_pin_checker import check_pin_by_id
        result = check_pin_by_id(pin_id, expected_title="")
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e), "pin_id": pin_id}), 500


def _notify_telegram_admin_async(text: str):
    """Sends a quick admin notification via Telegram Bot API in a background thread."""
    def _send():
        try:
            import requests as _req
            token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "").strip()
            if token and chat_id:
                _req.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": text},
                    timeout=8,
                )
        except Exception as e:
            logger.debug(f"[KeepAlive] Admin TG notify failed: {e}")

    Thread(target=_send, daemon=True).start()


def _render_da_oauth_html(title: str, body: str, ok: bool) -> str:
    import html
    color = "#22c55e" if ok else "#ef4444"
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title></head>"
        "<body style='font-family:system-ui,sans-serif;background:#0f172a;color:#f8fafc;"
        "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:16px'>"
        "<div style='max-width:460px;background:#1e293b;border-radius:14px;padding:28px;"
        f"border:1px solid {color};text-align:center'>"
        f"<h2 style='margin-top:0;color:{color}'>{html.escape(title)}</h2>"
        f"<p style='line-height:1.5;color:#cbd5e1'>{html.escape(body)}</p>"
        "</div></body></html>"
    )


@app.route('/da-callback')
def deviantart_oauth_callback():
    """
    One-tap DeviantArt OAuth2 PKCE callback triggered from /da_auth in Telegram.
    Exchanges authorization code for tokens, persists them to SQLite + JSONBin,
    clears any DeviantArt circuit breaker, and notifies Telegram admin.
    """
    from flask import request
    err = request.args.get("error", "").strip()
    if err:
        desc = request.args.get("error_description", err).strip()
        _notify_telegram_admin_async(f"❌ DeviantArt authorization failed: {desc}")
        return _render_da_oauth_html("DeviantArt Auth Failed", desc, ok=False), 400

    code = request.args.get("code", "").strip()
    state = request.args.get("state", "").strip()
    if not code or not state:
        return _render_da_oauth_html(
            "Invalid Request",
            "Missing OAuth code or state. Please run /da_auth in Telegram and try again.",
            ok=False,
        ), 400

    from deviantart_uploader import consume_deviantart_oauth_state, exchange_deviantart_code
    state_data = consume_deviantart_oauth_state(state)
    if not state_data:
        return _render_da_oauth_html(
            "Session Expired",
            "This authorization link expired or was already used. Run /da_auth in Telegram for a fresh link.",
            ok=False,
        ), 400

    ok, info = exchange_deviantart_code(
        code=code,
        code_verifier=state_data["verifier"],
        redirect_uri=state_data["redirect_uri"],
    )
    if ok:
        _notify_telegram_admin_async(
            f"✅ DeviantArt re-authorized as @{info}!\nTokens saved to DB + JSONBin and circuit breaker cleared."
        )
        return _render_da_oauth_html(
            "DeviantArt Authorized!",
            f"Connected as @{info}. Tokens are saved and synced. You can close this tab and return to Telegram.",
            ok=True,
        ), 200

    _notify_telegram_admin_async(f"❌ DeviantArt token exchange failed: {info}")
    return _render_da_oauth_html("DeviantArt Token Exchange Failed", info, ok=False), 400


def _check_sync_auth(req):
    """Validate SYNC_API_TOKEN via Authorization: Bearer or X-Sync-Token."""
    import hmac
    from flask import jsonify

    expected_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
    if not expected_token:
        return False, (jsonify({"ok": False, "error": "SYNC_API_TOKEN not configured"}), 503)

    auth_header = (req.headers.get("Authorization") or "").strip()
    supplied_token = (
        auth_header[7:].strip()
        if auth_header.lower().startswith("bearer ")
        else (req.headers.get("X-Sync-Token") or "").strip()
    )
    if not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
        return False, (jsonify({"ok": False, "error": "Unauthorized"}), 401)
    return True, None


def _render_deals_page(genre: str = ""):
    """
    Shared renderer for /deals and niche /deals/<genre> pages served live from
    tracked_links, with single non-collapsing ad slot and geo-routed /r/<code> links.
    """
    import html as _html
    import urllib.parse as _up
    from rss_feeds import SUPPORTED_GENRES, classify_pin_genre

    g_filter = (genre or "").strip().lower()
    if g_filter and g_filter not in SUPPORTED_GENRES:
        return "Genre not found", 404, {"Content-Type": "text/plain; charset=utf-8"}

    base = (os.environ.get("APP_BASE_URL") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    from catalog_policy import EXCLUDED_LEGACY_CODES

    rows = []
    fetch_limit = 200 if g_filter else 40
    try:
        from database import _get_conn
        with _get_conn() as conn:
            try:
                rows = conn.execute(
                    "SELECT code, anime_name, title, image_url, last_price, "
                    "COALESCE(is_price_drop, 0), COALESCE(drop_pct, 0), COALESCE(price_currency, ''), "
                    "prev_price "
                    "FROM tracked_links "
                    "WHERE target_url IS NOT NULL AND target_url != '' "
                    "ORDER BY is_price_drop DESC, COALESCE(last_checked_at, '') DESC, id DESC "
                    "LIMIT ?",
                    (fetch_limit,),
                ).fetchall()
            except Exception:
                try:
                    rows = conn.execute(
                        "SELECT code, anime_name, title, image_url, last_price, "
                        "COALESCE(is_price_drop, 0), COALESCE(drop_pct, 0), COALESCE(price_currency, ''), "
                        "NULL "
                        "FROM tracked_links "
                        "WHERE target_url IS NOT NULL AND target_url != '' "
                        "ORDER BY is_price_drop DESC, COALESCE(last_checked_at, '') DESC, id DESC "
                        "LIMIT ?",
                        (fetch_limit,),
                    ).fetchall()
                except Exception:
                    rows = conn.execute(
                        "SELECT code, anime_name, title, image_url, NULL, 0, 0, '', NULL "
                        "FROM tracked_links "
                        "WHERE target_url IS NOT NULL AND target_url != '' "
                        "ORDER BY id DESC LIMIT ?",
                        (fetch_limit,),
                    ).fetchall()
    except Exception:
        rows = []

    try:
        import config as _cfg
        ad_slot = _build_ad_slot_html(_cfg, base=base, code="")
    except Exception:
        ad_slot = ""

    cards = []
    for r in rows:
        code = str(r[0] or "").strip()
        if not code or code in EXCLUDED_LEGACY_CODES:
            continue
        raw_anime = str(r[1] or "Anime")
        raw_title = str(r[2] or "Anime Merch")
        if g_filter and classify_pin_genre(raw_anime, raw_title) != g_filter:
            continue
        anime = _html.escape(raw_anime)
        title = _html.escape(raw_title[:90])
        img_url = str(r[3] or "").strip()
        last_price = r[4]
        is_drop = bool(r[5])
        drop_pct = float(r[6] or 0)
        cur_code = str(r[7] if len(r) > 7 and r[7] else "INR").strip().upper()
        prev_price = float(r[8]) if (len(r) > 8 and r[8] is not None and float(r[8]) > 0) else None
        sym_map = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£", "CAD": "CA$", "JPY": "¥"}
        price_prefix = sym_map.get(cur_code, f"{cur_code} ")
        safe_href = _html.escape(f"{base}/r/{_up.quote(code, safe='')}", quote=True)
        price_val = float(last_price) if (last_price is not None and float(last_price) > 0) else 0.0
        has_mrp = bool(prev_price is not None and price_val > 0 and prev_price > price_val)
        save_amt = (prev_price - price_val) if has_mrp else 0.0
        effective_drop = drop_pct if drop_pct > 0 else (round((save_amt / prev_price) * 100.0) if has_mrp else 0)
        badge = (
            f"<span class='badge drop'>-{int(round(effective_drop))}%</span>"
            if (has_mrp or (is_drop and effective_drop >= 10))
            else "<span class='badge ok'>VERIFIED</span>"
        )
        if price_val > 0:
            fmt_cur = f"{price_val:,.0f}" if cur_code == "INR" else f"{price_val:,.2f}"
            mrp_part = ""
            save_part = ""
            if has_mrp:
                fmt_prev = f"{prev_price:,.0f}" if cur_code == "INR" else f"{prev_price:,.2f}"
                fmt_save = f"{save_amt:,.0f}" if cur_code == "INR" else f"{save_amt:,.2f}"
                mrp_part = f"<span class='mrp'>{_html.escape(price_prefix)}{fmt_prev}</span>"
                save_part = f"<span class='save-tag'>Save {_html.escape(price_prefix)}{fmt_save}</span>"
            price_html = f"<div class='price-row'><span class='price'>{_html.escape(price_prefix)}{fmt_cur}</span>{mrp_part}{save_part}</div>"
        else:
            price_html = "<div class='price-row'><span class='price-check'>Check live price →</span></div>"
        is_studio = "m.media-amazon.com" in img_url.lower()
        thumb_cls = "thumb studio" if is_studio else "thumb"
        img_html = (
            f"<div class='{thumb_cls}'><img src='{_html.escape(img_url, quote=True)}' alt='{title}' loading='lazy'></div>"
            if img_url.startswith(("http://", "https://"))
            else "<div class='thumb placeholder'>🎌</div>"
        )
        cards.append(
            f"<a class='deal-card' href='{safe_href}' rel='sponsored noopener' target='_blank'>"
            f"{img_html}<div class='meta'><div class='top'><span class='anime'>{anime}</span>{badge}</div>"
            f"<div class='title'>{title}</div>{price_html}</div></a>"
        )
        if len(cards) >= 24:
            break

    genre_pills = [
        f"<a class='pill {'active' if not g_filter else ''}' href='{_html.escape(base, quote=True)}/deals'>All</a>"
    ]
    for g in SUPPORTED_GENRES:
        active = "active" if g_filter == g else ""
        genre_pills.append(
            f"<a class='pill {active}' href='{_html.escape(base, quote=True)}/deals/{g}'>{g.capitalize()}</a>"
        )
    pills_html = "\n".join(genre_pills)
    heading = (
        f"Verified {g_filter.capitalize()} Anime Merch &amp; Price Drops"
        if g_filter
        else "Verified Anime Merch &amp; Price Drops"
    )
    grid_html = "\n".join(cards) if cards else "<p class='empty'>No verified deals synced for this category yet.</p>"
    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Animanoizing — {heading}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet" />
  <style>
    :root {{ --bg: #09090b; --card: #121216; --surface: #18181f; --border: #27272f; --text: #f4f4f5; --muted: #a1a1aa; --accent: #6366f1; --accent2: #8b5cf6; --ok: #34d399; }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif; background: radial-gradient(circle at 20% 0%, rgba(99,102,241,0.12), transparent 40%), var(--bg); color: var(--text); min-height: 100vh; padding: 22px 16px 60px; }}
    .wrap {{ max-width: 1120px; margin: 0 auto; }}
    .topbar {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding-bottom: 16px; border-bottom: 1px solid var(--border); margin-bottom: 24px; }}
    .brand {{ font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 1.05rem; color: var(--text); text-decoration: none; letter-spacing: -0.02em; }}
    .nav-links {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
    .nav-link {{ font-size: 0.8rem; font-weight: 600; color: var(--muted); text-decoration: none; padding: 6px 12px; border-radius: 999px; border: 1px solid var(--border); background: var(--card); }}
    .nav-link:hover {{ color: var(--text); border-color: var(--accent); }}
    .cur-pill {{ font-size: 0.74rem; font-weight: 700; color: #c7d2fe; background: rgba(99,102,241,0.16); border: 1px solid rgba(99,102,241,0.35); padding: 5px 10px; border-radius: 999px; }}
    header {{ text-align: center; margin-bottom: 18px; }}
    h1 {{ font-family: 'Space Grotesk', sans-serif; font-size: 1.95rem; letter-spacing: -0.025em; margin-bottom: 8px; }}
    .sub {{ color: var(--muted); font-size: 0.94rem; }}
    .pills {{ display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin: 18px 0 20px; }}
    .pill {{ text-decoration: none; font-size: 0.78rem; font-weight: 600; color: var(--muted); background: var(--card); border: 1px solid var(--border); padding: 6px 13px; border-radius: 999px; transition: border-color .15s, color .15s; }}
    .pill.active, .pill:hover {{ background: linear-gradient(135deg, var(--accent), var(--accent2)); color: #fff; border-color: transparent; }}
    .ad-slot {{ margin: 14px auto 24px; max-width: 728px; padding: 10px; border-radius: 12px; background: var(--card); border: 1px dashed var(--border); text-align: center; min-height: 50px; overflow: hidden; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(235px, 1fr)); gap: 16px; }}
    .deal-card {{ display: flex; flex-direction: column; text-decoration: none; color: inherit; background: var(--card); border: 1px solid var(--border); border-radius: 16px; overflow: hidden; transition: transform .15s ease, border-color .15s ease; }}
    .deal-card:hover {{ transform: translateY(-2px); border-color: rgba(99,102,241,0.6); }}
    .thumb {{ width: 100%; height: 210px; background: var(--surface); display: flex; align-items: center; justify-content: center; overflow: hidden; }}
    .thumb.studio {{ background: #f4f4f5; padding: 12px; }}
    .thumb img {{ width: 100%; height: 100%; object-fit: cover; }}
    .thumb.studio img {{ object-fit: contain; }}
    .thumb.placeholder {{ font-size: 2rem; }}
    .meta {{ padding: 14px; display: flex; flex-direction: column; gap: 7px; flex: 1; }}
    .top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
    .badge {{ font-size: 0.68rem; font-weight: 700; padding: 3px 8px; border-radius: 999px; letter-spacing: .03em; }}
    .badge.ok {{ background: rgba(16,185,129,0.14); color: var(--ok); }}
    .badge.drop {{ background: rgba(239,68,68,0.18); color: #f87171; }}
    .anime {{ font-size: 0.72rem; color: #a5b4fc; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }}
    .title {{ font-size: 0.88rem; color: var(--text); line-height: 1.38; font-weight: 500; }}
    .price-row {{ margin-top: auto; padding-top: 6px; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }}
    .price {{ font-family: 'Space Grotesk', sans-serif; font-size: 1.05rem; font-weight: 700; color: #fff; }}
    .mrp {{ font-size: 0.76rem; color: var(--muted); text-decoration: line-through; }}
    .save-tag {{ font-size: 0.68rem; font-weight: 700; color: var(--ok); background: rgba(16,185,129,0.12); padding: 2px 6px; border-radius: 6px; }}
    .price-check {{ font-size: 0.8rem; color: var(--muted); font-weight: 500; }}
    .empty {{ text-align: center; color: var(--muted); grid-column: 1 / -1; padding: 44px 0; }}
    footer {{ text-align: center; margin-top: 38px; padding-top: 20px; border-top: 1px solid var(--border); color: var(--muted); font-size: 0.78rem; line-height: 1.7; }}
    footer a {{ color: #a5b4fc; text-decoration: none; margin: 0 8px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <nav class="topbar">
      <a class="brand" href="https://animanoizing.pages.dev/">Animanoizing</a>
      <div class="nav-links">
        <a class="nav-link" href="https://animanoizing.pages.dev/">← Deals Hub</a>
        <a class="nav-link" href="https://animanoizing.pages.dev/gallery/">🖼️ 4K Gallery</a>
        <span class="cur-pill">₹ INR Default</span>
      </div>
    </nav>
    <header>
      <h1>{heading}</h1>
      <p class="sub">Auto-checked for stock and verified MRP savings. Zero ads, direct store links.</p>
    </header>
    <div class="pills">{pills_html}</div>
    {ad_slot}
    <div class="grid">{grid_html}</div>
    <footer>
      <p>#ad — As an Amazon Associate &amp; affiliate partner, we may earn from qualifying purchases.</p>
      <p><a href="https://animanoizing.pages.dev/">Deals Hub</a> · <a href="https://animanoizing.pages.dev/gallery/">4K Gallery</a> · <a href="{_html.escape(base, quote=True)}/feed.xml">RSS Feed</a> · <a href="{_html.escape(base, quote=True)}/feed/drops.xml">Drops RSS</a> · <a href="{_html.escape(base, quote=True)}/privacy">Privacy</a></p>
    </footer>
  </div>
</body>
</html>"""
    return page_html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route('/deals')
def deals_page():
    return _render_deals_page("")


@app.route('/deals/<genre>')
def deals_genre_page(genre):
    return _render_deals_page(genre)


@app.route('/api/public_gallery', methods=['GET'])
def api_public_gallery():
    """
    Public read-only aggregated gallery of permanent anime artwork URLs across
    all connected syndication tables and tracked_links.
    Never returns tokens, IPs, or local filesystem paths.
    """
    import hashlib
    from flask import request, jsonify

    try:
        limit = max(1, min(60, int(request.args.get("limit", "36"))))
    except ValueError:
        limit = 36
    try:
        offset = max(0, int(request.args.get("offset", "0")))
    except ValueError:
        offset = 0

    base = (
        os.environ.get("APP_BASE_URL")
        or "https://pinterest-automation-bot.onrender.com"
    ).strip().rstrip("/")

    def _is_permanent_url(u: str) -> bool:
        if not u or not isinstance(u, str):
            return False
        s = u.strip()
        if not s.startswith(("http://", "https://")):
            return False
        low = s.lower()
        return not any(bad in low for bad in ("api.telegram.org", "localhost", "127.0.0.1"))

    def _norm_img_key(u: str) -> str:
        s = (u or "").strip().split("?", 1)[0].rstrip("/").lower()
        return s

    from catalog_policy import EXCLUDED_LEGACY_CODES

    _canonical_series = {
        "attack on titan": "Attack on Titan",
        "jujutsu kaisen": "Jujutsu Kaisen",
        "demon slayer": "Demon Slayer",
        "one piece": "One Piece",
        "naruto": "Naruto",
        "naruto shippuden": "Naruto Shippuden",
        "dragon ball": "Dragon Ball",
        "dragon ball z": "Dragon Ball Z",
        "my hero academia": "My Hero Academia",
        "chainsaw man": "Chainsaw Man",
        "tokyo ghoul": "Tokyo Ghoul",
        "solo leveling": "Solo Leveling",
        "death note": "Death Note",
        "hunter x hunter": "Hunter x Hunter",
        "bleach": "Bleach",
        "fairy tail": "Fairy Tail",
        "spy x family": "Spy x Family",
        "fullmetal alchemist": "Fullmetal Alchemist",
        "black clover": "Black Clover",
        "anime": "Anime",
    }

    def _norm_series(name: str) -> str:
        s = " ".join((name or "").strip().split())
        if not s:
            return "Anime"
        low = s.lower()
        if low in _canonical_series:
            return _canonical_series[low]
        return s

    def _clean_gallery_title(val: str) -> str:
        s = (val or "").strip()
        if not s or s.strip(".… ") == "" or s in ("Anime Artwork", "Anime"):
            return "Anime Aesthetic Art"
        return s

    table_specs = [
        ("imagekit_posts",  "Wallpaper",       "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM imagekit_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("imgbb_posts",     "High-Res Mirror", "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM imgbb_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("freeimage_posts", "High-Res Mirror", "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM freeimage_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("wallhaven_posts", "Wallpaper",       "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM wallhaven_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("bluesky_posts",   "Original Art",    "SELECT filename, '' AS anime_name, image_url, post_uri, posted_at FROM bluesky_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("mastodon_posts",  "Original Art",    "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM mastodon_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("deviantart_posts","Original Art",    "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM deviantart_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("pixelfed_posts",  "Original Art",    "SELECT title, '' AS anime_name, image_url, post_url, posted_at FROM pixelfed_posts WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("pin_queue",       "",                "SELECT title, anime_name, image_url, '' AS post_url, '' AS posted_at FROM pin_queue WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 120"),
        ("tracked_links",   "Product Page",    "SELECT title, anime_name, image_url, code AS post_url, created_at AS posted_at FROM tracked_links WHERE image_url IS NOT NULL AND image_url != '' ORDER BY id DESC LIMIT 150"),
    ]

    by_key: dict[str, dict] = {}
    merch_by_key: dict[str, str] = {}

    try:
        from database import _get_conn
        with _get_conn() as conn:
            for tbl, label, sql in table_specs:
                try:
                    rows = conn.execute(sql).fetchall()
                except Exception:
                    continue
                for r in rows:
                    raw_title_or_file = str(r[0] or "")
                    if tbl == "bluesky_posts":
                        import os as _os_bs
                        import re as _re_bs
                        _stem = _os_bs.path.splitext(_os_bs.path.basename(raw_title_or_file))[0]
                        _stem = _re_bs.sub(r"[_-]+", " ", _stem).strip()
                        title = _clean_gallery_title(_stem)
                    else:
                        title = _clean_gallery_title(raw_title_or_file)
                    anime = _norm_series(str(r[1] or "Anime"))
                    img_url = str(r[2] or "").strip()
                    src_raw = str(r[3] or "").strip()
                    if tbl == "bluesky_posts":
                        import re as _re_bs_url
                        _m_at = _re_bs_url.match(r"^at://([^/]+)/app\.bsky\.feed\.post/([^/]+)$", src_raw)
                        src_raw = f"https://bsky.app/profile/{_m_at.group(1)}/post/{_m_at.group(2)}" if _m_at else ""
                    posted_at = str(r[4] or "").strip()

                    if tbl == "tracked_links" and (
                        src_raw in EXCLUDED_LEGACY_CODES
                        or "m.media-amazon.com" in img_url.lower()
                    ):
                        continue
                    if not _is_permanent_url(img_url):
                        continue
                    if "m.media-amazon.com" in img_url.lower():
                        continue
                    key = _norm_img_key(img_url)
                    if not key:
                        continue

                    if tbl == "tracked_links" and src_raw:
                        m_url = f"{base}/r/{src_raw}" if base else f"/r/{src_raw}"
                        merch_by_key[key] = m_url
                        src_url = m_url
                    else:
                        src_url = src_raw if _is_permanent_url(src_raw) else ""

                    entry = by_key.get(key)
                    if entry is None:
                        entry = {
                            "id": hashlib.sha1(key.encode("utf-8")).hexdigest()[:12],
                            "title": title,
                            "anime_name": anime,
                            "image_url": img_url,
                            "sources": [],
                            "merch_url": "",
                            "posted_at": posted_at,
                        }
                        by_key[key] = entry
                    else:
                        if entry["anime_name"] in ("", "Anime") and anime not in ("", "Anime"):
                            entry["anime_name"] = anime
                        if entry["title"] in ("", "Anime Aesthetic Art", "Anime Artwork", "Anime") and title != "Anime Aesthetic Art":
                            entry["title"] = title
                        if not entry["posted_at"] and posted_at:
                            entry["posted_at"] = posted_at

                    if label and src_url:
                        if not any(s["label"] == label for s in entry["sources"]):
                            entry["sources"].append({"label": label, "url": src_url})

            for key, entry in by_key.items():
                if key in merch_by_key:
                    entry["merch_url"] = merch_by_key[key]
    except Exception as e:
        logger.debug(f"[KeepAlive] /api/public_gallery error: {e}")
        return jsonify({"ok": False, "error": "gallery unavailable"}), 500

    all_items = sorted(
        [
            entry for entry in by_key.values()
            if not (
                len(entry.get("sources") or []) == 1
                and entry["sources"][0].get("label") == "Product Page"
            )
            and "m.media-amazon.com" not in (entry.get("image_url") or "").lower()
        ],
        key=lambda x: x.get("posted_at") or "",
        reverse=True,
    )
    total = len(all_items)
    page_items = all_items[offset:offset + limit]
    next_offset = (offset + limit) if (offset + limit) < total else 0

    resp = jsonify({
        "ok": True,
        "total": total,
        "offset": offset,
        "next_offset": next_offset,
        "items": page_items,
    })
    resp.headers["Cache-Control"] = "public, max-age=300"
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp, 200


@app.route('/api/tracked_links', methods=['GET'])
def api_tracked_links():
    """
    Protected endpoint for the InstaBox burst worker to fetch active
    tracked_links for real Playwright stock/price verification.
    Supports click-weighted rotating pagination (?offset=0&limit=10).
    """
    from flask import request, jsonify

    ok, err_resp = _check_sync_auth(request)
    if not ok:
        return err_resp

    try:
        limit = max(1, min(100, int(request.args.get("limit", "10"))))
    except ValueError:
        limit = 10
    try:
        offset = max(0, int(request.args.get("offset", "0")))
    except ValueError:
        offset = 0

    try:
        from database import _get_conn
        with _get_conn() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) FROM tracked_links "
                "WHERE target_url IS NOT NULL AND target_url != ''"
            ).fetchone()
            total = int(total_row[0]) if total_row else 0
            if offset >= total and total > 0:
                offset = 0
            try:
                rows = conn.execute(
                    "SELECT tl.code, tl.anime_name, tl.title, tl.target_url, tl.image_url, "
                    "tl.last_price, COALESCE(tl.is_price_drop, 0), "
                    "COALESCE(lc.cnt, 0) AS click_count, "
                    "COALESCE(tl.price_currency, 'USD'), "
                    "COALESCE(tl.drop_pct, 0), "
                    "COALESCE(tl.is_lowest_30d, 0), "
                    "tl.prev_price, "
                    "tl.rating, "
                    "tl.rating_count "
                    "FROM tracked_links tl "
                    "LEFT JOIN (SELECT code, COUNT(*) AS cnt FROM link_clicks GROUP BY code) lc "
                    "ON tl.code = lc.code "
                    "WHERE tl.target_url IS NOT NULL AND tl.target_url != '' "
                    "ORDER BY click_count DESC, COALESCE(tl.last_checked_at, '1970-01-01') ASC, tl.id DESC "
                    "LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
            except Exception:
                try:
                    rows = conn.execute(
                        "SELECT tl.code, tl.anime_name, tl.title, tl.target_url, tl.image_url, "
                        "tl.last_price, COALESCE(tl.is_price_drop, 0), "
                        "COALESCE(lc.cnt, 0) AS click_count, "
                        "COALESCE(tl.price_currency, 'USD'), "
                        "COALESCE(tl.drop_pct, 0), "
                        "COALESCE(tl.is_lowest_30d, 0), "
                        "tl.prev_price, NULL, NULL "
                        "FROM tracked_links tl "
                        "LEFT JOIN (SELECT code, COUNT(*) AS cnt FROM link_clicks GROUP BY code) lc "
                        "ON tl.code = lc.code "
                        "WHERE tl.target_url IS NOT NULL AND tl.target_url != '' "
                        "ORDER BY click_count DESC, COALESCE(tl.last_checked_at, '1970-01-01') ASC, tl.id DESC "
                        "LIMIT ? OFFSET ?",
                        (limit, offset),
                    ).fetchall()
                except Exception:
                    try:
                        rows = conn.execute(
                            "SELECT tl.code, tl.anime_name, tl.title, tl.target_url, tl.image_url, "
                            "tl.last_price, COALESCE(tl.is_price_drop, 0), "
                            "COALESCE(lc.cnt, 0) AS click_count, "
                            "COALESCE(tl.price_currency, 'USD'), "
                            "COALESCE(tl.drop_pct, 0), 0, tl.prev_price, NULL, NULL "
                            "FROM tracked_links tl "
                            "LEFT JOIN (SELECT code, COUNT(*) AS cnt FROM link_clicks GROUP BY code) lc "
                            "ON tl.code = lc.code "
                            "WHERE tl.target_url IS NOT NULL AND tl.target_url != '' "
                            "ORDER BY click_count DESC, COALESCE(tl.last_checked_at, '1970-01-01') ASC, tl.id DESC "
                            "LIMIT ? OFFSET ?",
                            (limit, offset),
                        ).fetchall()
                    except Exception:
                        rows = conn.execute(
                            "SELECT code, anime_name, title, target_url, image_url, NULL, 0, 0, 'USD', 0, 0, NULL, NULL, NULL "
                            "FROM tracked_links "
                            "WHERE target_url IS NOT NULL AND target_url != '' "
                            "ORDER BY id DESC LIMIT ? OFFSET ?",
                            (limit, offset),
                        ).fetchall()
        links = []
        for r in rows:
            target = str(r[3] or "").strip()
            if (
                not target.startswith(("https://", "http://"))
                or "/r/" in target
                or "/p/" in target
                or "onrender.com" in target
            ):
                continue
            prev_val = float(r[11]) if (len(r) > 11 and r[11] is not None) else None
            _anime_val = str(r[1] or "Anime").strip()
            _title_val = str(r[2] or "Anime Merch").strip()
            _ek_cat_url = ""
            if "amazon.in/" in target.lower():
                try:
                    from runtime_config import get_anime_in_link, get_cat_in_link, get_effective_earnkaro_url
                    _ek_cat_url = (
                        get_anime_in_link(_anime_val, "earnkaro")
                        or get_cat_in_link(_infer_merch_category(_title_val), "earnkaro")
                        or get_effective_earnkaro_url()
                        or ""
                    )
                except Exception:
                    _ek_cat_url = ""
            links.append({
                "code": str(r[0] or "").strip(),
                "anime": _anime_val,
                "title": _title_val,
                "target_url": target,
                "image_url": str(r[4] or "").strip(),
                "last_price": r[5],
                "prev_price": prev_val,
                "is_price_drop": bool(r[6]),
                "clicks": int(r[7] or 0),
                "price_currency": str(r[8] or "USD").strip().upper() or "USD",
                "drop_pct": float(r[9] or 0.0),
                "is_lowest_30d": bool(r[10]),
                "rating": float(r[12]) if (len(r) > 12 and r[12] is not None) else None,
                "rating_count": int(r[13]) if (len(r) > 13 and r[13] is not None) else None,
                "earnkaro_url": _ek_cat_url,
            })
        next_offset = (offset + limit) if (offset + limit) < total else 0
        return jsonify({
            "ok": True,
            "total": total,
            "offset": offset,
            "next_offset": next_offset,
            "count": len(links),
            "links": links,
        }), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route('/api/sync_deals', methods=['POST'])
def api_sync_deals():
    """
    Protected endpoint for the InstaBox burst worker (or any trusted scraper)
    to push verified in-stock product URLs into tracked_links.
    Requires SYNC_API_TOKEN env var on Render and Bearer token in Authorization header.
    """
    from flask import request, jsonify

    ok, err_resp = _check_sync_auth(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("deals"), list):
        return jsonify({"ok": False, "error": "Expected JSON object with 'deals' list"}), 400

    deals = payload["deals"][:100]
    raw_dead_codes = payload.get("dead_image_codes") if isinstance(payload.get("dead_image_codes"), list) else []
    dead_codes = [str(c).strip() for c in raw_dead_codes[:100] if str(c).strip()]
    raw_warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else []
    warnings = [str(w).strip()[:200] for w in raw_warnings[:20] if str(w).strip()]

    updated = 0
    verified = 0
    swapped = 0
    tags_fixed = 0
    created = 0
    skipped = 0
    price_drops = []
    dead_images_cleared = 0

    try:
        from database import (
            _get_conn,
            mark_link_health,
            update_tracked_link_target,
            create_tracked_link,
        )
        for item in deals:
            if not isinstance(item, dict):
                skipped += 1
                continue
            target_url = str(item.get("target_url") or "").strip()
            in_stock = bool(item.get("in_stock", True))
            if (
                not in_stock
                or not target_url.startswith(("https://", "http://"))
                or "/r/" in target_url
                or "/p/" in target_url
                or "onrender.com" in target_url
            ):
                skipped += 1
                continue

            code = str(item.get("code") or "").strip()
            anime_name = str(item.get("anime") or "Anime").strip()[:80]
            title = str(item.get("title") or "Anime Merch").strip()[:160]
            image_url = str(item.get("image_url") or "").strip()
            was_swapped = bool(item.get("swapped", False))
            was_tag_fixed = bool(item.get("tag_fixed", False))
            price_currency = str(item.get("price_currency") or "").strip().upper()[:8]
            matched_title = str(item.get("matched_title") or "").strip()[:160]
            refresh_title = bool(item.get("refresh_title", False))
            price_val = item.get("price")
            prev_val = item.get("prev_price")
            try:
                price_num = float(price_val) if price_val is not None else None
            except (TypeError, ValueError):
                price_num = None
            try:
                prev_num = float(prev_val) if prev_val is not None else None
            except (TypeError, ValueError):
                prev_num = None
            drop_pct = 0.0
            if price_num and prev_num and prev_num > 0 and price_num < prev_num:
                drop_pct = round(((prev_num - price_num) / prev_num) * 100.0, 1)
            is_drop = 1 if drop_pct >= 15.0 else 0
            is_lowest_30d = 1 if (is_drop and bool(item.get("is_lowest_30d"))) else 0

            if code:
                with _get_conn() as conn:
                    row = conn.execute(
                        "SELECT target_url, title FROM tracked_links WHERE code = ?", (code,)
                    ).fetchone()
                if row:
                    old_url = str(row[0] or "").strip()
                    old_title = str(row[1] or "").strip()
                    if old_url == target_url:
                        mark_link_health(code, True)
                        verified += 1
                    elif update_tracked_link_target(code, target_url):
                        updated += 1
                        if was_swapped:
                            swapped += 1
                        elif was_tag_fixed:
                            tags_fixed += 1
                    # Update price history + optional matched product title / replacement thumbnail
                    replacement_img = str(item.get("replacement_image_url") or "").strip()
                    with _get_conn() as conn:
                        if price_num is not None:
                            try:
                                conn.execute(
                                    "UPDATE tracked_links SET last_price = ?, prev_price = ?, "
                                    "is_price_drop = ?, drop_pct = ?, is_lowest_30d = ?, price_currency = ?, "
                                    "price_updated_at = CURRENT_TIMESTAMP WHERE code = ?",
                                    (price_num, prev_num, is_drop, drop_pct, is_lowest_30d, price_currency, code),
                                )
                            except Exception:
                                try:
                                    conn.execute(
                                        "UPDATE tracked_links SET last_price = ?, prev_price = ?, "
                                        "is_price_drop = ?, drop_pct = ?, price_currency = ?, "
                                        "price_updated_at = CURRENT_TIMESTAMP WHERE code = ?",
                                        (price_num, prev_num, is_drop, drop_pct, price_currency, code),
                                    )
                                except Exception:
                                    conn.execute(
                                        "UPDATE tracked_links SET last_price = ?, prev_price = ?, "
                                        "is_price_drop = ?, drop_pct = ?, price_updated_at = CURRENT_TIMESTAMP "
                                        "WHERE code = ?",
                                        (price_num, prev_num, is_drop, drop_pct, code),
                                    )
                        if replacement_img.startswith(("https://", "http://")):
                            conn.execute(
                                "UPDATE tracked_links SET image_url = ?, last_checked_at = CURRENT_TIMESTAMP "
                                "WHERE code = ?",
                                (replacement_img, code),
                            )
                            dead_codes = [c for c in dead_codes if c != code]
                        if matched_title and (
                            refresh_title
                            or old_title.lower() in ("", "anime", "anime merch", "anime merchandise", "anime art")
                        ):
                            conn.execute(
                                "UPDATE tracked_links SET title = ?, last_checked_at = CURRENT_TIMESTAMP WHERE code = ?",
                                (matched_title, code),
                            )
                        conn.commit()
                    if is_drop:
                        low_tag = " (Lowest in 30d)" if is_lowest_30d else ""
                        _site_base = (os.environ.get("PUBLIC_SITE_URL") or os.environ.get("SITE_BASE_URL") or "https://animanoizing.pages.dev").strip().rstrip("/")
                        _sym = "₹" if price_currency == "INR" else ("$" if price_currency == "USD" else f"{price_currency} ")
                        _save_amt = max(0.0, prev_num - price_num)
                        _drop_line = f"{anime_name}: -{int(round(drop_pct))}%{low_tag} ({_sym}{prev_num:,.0f} -> {_sym}{price_num:,.0f})"
                        if drop_pct >= 20.0 and code:
                            _deal_link = f"{_site_base}/r/{code}?src=tg"
                            _caption = (
                                f"🔥 {matched_title or anime_name} — {_sym}{price_num:,.0f} "
                                f"(Save {_sym}{_save_amt:,.0f}, -{int(round(drop_pct))}%) {_deal_link}"
                            )
                            price_drops.append(f"{_drop_line}\n    Caption: {_caption}")
                        else:
                            price_drops.append(_drop_line)
                    continue
            replacement_img = str(item.get("replacement_image_url") or "").strip()
            create_tracked_link(target_url, anime_name=anime_name, title=matched_title or title, image_url=replacement_img or image_url)
            created += 1

        if dead_codes:
            confirmed_dead = []
            with _get_conn() as conn:
                for dc in dead_codes:
                    row_img = conn.execute(
                        "SELECT image_url FROM tracked_links WHERE code = ?",
                        (dc,),
                    ).fetchone()
                    img_u = (row_img[0] or "").strip() if row_img else ""
                    if not img_u:
                        continue
                    if _confirm_image_is_gone(img_u):
                        confirmed_dead.append((dc,))
                    else:
                        logger.info(f"[SyncDeals] Keeping image_url for {dc} — HTTP check did not confirm 404/410")
                if confirmed_dead:
                    cur = conn.executemany(
                        "UPDATE tracked_links SET image_url = '' WHERE code = ? AND image_url != ''",
                        confirmed_dead,
                    )
                    conn.commit()
                    dead_images_cleared = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0

        # Optional metadata counters for weekly reporting + AniList trending anime cache
        trending_saved = 0
        raw_trending = payload.get("trending_anime")
        if isinstance(raw_trending, list) and raw_trending:
            clean_trending = [str(x).strip()[:100] for x in raw_trending if str(x).strip()][:25]
            if clean_trending:
                try:
                    import json as _json
                    from database import set_metadata
                    set_metadata("anilist_trending_anime", _json.dumps(clean_trending, ensure_ascii=False))
                    trending_saved = len(clean_trending)
                except Exception as _te:
                    logger.debug(f"[SyncDeals] Failed saving trending_anime: {_te}")

        try:
            deduped_count = int(payload.get("deduped_count") or 0)
        except (TypeError, ValueError):
            deduped_count = 0
        region_summary = payload.get("region_summary") if isinstance(payload.get("region_summary"), dict) else {}

        # Send a single concise Telegram alert only when something actionable happened
        if price_drops or swapped or tags_fixed or dead_images_cleared or warnings or deduped_count:
            parts = ["InstaBox Automated Scan Alert"]
            if price_drops:
                parts.append(f"• Price Drops (>=15%): {len(price_drops)}")
                for pd in price_drops[:5]:
                    parts.append(f"  - {pd}")
            if swapped:
                parts.append(f"• Out-of-Stock/Duplicate Auto-Swapped: {swapped}")
            if tags_fixed:
                parts.append(f"• Affiliate Tags Repaired: {tags_fixed}")
            if deduped_count:
                parts.append(f"• Duplicate ASINs Diversified: {deduped_count}")
            if dead_images_cleared:
                parts.append(f"• Dead Images Cleared (404/410): {dead_images_cleared}")
            if warnings:
                parts.append(f"• Slow/Low-Res Warnings: {len(warnings)}")
                for w in warnings[:4]:
                    parts.append(f"  - {w}")
            _notify_telegram_admin_async("\n".join(parts))

        return jsonify({
            "ok": True,
            "verified": verified,
            "updated": updated,
            "swapped": swapped,
            "tags_fixed": tags_fixed,
            "deduped": deduped_count,
            "created": created,
            "skipped": skipped,
            "price_drops": len(price_drops),
            "dead_images_cleared": dead_images_cleared,
            "trending_saved": trending_saved,
            "warnings": len(warnings),
            "region_summary": region_summary,
        }), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route('/api/decayed_links', methods=['GET'])
def api_decayed_links():
    """
    Protected endpoint returning previously-clicked tracked_links that received
    0 clicks within the last `?days=7` days (limit max 50).
    """
    from flask import request, jsonify

    ok, err_resp = _check_sync_auth(request)
    if not ok:
        return err_resp

    try:
        days = max(1, min(90, int(request.args.get("days", "7"))))
    except ValueError:
        days = 7
    try:
        limit = max(1, min(50, int(request.args.get("limit", "50"))))
    except ValueError:
        limit = 50

    try:
        from database import _get_conn
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT tl.code, tl.anime_name, tl.title, tl.target_url, tl.image_url, "
                "COUNT(lc.id) AS total_clicks, MAX(lc.clicked_at) AS last_click_at "
                "FROM tracked_links tl "
                "INNER JOIN link_clicks lc ON tl.code = lc.code "
                "GROUP BY tl.id "
                "HAVING MAX(lc.clicked_at) < datetime('now', ?) "
                "ORDER BY total_clicks DESC, last_click_at ASC "
                "LIMIT ?",
                (f"-{days} days", limit),
            ).fetchall()
        links = [
            {
                "code": str(r[0] or "").strip(),
                "anime": str(r[1] or "Anime").strip(),
                "title": str(r[2] or "Anime Merch").strip(),
                "target_url": str(r[3] or "").strip(),
                "image_url": str(r[4] or "").strip(),
                "total_clicks": int(r[5] or 0),
                "last_click_at": str(r[6] or ""),
            }
            for r in rows
            if str(r[0] or "").strip()
        ]
        return jsonify({
            "ok": True,
            "days": days,
            "count": len(links),
            "links": links,
        }), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


try:
    from routes_hub import register_hub_routes
    register_hub_routes(app, _check_sync_auth, _notify_telegram_admin_async)
except Exception as _bp_err:
    logger.warning(f"[KeepAlive] routes_hub blueprint registration skipped: {_bp_err}")


@app.route('/api/backup_export', methods=['GET'])
def api_backup_export():
    """
    Protected endpoint returning a compact JSON snapshot of tracked_links,
    latest 2000 link_clicks, and bot_metadata. Never exposes secret env vars.
    """
    from flask import request, jsonify

    ok, err_resp = _check_sync_auth(request)
    if not ok:
        return err_resp

    try:
        from database import _get_conn
        with _get_conn() as conn:
            tl_cols = [r[1] for r in conn.execute("PRAGMA table_info(tracked_links)").fetchall()]
            tl_rows = conn.execute(
                f"SELECT {', '.join(tl_cols)} FROM tracked_links ORDER BY id DESC"
            ).fetchall() if tl_cols else []

            lc_cols = [r[1] for r in conn.execute("PRAGMA table_info(link_clicks)").fetchall()]
            lc_rows = conn.execute(
                f"SELECT {', '.join(lc_cols)} FROM link_clicks ORDER BY id DESC LIMIT 2000"
            ).fetchall() if lc_cols else []

            meta_rows = conn.execute(
                "SELECT key, value, updated_at FROM bot_metadata ORDER BY key ASC"
            ).fetchall()

        secret_markers = ("token", "secret", "api_key", "password", "private_key", "refresh_", "webhook", "verifier", "cookie", "auth")
        metadata = [
            {"key": str(r[0] or ""), "value": str(r[1] or ""), "updated_at": str(r[2] or "")}
            for r in meta_rows
            if not any(m in str(r[0] or "").lower() for m in secret_markers)
        ]

        return jsonify({
            "ok": True,
            "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "tracked_links": [dict(zip(tl_cols, row)) for row in tl_rows],
            "link_clicks": [dict(zip(lc_cols, row)) for row in lc_rows],
            "bot_metadata": metadata,
        }), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route('/api/restore_backup', methods=['POST'])
def api_restore_backup():
    """
    Protected additive restore endpoint accepting an InstaBox JSON backup snapshot.
    Uses INSERT OR IGNORE so existing live rows are never overwritten or deleted.
    Restores tracked_links (including price columns), link_clicks, and bot_metadata.
    """
    from flask import request, jsonify

    ok, err_resp = _check_sync_auth(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Expected JSON backup object"}), 400

    links = payload.get("tracked_links") if isinstance(payload.get("tracked_links"), list) else []
    clicks = payload.get("link_clicks") if isinstance(payload.get("link_clicks"), list) else []
    meta = payload.get("bot_metadata") if isinstance(payload.get("bot_metadata"), list) else []
    secret_markers = ("token", "secret", "api_key", "password", "private_key", "refresh_", "webhook")

    restored_links = 0
    restored_clicks = 0
    restored_meta = 0
    try:
        from database import _get_conn
        with _get_conn() as conn:
            for item in links[:500]:
                if not isinstance(item, dict):
                    continue
                code = str(item.get("code") or "").strip()
                target = str(item.get("target_url") or "").strip()
                if not code or not target.startswith(("https://", "http://")):
                    continue
                try:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO tracked_links "
                        "(code, target_url, anime_name, title, image_url, last_price, prev_price, "
                        "is_price_drop, drop_pct, is_lowest_30d, is_healed, heal_count, "
                        "last_checked_at, price_updated_at, price_currency) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            code,
                            target,
                            str(item.get("anime_name") or "Anime").strip()[:80],
                            str(item.get("title") or "Anime Merch").strip()[:160],
                            str(item.get("image_url") or "").strip(),
                            item.get("last_price"),
                            item.get("prev_price"),
                            int(bool(item.get("is_price_drop"))),
                            float(item.get("drop_pct") or 0),
                            int(bool(item.get("is_lowest_30d"))),
                            int(bool(item.get("is_healed"))),
                            int(item.get("heal_count") or 0),
                            item.get("last_checked_at"),
                            item.get("price_updated_at"),
                            str(item.get("price_currency") or "").strip().upper()[:8],
                        ),
                    )
                except Exception:
                    try:
                        cur = conn.execute(
                            "INSERT OR IGNORE INTO tracked_links "
                            "(code, target_url, anime_name, title, image_url, last_price, prev_price, "
                            "is_price_drop, drop_pct, price_currency) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                code,
                                target,
                                str(item.get("anime_name") or "Anime").strip()[:80],
                                str(item.get("title") or "Anime Merch").strip()[:160],
                                str(item.get("image_url") or "").strip(),
                                item.get("last_price"),
                                item.get("prev_price"),
                                int(bool(item.get("is_price_drop"))),
                                float(item.get("drop_pct") or 0),
                                str(item.get("price_currency") or "").strip().upper()[:8],
                            ),
                        )
                    except Exception:
                        cur = conn.execute(
                            "INSERT OR IGNORE INTO tracked_links (code, target_url, anime_name, title, image_url) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (
                                code,
                                target,
                                str(item.get("anime_name") or "Anime").strip()[:80],
                                str(item.get("title") or "Anime Merch").strip()[:160],
                                str(item.get("image_url") or "").strip(),
                            ),
                        )
                if cur.rowcount and cur.rowcount > 0:
                    restored_links += 1

            for cl in clicks[:2000]:
                if not isinstance(cl, dict):
                    continue
                code = str(cl.get("code") or "").strip()
                clicked_at = str(cl.get("clicked_at") or "").strip()
                if not code or not clicked_at:
                    continue
                exists = conn.execute(
                    "SELECT 1 FROM link_clicks WHERE code = ? AND clicked_at = ? LIMIT 1",
                    (code, clicked_at),
                ).fetchone()
                if exists:
                    continue
                try:
                    conn.execute(
                        "INSERT INTO link_clicks (code, anime_name, title, user_agent, referrer, merchant, country, image_url, image_filename, click_source, clicked_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            code,
                            str(cl.get("anime_name") or ""),
                            str(cl.get("title") or ""),
                            str(cl.get("user_agent") or ""),
                            str(cl.get("referrer") or ""),
                            str(cl.get("merchant") or "amazon"),
                            str(cl.get("country") or ""),
                            str(cl.get("image_url") or ""),
                            str(cl.get("image_filename") or ""),
                            str(cl.get("click_source") or ""),
                            clicked_at,
                        ),
                    )
                except Exception:
                    conn.execute(
                        "INSERT INTO link_clicks (code, anime_name, title, user_agent, referrer, merchant, country, image_url, image_filename, clicked_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            code,
                            str(cl.get("anime_name") or ""),
                            str(cl.get("title") or ""),
                            str(cl.get("user_agent") or ""),
                            str(cl.get("referrer") or ""),
                            str(cl.get("merchant") or "amazon"),
                            str(cl.get("country") or ""),
                            str(cl.get("image_url") or ""),
                            str(cl.get("image_filename") or ""),
                            clicked_at,
                        ),
                    )
                restored_clicks += 1

            for m in meta[:200]:
                if not isinstance(m, dict):
                    continue
                k = str(m.get("key") or "").strip()
                if not k or any(s in k.lower() for s in secret_markers):
                    continue
                cur = conn.execute(
                    "INSERT OR IGNORE INTO bot_metadata (key, value) VALUES (?, ?)",
                    (k, str(m.get("value") or "")),
                )
                if cur.rowcount and cur.rowcount > 0:
                    restored_meta += 1
            conn.commit()
        return jsonify({
            "ok": True,
            "restored_links": restored_links,
            "restored_clicks": restored_clicks,
            "restored_meta": restored_meta,
        }), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


def run():
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, threaded=True)


def _self_ping_loop():
    """
    Pings our own /ping endpoint every 8 minutes to prevent Render free tier
    from spinning down the instance. Without this, the bot goes offline after
    ~15 minutes of inactivity, causing missed posts and morning messages.

    Also pings EXTERNAL_PING_URL if set (e.g. cron-job.org or UptimeRobot URL)
    which provides an external heartbeat even when self-ping fails.
    """
    # Wait for Flask to fully start before attempting the first ping
    time.sleep(30)
    port = int(os.environ.get('PORT', 8080))
    local_url = f"http://localhost:{port}/ping"
    # Optional external ping URL (set in Render env vars or .env)
    # Falls back to APP_BASE_URL/ping so outbound-to-inbound traffic traverses Render's external router
    external_url = os.environ.get('EXTERNAL_PING_URL', '').strip()
    if not external_url:
        app_base = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
        if app_base.startswith(('http://', 'https://')) and 'localhost' not in app_base:
            external_url = f"{app_base}/ping"
    while True:
        try:
            import requests as _req
            _req.get(local_url, timeout=8)
        except Exception:
            pass  # Non-critical — don't log to avoid noise
        # Also ping external URL if configured
        if external_url:
            try:
                import requests as _req
                _req.get(external_url, timeout=10)
            except Exception:
                pass
        time.sleep(480)  # ping every 8 minutes (well within 15-min Render spin-down)


def keep_alive():
    t = Thread(target=run, daemon=True)
    t.start()
    # Self-ping to prevent Render free-tier spin-down (kills posts & morning messages)
    threading.Thread(target=_self_ping_loop, daemon=True, name="SelfPing").start()
