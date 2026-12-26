"""
ifttt_hooks.py — Dynamic IFTTT Description Hook A/B Split
==========================================================
IFTTT's Pinterest `Create pin` action uses a single Description field ({{Value2}})
for both title and body text. This module A/B tests two high-converting hook
templates and automatically promotes the winning template once both reach
sufficient impressions.
"""

import json
import random
import threading
from logger import get_logger
import runtime_config

logger = get_logger(__name__)
_stats_lock = threading.Lock()

KEY_HOOK_STATS = "runtime_ifttt_hook_stats"

HOOK_TEMPLATES = {
    "wallpaper_merch": (
        "{title}\n\n"
        "{body}\n\n"
        "Tap the link for the 4K Wallpaper + {anime} Merch & Posters.\n"
        "#AnimeWallpaper #4KWallpaper #AnimeMerch"
    ),
    "character_highlight": (
        "✨ {title}\n\n"
        "{body}\n\n"
        "Curated {anime} art — tap to explore posters, figures & HD drop.\n"
        "#AnimeArt #OtakuDecor #AnimePoster"
    ),
}

DEFAULT_STATS = {
    "wallpaper_merch": {"impressions": 0, "clicks": 0},
    "character_highlight": {"impressions": 0, "clicks": 0},
}


def _load_stats() -> dict:
    raw = runtime_config.get_setting(KEY_HOOK_STATS, "")
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                out = {k: dict(v) for k, v in DEFAULT_STATS.items()}
                for k in out:
                    if isinstance(data.get(k), dict):
                        out[k]["impressions"] = int(data[k].get("impressions", 0))
                        out[k]["clicks"] = int(data[k].get("clicks", 0))
                return out
        except Exception:
            pass
    return {k: dict(v) for k, v in DEFAULT_STATS.items()}


def _save_stats(stats: dict) -> None:
    try:
        runtime_config.set_setting(KEY_HOOK_STATS, json.dumps(stats), sync=False)
    except Exception as e:
        logger.debug(f"[IFTTTHooks] Failed to save stats: {e}")


def get_hook_stats() -> dict:
    """Return variant stats and current winning variant (or 'exploring')."""
    stats = _load_stats()
    variants = list(HOOK_TEMPLATES.keys())
    ready = all(stats[v]["impressions"] >= 10 for v in variants)
    winner = "exploring"
    if ready:
        winner = max(
            variants,
            key=lambda v: stats[v]["clicks"] / max(1, stats[v]["impressions"]),
        )
    return {"stats": stats, "winner": winner, "ready": ready}


def pick_hook_variant(stats_override: dict = None) -> str:
    """80/20 exploit/explore picker once each variant reaches 10 impressions."""
    info = get_hook_stats() if stats_override is None else stats_override
    if info.get("ready") and info.get("winner") in HOOK_TEMPLATES:
        if random.random() < 0.8:
            return info["winner"]
    return random.choice(list(HOOK_TEMPLATES.keys()))


def record_hook_impression(variant: str) -> None:
    if variant not in HOOK_TEMPLATES:
        return
    with _stats_lock:
        stats = _load_stats()
        stats[variant]["impressions"] += 1
        _save_stats(stats)


def record_hook_click(variant: str) -> None:
    if variant not in HOOK_TEMPLATES:
        return
    with _stats_lock:
        stats = _load_stats()
        stats[variant]["clicks"] += 1
        _save_stats(stats)


def format_ifttt_description(
    title: str,
    description: str = "",
    anime_name: str = "Anime",
    variant: str = "",
    record_impression: bool = True,
) -> tuple[str, str]:
    """
    Format IFTTT {{Value2}} description capped at 500 characters.
    Returns (formatted_text, variant_used).
    """
    chosen = variant if variant in HOOK_TEMPLATES else pick_hook_variant()
    safe_title = (title or "Anime Art").strip()[:100]
    safe_anime = (anime_name or "Anime").strip()[:40]
    # Keep body concise so the CTA and hashtags always fit inside 500 chars
    body_budget = max(60, 320 - len(safe_title))
    safe_body = (description or "").strip().replace("\r\n", " ").replace("\n", " ")[:body_budget].strip()

    text = HOOK_TEMPLATES[chosen].format(
        title=safe_title,
        body=safe_body,
        anime=safe_anime,
    )
    # Clean blank double-newlines when body is empty
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    text = text.strip()[:500]

    if record_impression:
        record_hook_impression(chosen)
    return text, chosen


def format_hook_stats_message() -> str:
    """Build a concise Telegram summary of IFTTT Hook A/B results."""
    info = get_hook_stats()
    stats = info["stats"]
    lines = [
        "🧪 *IFTTT Hook A/B Split*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]
    for name, data in stats.items():
        imps = data["impressions"]
        clks = data["clicks"]
        ctr = f"{(clks / imps * 100):.1f}%" if imps else "0.0%"
        badge = " 🏆" if info["winner"] == name else ""
        lines.append(f"• `{name}`{badge}: {imps} sent | {clks} clicks ({ctr})")
    lines.append("")
    if info["ready"]:
        lines.append(f"Winner: `{info['winner']}` (80% traffic / 20% test)")
    else:
        lines.append("Status: Exploring (needs ≥10 sends per template to lock winner)")
    return "\n".join(lines)
