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
        "BRIDGE_AD_CONFIGURED": bool((os.environ.get("BRIDGE_AD_HTML") or "").strip() or ad_direct),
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
            "PRICE_DROP_THRESHOLD": os.environ.get("PRICE_DROP_THRESHOLD", "15"),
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
    except Exception as e:
        return {"ok": False, "error": str(e)}
