"""
backup_sync.py — Daily Gzipped Render Database Snapshot Exporter
=================================================================
Pulls `GET /api/backup_export` (Bearer `SYNC_API_TOKEN`), saves a gzipped
JSON snapshot to `/data/backups/render_backup_YYYY-MM-DD.json.gz`, and
prunes older snapshots so at most the latest 14 backups remain.
"""

import datetime
import gzip
import json
import os
import sys
import urllib.error
import urllib.request

BACKUP_DIR = os.environ.get("BACKUP_DIR", "/data/backups")
MAX_BACKUPS = 14


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or "https://pinterest-automation-bot.onrender.com"
    ).strip().rstrip("/")


def _today_ist() -> str:
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")


def _prune_old_backups(backup_dir: str, keep: int = MAX_BACKUPS) -> int:
    files = sorted(
        f for f in os.listdir(backup_dir)
        if f.startswith("render_backup_") and f.endswith(".json.gz")
    )
    removed = 0
    while len(files) > keep:
        oldest = files.pop(0)
        try:
            os.remove(os.path.join(backup_dir, oldest))
            removed += 1
        except OSError as e:
            print(f"[WARN] Could not remove old backup {oldest}: {e}")
    return removed


def run_backup_sync(base_url: str = "", token: str = "", backup_dir: str = "") -> dict:
    """
    Pulls /api/backup_export and writes gzipped JSON snapshot, keeping latest 14 files.
    """
    base = (base_url or _get_base_url()).rstrip("/")
    tok = (token if token else os.environ.get("SYNC_API_TOKEN", "")).strip()
    out_dir = backup_dir or BACKUP_DIR

    if not tok:
        print("[WARN] SYNC_API_TOKEN is not set — skipping backup export.")
        print("[SUMMARY] ok=False reason=missing_token")
        return {"ok": False, "path": "", "bytes": 0, "pruned": 0}

    url = f"{base}/api/backup_export"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {tok}",
            "Accept": "application/json",
            "User-Agent": "InstaBox-BackupSync/1.0",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw_bytes = resp.read()
        # Validate JSON before writing
        parsed = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("Backup payload is not a JSON object")
    except urllib.error.HTTPError as e:
        print(f"[WARN] GET {url} failed: HTTP {e.code} {e.reason}")
        print(f"[SUMMARY] ok=False status={e.code}")
        return {"ok": False, "path": "", "bytes": 0, "pruned": 0}
    except Exception as e:
        print(f"[WARN] Backup fetch/parse failed: {e}")
        print("[SUMMARY] ok=False reason=fetch_error")
        return {"ok": False, "path": "", "bytes": 0, "pruned": 0}

    os.makedirs(out_dir, exist_ok=True)
    snap_name = f"render_backup_{_today_ist()}.json.gz"
    snap_path = os.path.join(out_dir, snap_name)
    tmp_path = snap_path + ".tmp"

    try:
        with gzip.open(tmp_path, "wb") as gz:
            gz.write(raw_bytes)
        os.replace(tmp_path, snap_path)
    except Exception as e:
        print(f"[WARN] Failed to write snapshot {snap_path}: {e}")
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        print("[SUMMARY] ok=False reason=write_error")
        return {"ok": False, "path": "", "bytes": 0, "pruned": 0}

    size_bytes = os.path.getsize(snap_path)
    pruned = _prune_old_backups(out_dir, keep=MAX_BACKUPS)
    print(f"[OK] Saved {snap_path} ({size_bytes} bytes gz, raw {len(raw_bytes)} bytes)")
    if pruned:
        print(f"[OK] Pruned {pruned} old backup(s) (keeping latest {MAX_BACKUPS}).")
    print(f"[SUMMARY] ok=True path={snap_path} bytes={size_bytes} pruned={pruned}")
    return {"ok": True, "path": snap_path, "bytes": size_bytes, "pruned": pruned}


if __name__ == "__main__":
    result = run_backup_sync()
    if not result["ok"]:
        sys.exit(1)
