"""
restore_sync.py — Additive Restore from Latest InstaBox Backup Snapshot
========================================================================
Reads the newest `/data/backups/render_backup_*.json.gz` file and posts it
to Render's protected `POST /api/restore_backup` endpoint (INSERT OR IGNORE).
Supports `--dry-run`.
"""
import gzip
import json
import os
import sys
from pathlib import Path
import requests

BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", "/data/backups"))
RENDER_RESTORE_URL = os.environ.get(
    "RENDER_RESTORE_URL",
    "https://pinterest-automation-bot.onrender.com/api/restore_backup",
).strip()
SYNC_API_TOKEN = os.environ.get("SYNC_API_TOKEN", "").strip()


def run_restore(dry_run: bool = False) -> dict:
    if not BACKUP_DIR.exists():
        print(f"[WARN] Backup directory not found: {BACKUP_DIR}")
        return {"ok": False, "error": "backup dir missing"}
    files = sorted(BACKUP_DIR.glob("render_backup_*.json.gz"), reverse=True)
    if not files:
        print("[WARN] No backup snapshots found.")
        return {"ok": False, "error": "no snapshots"}
    latest = None
    payload = None
    for candidate in files:
        try:
            with gzip.open(candidate, "rt", encoding="utf-8") as fh:
                parsed = json.load(fh)
            if isinstance(parsed, dict):
                latest = candidate
                payload = parsed
                break
        except (OSError, EOFError, json.JSONDecodeError, ValueError) as exc:
            print(f"[WARN] Skipping corrupt backup {candidate.name}: {exc}")
    if latest is None or payload is None:
        print("[WARN] All backup snapshots failed to load.")
        return {"ok": False, "error": "all snapshots corrupt"}
    tl_cnt = len(payload.get("tracked_links") or [])
    meta_cnt = len(payload.get("bot_metadata") or [])
    if dry_run or not SYNC_API_TOKEN:
        print(f"[OK] DRY RUN {latest.name}: tracked_links={tl_cnt} bot_metadata={meta_cnt}")
        return {"ok": True, "dry_run": True, "file": latest.name, "tracked_links": tl_cnt, "bot_metadata": meta_cnt}

    resp = requests.post(
        RENDER_RESTORE_URL,
        headers={"Authorization": f"Bearer {SYNC_API_TOKEN}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    print(f"[{'OK' if resp.ok else 'WARN'}] HTTP {resp.status_code}: {resp.text[:300]}")
    return {"ok": resp.ok, "status": resp.status_code, "file": latest.name, "body": resp.text[:300]}


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv[1:]
    res = run_restore(dry_run=dry)
    print(f"[SUMMARY] ok={res.get('ok')} dry_run={dry} file={res.get('file', '')}")
    sys.exit(0 if res.get("ok") else 1)
