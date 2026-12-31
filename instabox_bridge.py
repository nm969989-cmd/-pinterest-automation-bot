"""
instabox_bridge.py — Render -> InstaBox Burst Worker Client
===========================================================
Lets the 24/7 Render bot inspect, wake, and trigger the InstaBox free-tier
Playwright worker (4 vCPU / 8 GiB RAM / 20 GiB /data disk) on demand.
Never logs or returns secret API keys or sync tokens.
"""

import os
import time
import uuid
import requests

INSTABOX_API_BASE = "https://api.instabox.sh"


def _get_api_key() -> str:
    return (os.environ.get("INSTABOX_API_KEY") or "").strip()


def _get_machine_id() -> str:
    return (os.environ.get("INSTABOX_MACHINE_ID") or "").strip()


def _get_sync_token() -> str:
    return (os.environ.get("SYNC_API_TOKEN") or "").strip()


def _get_app_base() -> str:
    return (
        os.environ.get("APP_BASE_URL")
        or "https://pinterest-automation-bot.onrender.com"
    ).strip().rstrip("/")


def get_config_checklist() -> dict:
    """Return boolean readiness flags only (never returns secret values)."""
    try:
        import runtime_config
        bridge_on = runtime_config.get_effective_bridge_mode()
        ad_direct = bool(runtime_config.get_effective_ad_direct_url())
        ali_url = bool(runtime_config.get_effective_aliexpress_url())
    except Exception:
        bridge_on = (os.environ.get("BRIDGE_MODE_ENABLED") or "false").lower() in ("true", "1", "yes")
        ad_direct = bool((os.environ.get("BRIDGE_AD_DIRECT_URL") or "").strip())
        ali_url = bool((os.environ.get("INVOLVE_ASIA_ALIEXPRESS_URL") or "").strip())

    return {
        "INSTABOX_API_KEY": bool(_get_api_key()),
        "INSTABOX_MACHINE_ID": bool(_get_machine_id()),
        "SYNC_API_TOKEN": bool(_get_sync_token()),
        "INSTABOX_AUTO_ENABLED": (os.environ.get("INSTABOX_AUTO_ENABLED", "true")).lower() in ("true", "1", "yes"),
        "BRIDGE_MODE_ENABLED": bridge_on,
        "BRIDGE_AD_CONFIGURED": ad_direct,
        "AMAZON_AFFILIATE_TAG_US": bool((os.environ.get("AMAZON_AFFILIATE_TAG_US") or os.environ.get("AMAZON_AFFILIATE_TAG") or "").strip()),
        "AMAZON_AFFILIATE_TAG_IN": bool((os.environ.get("AMAZON_AFFILIATE_TAG_IN") or "").strip()),
        "INVOLVE_ASIA_ALIEXPRESS_URL": ali_url,
        "INVOLVE_ASIA_API_KEY": bool((os.environ.get("INVOLVE_ASIA_API_KEY") or "").strip()),
        "INVOLVE_ASIA_API_SECRET": bool((os.environ.get("INVOLVE_ASIA_API_SECRET") or "").strip()),
    }


def get_machine_status() -> dict:
    api_key = _get_api_key()
    machine_id = _get_machine_id()
    if not api_key or not machine_id:
        return {"ok": False, "error": "INSTABOX_API_KEY or INSTABOX_MACHINE_ID is not set on Render."}

    try:
        r = requests.get(
            f"{INSTABOX_API_BASE}/v1/machines/{machine_id}",
            headers={"X-API-Key": api_key},
            timeout=15,
        )
        if not r.ok:
            return {"ok": False, "error": f"InstaBox HTTP {r.status_code}"}
        data = r.json()
        spec = data.get("spec") or {}
        runtime = data.get("runtime") or {}
        return {
            "ok": True,
            "id": data.get("id", machine_id),
            "name": data.get("name", ""),
            "state": data.get("state", "unknown"),
            "ready": bool(runtime.get("ready")),
            "vcpus": spec.get("vcpus"),
            "mem_mib": spec.get("memMiB"),
            "disk_gib": spec.get("persistentDiskGiB"),
            "auto_suspend_sec": data.get("autoSuspendAfterSeconds"),
            "free": bool(data.get("free", True)),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def ensure_machine_running(timeout_sec: int = 45) -> dict:
    st = get_machine_status()
    if not st.get("ok"):
        return st
    if st.get("state") == "running" and st.get("ready"):
        return st

    api_key = _get_api_key()
    machine_id = _get_machine_id()
    try:
        if st.get("state") != "running":
            r = requests.post(
                f"{INSTABOX_API_BASE}/v1/machines/{machine_id}/start",
                headers={
                    "X-API-Key": api_key,
                    "Idempotency-Key": f"start-{uuid.uuid4().hex}",
                },
                timeout=20,
            )
            if r.status_code not in (200, 202, 409):
                return {"ok": False, "error": f"Start failed (HTTP {r.status_code})"}

        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            cur = get_machine_status()
            if cur.get("ok") and cur.get("state") == "running" and cur.get("ready"):
                return cur
            time.sleep(2)
        return {"ok": False, "error": "Timed out waiting for InstaBox machine to become ready."}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def trigger_worker_scan(timeout_sec: int = 120) -> dict:
    """Wake InstaBox if suspended, then run scraper.py with live Render sync envs."""
    sync_token = _get_sync_token()
    if not sync_token:
        return {"ok": False, "error": "SYNC_API_TOKEN is not set on Render."}

    ready = ensure_machine_running(timeout_sec=45)
    if not ready.get("ok"):
        return ready

    api_key = _get_api_key()
    machine_id = _get_machine_id()
    base = _get_app_base()

    payload = {
        "cmd": (
            "if [ -x /data/workspace/run_worker.sh ]; then "
            "/data/workspace/run_worker.sh; "
            "else cd /data/workspace/bot/instabox_worker && "
            "/data/workspace/venv/bin/python scraper.py; fi"
        ),
        "envs": {
            "DB_PATH": "/data/anime_deals/prices.db",
            "RENDER_SYNC_URL": f"{base}/api/sync_deals",
            "RENDER_LINKS_URL": f"{base}/api/tracked_links",
            "SYNC_API_TOKEN": sync_token,
            "AMAZON_AFFILIATE_TAG": (os.environ.get("AMAZON_AFFILIATE_TAG_US") or os.environ.get("AMAZON_AFFILIATE_TAG") or "animeasthet-20").strip(),
            "AMAZON_AFFILIATE_TAG_US": (os.environ.get("AMAZON_AFFILIATE_TAG_US") or os.environ.get("AMAZON_AFFILIATE_TAG") or "animeasthet-20").strip(),
            "AMAZON_AFFILIATE_TAG_IN": (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or "animeasthet06-21").strip(),
            "AMAZON_IN_TAG": (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or os.environ.get("AMAZON_IN_TAG") or "animeasthet06-21").strip(),
            "AMAZON_AFFILIATE_TAG_DE": (os.environ.get("AMAZON_AFFILIATE_TAG_DE") or "").strip(),
            "PRICE_DROP_THRESHOLD": os.environ.get("PRICE_DROP_THRESHOLD", "15"),
            "MIN_PRICE_USD": os.environ.get("MIN_PRICE_USD", "35"),
            "MAX_CHECKS": os.environ.get("INSTABOX_MAX_CHECKS", "10"),
            "MAX_SWAPS_PER_RUN": os.environ.get("INSTABOX_MAX_SWAPS", "2"),
        },
    }

    try:
        r = requests.post(
            f"{INSTABOX_API_BASE}/v1/machines/{machine_id}/exec",
            headers={
                "X-API-Key": api_key,
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout_sec,
        )
        if not r.ok:
            return {"ok": False, "error": f"InstaBox exec HTTP {r.status_code}"}
        body = r.json()
        stdout = (body.get("stdout") or "").strip()
        stderr = (body.get("stderr") or "").strip()
        exit_code = body.get("exitCode", -1)
        return {
            "ok": exit_code == 0,
            "exit_code": exit_code,
            "stdout": stdout[-1800:],
            "stderr": stderr[-600:],
        }
    except requests.Timeout:
        return {
            "ok": False,
            "error": "exec timed out (worker may still finish in background)",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def fetch_weekly_price_digest(timeout_sec: int = 45) -> dict:
    """Query InstaBox /data/anime_deals/prices.db for the 7-day real summary."""
    ready = ensure_machine_running(timeout_sec=35)
    if not ready.get("ok"):
        return ready

    api_key = _get_api_key()
    machine_id = _get_machine_id()
    py_script = """import sqlite3, datetime
c = sqlite3.connect('/data/anime_deals/prices.db')
cut = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=7)).isoformat()
tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
runs = c.execute(
    "SELECT COUNT(*), COALESCE(SUM(checked),0), COALESCE(SUM(swapped),0), "
    "COALESCE(SUM(deduped),0), COALESCE(SUM(drops),0), COALESCE(SUM(dead_images),0), "
    "COALESCE(SUM(warnings),0), COALESCE(SUM(tags_fixed),0) FROM run_history WHERE run_at >= ?",
    (cut,),
).fetchone() if 'run_history' in tables else (0,0,0,0,0,0,0,0)
cursor = c.execute("SELECT value FROM worker_state WHERE key='cursor_offset'").fetchone() if 'worker_state' in tables else None
hist = c.execute("SELECT COUNT(*), COUNT(DISTINCT target_url) FROM price_history").fetchone()
print("InstaBox Weekly Price-History Digest (7d)")
print(f"• Burst Runs: {runs[0]}")
print(f"• Links Checked: {runs[1]} (cursor offset: {cursor[0] if cursor else 0})")
print(f"• OOS/Dup Auto-Swapped: {runs[2]} (duplicate ASINs: {runs[3]})")
print(f"• Regional Tags Repaired: {runs[7]}")
print(f"• Verified Price Drops (>=15%): {runs[4]}")
print(f"• Dead Images Cleared (404/410): {runs[5]}")
print(f"• Slow/Low-Res/CAPTCHA Warnings: {runs[6]}")
print(f"• Total Price Snapshots: {hist[0]} across {hist[1]} unique URLs")
"""
    cmd = f"/data/workspace/venv/bin/python <<'PYEOF'\n{py_script}PYEOF"
    try:
        r = requests.post(
            f"{INSTABOX_API_BASE}/v1/machines/{machine_id}/exec",
            headers={
                "X-API-Key": api_key,
                "Content-Type": "application/json",
            },
            json={"cmd": cmd},
            timeout=timeout_sec,
        )
        if not r.ok:
            return {"ok": False, "error": f"InstaBox HTTP {r.status_code}"}
        body = r.json()
        return {
            "ok": body.get("exitCode", -1) == 0,
            "summary": (body.get("stdout") or "").strip(),
            "error": (body.get("stderr") or "").strip(),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _exec_worker_script(script_name: str, extra_envs: dict | None = None, timeout_sec: int = 60) -> dict:
    """Wake InstaBox if suspended and execute a script inside instabox_worker/."""
    sync_token = _get_sync_token()
    if not sync_token:
        return {"ok": False, "error": "SYNC_API_TOKEN is not set on Render."}

    ready = ensure_machine_running(timeout_sec=45)
    if not ready.get("ok"):
        return ready

    api_key = _get_api_key()
    machine_id = _get_machine_id()
    base = _get_app_base()

    try:
        import runtime_config
        ek_url = runtime_config.get_effective_earnkaro_url() or "__CLEARED__"
        gc_url = runtime_config.get_effective_grabcash_url() or "__CLEARED__"
        ep_url = runtime_config.get_effective_extrape_url() or "__CLEARED__"
        cl_url = runtime_config.get_effective_cuelinks_url() or "__CLEARED__"
        imp_url = runtime_config.get_effective_impact_url() or "__CLEARED__"
    except Exception:
        ek_url = (os.environ.get("EARNKARO_IN_URL") or "").strip()
        gc_url = (os.environ.get("GRABCASH_URL") or "").strip()
        ep_url = (os.environ.get("EXTRAPE_URL") or "").strip()
        cl_url = (os.environ.get("CUELINKS_URL") or "").strip()
        imp_url = (os.environ.get("IMPACT_GLOBAL_URL") or "").strip()

    envs = {
        "APP_BASE_URL": base,
        "RENDER_BASE_URL": base,
        "RENDER_SYNC_URL": f"{base}/api/sync_deals",
        "RENDER_LINKS_URL": f"{base}/api/tracked_links",
        "RENDER_BACKUP_URL": f"{base}/api/backup_export",
        "RENDER_RESTORE_URL": f"{base}/api/restore_backup",
        "SYNC_API_TOKEN": sync_token,
        "EARNKARO_IN_URL": ek_url,
        "GRABCASH_URL": gc_url,
        "EXTRAPE_URL": ep_url,
        "CUELINKS_URL": cl_url,
        "IMPACT_GLOBAL_URL": imp_url,
        "AMAZON_AFFILIATE_TAG": (os.environ.get("AMAZON_AFFILIATE_TAG_US") or os.environ.get("AMAZON_AFFILIATE_TAG") or "animeasthet-20").strip(),
        "AMAZON_AFFILIATE_TAG_US": (os.environ.get("AMAZON_AFFILIATE_TAG_US") or os.environ.get("AMAZON_AFFILIATE_TAG") or "animeasthet-20").strip(),
        "AMAZON_AFFILIATE_TAG_IN": (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or "animeasthet06-21").strip(),
        "AMAZON_IN_TAG": (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or os.environ.get("AMAZON_IN_TAG") or "animeasthet06-21").strip(),
        "AMAZON_AFFILIATE_TAG_DE": (os.environ.get("AMAZON_AFFILIATE_TAG_DE") or "").strip(),
    }
    if extra_envs:
        envs.update(extra_envs)

    payload = {
        "cmd": f"cd /data/workspace/bot/instabox_worker && /data/workspace/venv/bin/python {script_name}",
        "envs": envs,
    }
    try:
        r = requests.post(
            f"{INSTABOX_API_BASE}/v1/machines/{machine_id}/exec",
            headers={
                "X-API-Key": api_key,
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout_sec,
        )
        if not r.ok:
            return {"ok": False, "error": f"InstaBox exec HTTP {r.status_code}"}
        body = r.json()
        stdout = (body.get("stdout") or "").strip()
        stderr = (body.get("stderr") or "").strip()
        exit_code = body.get("exitCode", -1)
        return {
            "ok": exit_code == 0,
            "exit_code": exit_code,
            "stdout": stdout[-1800:],
            "stderr": stderr[-600:],
        }
    except requests.Timeout:
        return {
            "ok": False,
            "error": "exec timed out (worker may still finish in background)",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def run_tag_sweep(timeout_sec: int = 60) -> dict:
    """Run one-shot regional affiliate tag sweep on InstaBox."""
    return _exec_worker_script("tag_sweep.py", timeout_sec=timeout_sec)


def run_daily_backup(timeout_sec: int = 45) -> dict:
    """Pull compact Render DB backup snapshot onto InstaBox /data/backups."""
    return _exec_worker_script("backup_sync.py", timeout_sec=timeout_sec)


def run_restore_backup(timeout_sec: int = 45) -> dict:
    """Additive restore from newest InstaBox /data/backups snapshot to Render."""
    return _exec_worker_script("restore_sync.py", timeout_sec=timeout_sec)


def run_anomaly_scan(timeout_sec: int = 45) -> dict:
    """Run daily health/RSS/deals/warnings anomaly scanner on InstaBox."""
    return _exec_worker_script("anomaly_scanner.py", timeout_sec=timeout_sec)


def run_title_cleaner(timeout_sec: int = 90) -> dict:
    """Replace generic 'Anime' titles with real Amazon /dp/ product titles."""
    extra = {}
    or_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if or_key:
        extra["OPENROUTER_API_KEY"] = or_key
    return _exec_worker_script("title_cleaner.py", extra_envs=extra or None, timeout_sec=timeout_sec)


def run_ad_check(timeout_sec: int = 60) -> dict:
    """Run headless Chromium ad-slot health check on /deals."""
    return _exec_worker_script("ad_checker.py", timeout_sec=timeout_sec)


def run_funnel_smoke(timeout_sec: int = 60) -> dict:
    """Run headless Chromium funnel smoke test on a live /p/<code> bridge page."""
    return _exec_worker_script("funnel_smoke.py", timeout_sec=timeout_sec)


def run_in_fashion_finder(timeout_sec: int = 45) -> dict:
    """Check & list Indian anime fashion URLs (Flipkart/Myntra/Ajio) for EarnKaro."""
    return _exec_worker_script("in_fashion_finder.py", timeout_sec=timeout_sec)


def run_anilist_sync(timeout_sec: int = 30) -> dict:
    """Fetch top 25 trending anime titles from AniList public GraphQL API."""
    return _exec_worker_script("anilist_sync.py", timeout_sec=timeout_sec)


def run_unified_pipeline(timeout_sec: int = 150) -> dict:
    """Run atomic Render -> InstaBox -> static hub unified sync pipeline."""
    return _exec_worker_script("unified_pipeline.py", timeout_sec=timeout_sec)


def run_thumbnail_sweep(timeout_sec: int = 90) -> dict:
    """Weekly headless Chromium sweep flagging broken (naturalWidth=0) thumbnails."""
    return _exec_worker_script("thumbnail_sweep.py", timeout_sec=timeout_sec)


def run_pin_enrich(limit: int = 10, timeout_sec: int = 90) -> dict:
    """Run on-demand generic dp_* pin enrichment on InstaBox (skips 404/broken-image checks)."""
    max_n = max(1, min(15, int(limit or 10)))
    return _exec_worker_script(
        "thumbnail_sweep.py",
        extra_envs={"ENRICH_ONLY": "1", "MAX_PIN_ENRICH": str(max_n)},
        timeout_sec=timeout_sec,
    )


def run_demand_finder(query: str, timeout_sec: int = 90) -> dict:
    """Search Amazon.in on InstaBox for a 0-result buying query and stage up to 3 candidates."""
    import shlex
    clean_q = (query or "").strip()[:80]
    if not clean_q:
        return {"ok": False, "error": "empty demand query"}
    return _exec_worker_script(
        f"thumbnail_sweep.py --demand {shlex.quote(clean_q)}",
        timeout_sec=timeout_sec,
    )


def run_build_static_hub(timeout_sec: int = 60) -> dict:
    """Rebuild Cloudflare Pages static anime deals hub inside site/ on InstaBox."""
    return _exec_worker_script("build_static_hub.py", timeout_sec=timeout_sec)
