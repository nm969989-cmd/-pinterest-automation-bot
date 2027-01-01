"""
unified_pipeline.py — Atomic Render + InstaBox + Static Hub Sync Pipeline
=========================================================================
Runs in sequence with graceful per-step error isolation:
  1. Probe Render /health, /api/tracked_links, and /api/public_gallery (counts)
  2. Run thumbnail_sweep.py (if present) and anilist_sync.py (if present)
  3. Run build_static_hub.py combining Low-Price Deals + 4K Art Gallery into site/
  4. Print compact summary + [SUMMARY] ok=... deals=... gallery=... broken_thumbs=...
  5. Optional auto-commit/push site/ ONLY when GITHUB_SYNC_TOKEN is set (never logged)
"""

import base64
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
WORKER_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKER_DIR.parent
LOW_PRICE_MAX_INR = float(os.environ.get("LOW_PRICE_MAX_INR", "2500"))
_TO_INR_RATES = {
    "INR": 1.0,
    "USD": float(os.environ.get("USD_TO_INR_RATE", "93.70")),
    "EUR": 99.45,
    "GBP": 118.50,
    "CAD": 68.50,
    "JPY": 0.62,
}


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or DEFAULT_BASE
    ).strip().rstrip("/")


def _step_probe_render(base_url: str, sync_token: str) -> dict:
    info = {
        "health_ok": False,
        "deals_total": 0,
        "gallery_total": 0,
    }
    try:
        r = requests.get(f"{base_url}/health", timeout=15)
        info["health_ok"] = bool(r.ok and (r.json() or {}).get("status") == "ok")
        print(f"[{'OK' if info['health_ok'] else 'WARN'}] /health HTTP {r.status_code}")
    except Exception as e:
        print(f"[WARN] /health check failed: {e}")

    if sync_token:
        try:
            r = requests.get(
                f"{base_url}/api/tracked_links?limit=1&offset=0",
                headers={
                    "Authorization": f"Bearer {sync_token}",
                    "X-Sync-Token": sync_token,
                    "Accept": "application/json",
                },
                timeout=15,
            )
            if r.ok:
                data = r.json() if isinstance(r.json(), dict) else {}
                info["deals_total"] = int(data.get("total") or 0)
                print(f"[OK] /api/tracked_links total={info['deals_total']}")
            else:
                print(f"[WARN] /api/tracked_links HTTP {r.status_code}")
        except Exception as e:
            print(f"[WARN] /api/tracked_links check failed: {e}")
    else:
        print("[WARN] SYNC_API_TOKEN unset — skipping authenticated tracked_links count")

    try:
        r = requests.get(f"{base_url}/api/public_gallery?limit=1&offset=0", timeout=15)
        if r.ok:
            data = r.json()
            if isinstance(data, dict):
                info["gallery_total"] = int(data.get("total") or 0)
            print(f"[OK] /api/public_gallery total={info['gallery_total']}")
        else:
            print(f"[WARN] /api/public_gallery HTTP {r.status_code}")
    except Exception as e:
        print(f"[WARN] /api/public_gallery check failed: {e}")

    return info


def _step_thumbnail_sweep(base_url: str) -> tuple[int, int, int, int, int]:
    try:
        try:
            from thumbnail_sweep import run_thumbnail_sweep
        except ImportError:
            from instabox_worker.thumbnail_sweep import run_thumbnail_sweep
        res = run_thumbnail_sweep(base_url)
        broken = res.get("broken") or []
        dead_asins = res.get("dead_asins") or []
        oos_asins = res.get("oos_asins") or []
        replacements_staged = int(res.get("replacements_staged") or 0)
        pin_enriched = int(res.get("pin_enriched") or 0)
        return len(broken), len(dead_asins), len(oos_asins), replacements_staged, pin_enriched
    except Exception as e:
        print(f"[WARN] thumbnail_sweep skipped: {e}")
        return 0, 0, 0, 0, 0


def _step_audit_over_budget(base_url: str, sync_token: str) -> int:
    """Flag tracked_links whose conservative INR price exceeds LOW_PRICE_MAX_INR (paginated)."""
    if not sync_token:
        return 0
    flagged = 0
    headers = {
        "Authorization": f"Bearer {sync_token}",
        "X-Sync-Token": sync_token,
        "Accept": "application/json",
    }
    try:
        offset = 0
        page_size = 100
        for _ in range(5):
            r = requests.get(
                f"{base_url}/api/tracked_links?limit={page_size}&offset={offset}",
                headers=headers,
                timeout=15,
            )
            if not r.ok:
                break
            body = r.json()
            if not isinstance(body, dict):
                break
            rows = body.get("links") or body.get("items") or []
            if not isinstance(rows, list) or not rows:
                break
            for row in rows:
                if not isinstance(row, dict):
                    continue
                raw_p = row.get("last_price")
                if raw_p in (None, "", 0):
                    continue
                try:
                    price = float(raw_p)
                except (TypeError, ValueError):
                    continue
                cur = str(row.get("price_currency") or "USD").strip().upper()
                rate = _TO_INR_RATES.get(cur)
                if not rate:
                    continue
                inr_est = price * rate
                if inr_est > LOW_PRICE_MAX_INR:
                    flagged += 1
                    print(f"[OVER_BUDGET] {row.get('code', '?')} ~INR {inr_est:.0f} > {LOW_PRICE_MAX_INR:.0f}")
            next_raw = body.get("next_offset")
            total_raw = body.get("total")
            if next_raw is not None:
                try:
                    next_offset = int(next_raw)
                except (TypeError, ValueError):
                    next_offset = offset + len(rows)
                if next_offset <= offset:
                    break
                offset = next_offset
            else:
                offset += len(rows)
            if total_raw is not None:
                try:
                    if offset >= int(total_raw):
                        break
                except (TypeError, ValueError):
                    pass
            elif len(rows) < page_size:
                break
    except Exception as e:
        print(f"[WARN] over_budget audit skipped: {e}")
    return flagged


def _step_discover_in_fashion(base_url: str = "", sync_token: str = "") -> int:
    """Non-blocking discovery of Indian fashion deals; forwards verified /dp/ candidates to Render."""
    try:
        try:
            from in_fashion_finder import find_indian_fashion_deals
        except ImportError:
            from instabox_worker.in_fashion_finder import find_indian_fashion_deals
        res = find_indian_fashion_deals()
        items = res.get("verified") or []
        count = len(items)
        submitted = 0
        if base_url and sync_token and items:
            headers = {
                "Authorization": f"Bearer {sync_token}",
                "X-Sync-Token": sync_token,
                "Content-Type": "application/json",
            }
            for it in items[:10]:
                if not isinstance(it, dict):
                    continue
                t_url = str(it.get("target_url") or it.get("url") or "").strip()
                code = str(it.get("code") or "").strip()
                if not code or "/dp/" not in t_url or "amazon." not in t_url.lower():
                    continue
                try:
                    pr = requests.post(
                        f"{base_url.rstrip('/')}/api/candidates",
                        json={
                            "code": code,
                            "target_url": t_url,
                            "anime_name": str(it.get("anime_name") or it.get("anime") or "Anime"),
                            "title": str(it.get("title") or "Anime Merch"),
                            "category": str(it.get("category") or "general"),
                            "image_url": str(it.get("image_url") or ""),
                            "last_price": it.get("last_price"),
                            "prev_price": it.get("prev_price"),
                            "price_currency": str(
                                it.get("price_currency") or it.get("currency") or "INR"
                            ).strip().upper(),
                            "source": "instabox",
                        },
                        headers=headers,
                        timeout=10,
                    )
                    if pr.status_code in (200, 201):
                        submitted += 1
                except Exception:
                    continue
        print(f"[DISCOVER] count={count} submitted={submitted}")
        return count
    except Exception as e:
        print(f"[WARN] in_fashion_finder discovery skipped: {e}")
        return 0


def _step_anilist_sync() -> int:
    try:
        try:
            from anilist_sync import save_trending_cache
        except ImportError:
            from instabox_worker.anilist_sync import save_trending_cache
        res = save_trending_cache()
        return len(res.get("titles") or [])
    except Exception as e:
        print(f"[WARN] anilist_sync skipped: {e}")
        return 0


def _step_build_hub(base_url: str) -> dict:
    try:
        try:
            from build_static_hub import build_static_hub
        except ImportError:
            from instabox_worker.build_static_hub import build_static_hub
        return build_static_hub(render_base=base_url) or {}
    except Exception as e:
        print(f"[WARN] build_static_hub failed: {e}")
        return {"ok": False, "error": str(e)}


def _step_optional_git_push() -> bool:
    token = (os.environ.get("GITHUB_SYNC_TOKEN") or "").strip()
    if not token:
        print("[INFO] GITHUB_SYNC_TOKEN unset — skipping auto-push of site/")
        return False

    repo_url = (os.environ.get("GITHUB_SYNC_REPO") or "").strip()
    try:
        # Stage site/ and functions/r/ (when edge redirect function exists)
        stage_paths = ["site/"]
        if (REPO_ROOT / "functions" / "r" / "[code].js").exists():
            stage_paths.append("functions/r/")
        subprocess.run(
            ["git", "add", *stage_paths],
            cwd=str(REPO_ROOT),
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        diff_res = subprocess.run(
            ["git", "diff", "--cached", "--quiet", "--", *stage_paths],
            cwd=str(REPO_ROOT),
            capture_output=True,
            timeout=15,
        )
        staged_label = ", ".join(stage_paths)
        if diff_res.returncode == 0:
            print(f"[OK] {staged_label} unchanged — no commit needed")
            return True

        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        subprocess.run(
            ["git", "commit", "-m", f"Auto-sync static hub ({stamp})"],
            cwd=str(REPO_ROOT),
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )

        # Resolve push target without ever printing/logging the token
        if not repo_url:
            rem = subprocess.run(
                ["git", "remote", "get-url", "origin"],
                cwd=str(REPO_ROOT),
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            origin_url = (rem.stdout or "").strip()
            if origin_url.startswith("https://"):
                repo_url = origin_url
        if repo_url.startswith("https://"):
            bare = repo_url[len("https://"):]
            if "@" in bare:
                bare = bare.split("@", 1)[1]
            clean_url = f"https://{bare}"
            basic_b64 = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
            push_env = os.environ.copy()
            push_env["GIT_TERMINAL_PROMPT"] = "0"
            push_env["GIT_CONFIG_COUNT"] = "1"
            push_env["GIT_CONFIG_KEY_0"] = "http.extraheader"
            push_env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {basic_b64}"
            push_res = subprocess.run(
                ["git", "push", clean_url, "HEAD:master"],
                cwd=str(REPO_ROOT),
                env=push_env,
                capture_output=True,
                text=True,
                timeout=45,
            )
            if push_res.returncode == 0:
                print("[OK] Pushed updated site/ to remote")
                return True
            print(f"[WARN] git push failed (exit {push_res.returncode})")
            return False
        print("[WARN] GITHUB_SYNC_TOKEN set but no HTTPS remote URL available")
        return False
    except Exception as e:
        err_safe = str(e).replace(token, "***")
        print(f"[WARN] Optional git sync skipped: {err_safe}")
        return False


def _step_backup_sync(base_url: str, sync_token: str) -> bool:
    try:
        try:
            from backup_sync import run_backup_sync
        except ImportError:
            from instabox_worker.backup_sync import run_backup_sync
        res = run_backup_sync(base_url=base_url, token=sync_token) or {}
        return bool(res.get("ok"))
    except Exception as e:
        print(f"[WARN] backup_sync skipped: {e}")
        return False


def _step_anomaly_scan(base_url: str) -> int:
    try:
        try:
            from anomaly_scanner import scan_anomalies
        except ImportError:
            from instabox_worker.anomaly_scanner import scan_anomalies
        res = scan_anomalies(base_url) or {}
        return len(res.get("issues") or [])
    except Exception as e:
        print(f"[WARN] anomaly_scanner skipped: {e}")
        return 0


def _step_redirect_guard(base_url: str) -> bool:
    try:
        try:
            from redirect_guard import check_redirect_chain
        except ImportError:
            from instabox_worker.redirect_guard import check_redirect_chain
        res = check_redirect_chain(base_url, "dp_B0G3PDDZ7P", expected_tag="animeasthet06-21") or {}
        ok = bool(res.get("ok"))
        print(f"[{'OK' if ok else 'WARN'}] redirect_guard dp_B0G3PDDZ7P ok={ok}")
        return ok
    except Exception as e:
        print(f"[WARN] redirect_guard skipped: {e}")
        return False


def _step_probe_cloudflare_edge() -> bool:
    edge_base = (
        os.environ.get("PUBLIC_SITE_URL")
        or os.environ.get("SITE_BASE_URL")
        or os.environ.get("CF_PAGES_URL")
        or "https://animanoizing.pages.dev"
    ).strip().rstrip("/")
    try:
        home = requests.get(f"{edge_base}/", timeout=15)
        home_ok = home.status_code == 200
        redir = requests.get(f"{edge_base}/r/dp_B0G3PDDZ7P", allow_redirects=False, timeout=15)
        loc = (redir.headers.get("Location") or "")
        redir_ok = redir.status_code == 302 and "animeasthet06-21" in loc
        sm = requests.get(f"{edge_base}/sitemap.xml", timeout=15)
        sm_ok = sm.status_code == 200 and "<loc>" in (sm.text or "")
        edge_ok = home_ok and redir_ok and sm_ok
        print(
            f"[{'OK' if edge_ok else 'WARN'}] cloudflare_edge home={home.status_code} "
            f"r_status={redir.status_code} tag_ok={'animeasthet06-21' in loc} sitemap_ok={sm_ok}"
        )
        return edge_ok
    except Exception as e:
        print(f"[WARN] cloudflare_edge probe skipped: {e}")
        return False


def ping_gsc_sitemap(site_base: str = "") -> str:
    """Return canonical sitemap URL ready for Google Search Console submission (zero deprecated ping calls)."""
    base = (
        site_base
        or os.environ.get("PUBLIC_SITE_URL")
        or os.environ.get("SITE_BASE_URL")
        or "https://animanoizing.pages.dev"
    ).strip().rstrip("/")
    sm_url = f"{base}/sitemap.xml"
    print(f"[INFO] Canonical sitemap URL (custom-domain ready via PUBLIC_SITE_URL): {sm_url}")
    return sm_url


def _step_r2_wallpaper_mirror() -> int:
    """Optionally mirror broken/slow pure gallery wallpapers to R2 when all 5 R2_* vars exist."""
    r2_keys = (
        "R2_ACCOUNT_ID",
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
        "R2_BUCKET",
        "R2_PUBLIC_BASE",
    )
    if not all((os.environ.get(k) or "").strip() for k in r2_keys):
        print("[INFO] R2_* env vars incomplete — skipping R2 wallpaper mirror")
        return 0
    script = WORKER_DIR / "r2_wallpaper_sync.py"
    if not script.exists():
        print("[WARN] r2_wallpaper_sync.py not found — skipping R2 mirror")
        return 0
    secrets = [(os.environ.get(k) or "").strip() for k in ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_ACCOUNT_ID")]
    secrets = [s for s in secrets if s]
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--only-broken", "--upload"],
            cwd=str(WORKER_DIR),
            capture_output=True,
            text=True,
            timeout=90,
        )
        out = proc.stdout or ""
        m = re.search(r"uploaded=(\d+)", out)
        mirrored = int(m.group(1)) if m else 0
        if proc.returncode == 0:
            print(f"[OK] r2_wallpaper_mirror r2_mirrored={mirrored}")
        else:
            err_safe = (proc.stderr or out)[-200:]
            for s in secrets:
                err_safe = err_safe.replace(s, "***")
            print(f"[WARN] r2_wallpaper_mirror exited {proc.returncode}: {err_safe}")
        return mirrored
    except Exception as e:
        err_safe = str(e)
        for s in secrets:
            err_safe = err_safe.replace(s, "***")
        print(f"[WARN] r2_wallpaper_mirror skipped: {err_safe}")
        return 0


def _step_tag_audit_and_backlinks() -> tuple[bool, int, int]:
    """
    Lightweight Pass 28 multi-hop tag audit + 3-strike archive summary + backlink sample.
    Returns (tag_audit_ok, archived_3strike, backlinks_ok).
    """
    tag_audit_ok = True
    archived_3strike = 0
    backlinks_ok = 0

    try:
        try:
            from redirect_guard import audit_affiliate_hops
        except ImportError:
            from instabox_worker.redirect_guard import audit_affiliate_hops
        res = audit_affiliate_hops() or {}
        tag_audit_ok = bool(res.get("ok", True))
    except Exception as e:
        print(f"[WARN] tag_audit skipped: {e}")

    try:
        parent_str = str(REPO_ROOT)
        if parent_str not in sys.path:
            sys.path.insert(0, parent_str)
        from automation_loops import run_3strike_archive_sweep, run_weekly_backlink_health
        try:
            arc_res = run_3strike_archive_sweep() or {}
            archived_3strike = int(arc_res.get("archived") or 0)
        except Exception as _ae:
            print(f"[WARN] 3-strike archive step skipped: {_ae}")
        try:
            bl_res = run_weekly_backlink_health(limit=6) or {}
            backlinks_ok = int(bl_res.get("healthy") or 0)
        except Exception as _be:
            print(f"[WARN] backlink health step skipped: {_be}")
    except Exception as e:
        print(f"[INFO] automation_loops unavailable in isolated worker: {e}")

    print(
        f"[OK] tag_audit_and_backlinks tag_audit_ok={tag_audit_ok} "
        f"archived_3strike={archived_3strike} backlinks_ok={backlinks_ok}"
    )
    return tag_audit_ok, archived_3strike, backlinks_ok


def run_unified_pipeline() -> dict:
    base_url = _get_base_url()
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
    synced_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"[INFO] Starting unified pipeline against {base_url} at {synced_at}")
    probe = _step_probe_render(base_url, sync_token)
    broken_thumbs, dead_asins, oos_asins, replacements_staged, pin_enriched = _step_thumbnail_sweep(base_url)
    over_budget = _step_audit_over_budget(base_url, sync_token)
    discovered = _step_discover_in_fashion(base_url, sync_token)
    trending_count = _step_anilist_sync()
    r2_mirrored = _step_r2_wallpaper_mirror()
    hub_res = _step_build_hub(base_url)
    pushed = _step_optional_git_push()
    backup_ok = _step_backup_sync(base_url, sync_token)
    anomalies = _step_anomaly_scan(base_url)
    redirect_ok = _step_redirect_guard(base_url)
    edge_ok = _step_probe_cloudflare_edge()
    tag_audit_ok, archived_3strike, backlinks_ok = _step_tag_audit_and_backlinks()
    ping_gsc_sitemap()

    deals_count = int(hub_res.get("items") or probe.get("deals_total") or 0)
    gallery_count = int(hub_res.get("gallery") or probe.get("gallery_total") or 0)
    ok = bool(probe.get("health_ok")) and bool(hub_res.get("ok", True))

    print(
        f"[SUMMARY] ok={ok} deals={deals_count} gallery={gallery_count} "
        f"broken_thumbs={broken_thumbs} dead_asins={dead_asins} oos_asins={oos_asins} "
        f"replacements_staged={replacements_staged} pin_enriched={pin_enriched} "
        f"over_budget={over_budget} discovered={discovered} trending={trending_count} "
        f"r2_mirrored={r2_mirrored} pushed={pushed} backup_ok={backup_ok} anomalies={anomalies} "
        f"redirect_ok={redirect_ok} edge_ok={edge_ok} tag_audit_ok={tag_audit_ok} "
        f"archived_3strike={archived_3strike} backlinks_ok={backlinks_ok} synced_at={synced_at}"
    )
    return {
        "ok": ok,
        "deals": deals_count,
        "gallery": gallery_count,
        "broken_thumbs": broken_thumbs,
        "dead_asins": dead_asins,
        "oos_asins": oos_asins,
        "replacements_staged": replacements_staged,
        "pin_enriched": pin_enriched,
        "over_budget": over_budget,
        "discovered": discovered,
        "trending": trending_count,
        "r2_mirrored": r2_mirrored,
        "pushed": pushed,
        "backup_ok": backup_ok,
        "anomalies": anomalies,
        "redirect_ok": redirect_ok,
        "edge_ok": edge_ok,
        "tag_audit_ok": tag_audit_ok,
        "archived_3strike": archived_3strike,
        "backlinks_ok": backlinks_ok,
        "synced_at": synced_at,
    }


if __name__ == "__main__":
    result = run_unified_pipeline()
    sys.exit(0 if result.get("ok") else 1)
