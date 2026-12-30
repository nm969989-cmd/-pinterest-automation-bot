"""
anilist_sync.py — Public AniList Trending Anime Keyword Sync (No API Key)
==========================================================================
Fetches the top 25 trending/airing anime titles from https://graphql.anilist.co
in a single request (well within AniList's 30 req/min public limit) and saves
them to /data/anime_deals/trending_anime.json for SEO & title enrichment.
"""

import json
import os
import sys
from pathlib import Path
import requests

ANILIST_URL = "https://graphql.anilist.co"
OUT_PATH = os.environ.get("TRENDING_OUT_PATH", "/data/anime_deals/trending_anime.json")

QUERY = """
query {
  Page(page: 1, perPage: 25) {
    media(type: ANIME, sort: TRENDING_DESC) {
      id
      title {
        english
        romaji
      }
      genres
      averageScore
    }
  }
}
"""


def fetch_trending_anime(timeout: int = 15) -> dict:
    try:
        r = requests.post(
            ANILIST_URL,
            json={"query": QUERY},
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=timeout,
        )
        if not r.ok:
            return {"ok": False, "error": f"AniList HTTP {r.status_code}", "titles": []}
        body = r.json()
        media = (((body or {}).get("data") or {}).get("Page") or {}).get("media") or []
        items = []
        for m in media:
            if not isinstance(m, dict):
                continue
            t = m.get("title") or {}
            name = (t.get("english") or t.get("romaji") or "").strip()
            if name:
                items.append({
                    "id": m.get("id"),
                    "title": name,
                    "genres": m.get("genres") or [],
                    "score": m.get("averageScore"),
                })
        return {"ok": True, "titles": items, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120], "titles": []}


def _push_to_render(items: list[dict]) -> int:
    sync_url = (os.environ.get("RENDER_SYNC_URL") or "").strip()
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
    if not sync_url or not sync_token:
        return 0
    titles = [str(i.get("title") or "").strip() for i in items if i.get("title")]
    if not titles:
        return 0
    try:
        r = requests.post(
            sync_url,
            headers={
                "Authorization": f"Bearer {sync_token}",
                "X-Sync-Token": sync_token,
                "Content-Type": "application/json",
            },
            json={"deals": [], "trending_anime": titles[:25]},
            timeout=15,
        )
        if r.ok:
            print(f"[SYNC] Pushed {len(titles[:25])} trending anime titles to Render")
            return len(titles[:25])
        print(f"[WARN] Render trending sync HTTP {r.status_code}")
    except Exception as e:
        print(f"[WARN] Render trending sync failed: {e}")
    return 0


def save_trending_cache(out_path: str = OUT_PATH) -> dict:
    res = fetch_trending_anime()
    if not res.get("ok"):
        print(f"[WARN] {res.get('error')}")
        return res
    try:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res["titles"], indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[WARN] Could not write cache {out_path}: {e}")
    top_names = [i["title"] for i in res["titles"][:10]]
    print(f"[OK] Fetched {len(res['titles'])} trending anime from AniList:")
    for idx, name in enumerate(top_names, start=1):
        print(f"  {idx}. {name}")
    _push_to_render(res["titles"])
    print(f"[SUMMARY] ok=True count={len(res['titles'])}")
    return res


if __name__ == "__main__":
    out = save_trending_cache()
    sys.exit(0 if out.get("ok") else 1)
