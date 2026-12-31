"""
ifttt_hooks.py — Dynamic IFTTT Description Hook Templates
==========================================================
Thin compatibility wrapper over ab_tester.py's unified experiment ledger.
NO duplicate JSON stats storage lives here.
"""

from __future__ import annotations

import html as _html
import random

import ab_tester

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


def get_hook_stats() -> dict:
    """Return variant stats and current winning variant (or 'exploring') from ab_tester."""
    board = ab_tester.get_hook_leaderboard()
    stats = {k: {"impressions": 0, "clicks": 0, "outbound_clicks": 0, "saves": 0} for k in HOOK_TEMPLATES}
    for row in board:
        k = row["hook_key"]
        if k in stats:
            stats[k] = {
                "impressions": row["impressions"],
                "clicks": row["clicks"],
                "outbound_clicks": row["outbound_clicks"],
                "saves": row["saves"],
            }

    variants = list(HOOK_TEMPLATES.keys())
    ready = False
    winner = "exploring"
    if len(variants) >= 2:
        ev = ab_tester.evaluate_hook_winner(variants[0], variants[1])
        ready = bool(not ev["underpowered"] and ev["window_ok"] and ev["winner_hook"])
        if ready and ev["winner_hook"] in HOOK_TEMPLATES:
            winner = ev["winner_hook"]

    return {"stats": stats, "winner": winner, "ready": ready}


def pick_hook_variant(stats_override: dict | None = None) -> str:
    """80/20 exploit/explore picker once ab_tester confirms a statistically significant winner."""
    info = get_hook_stats() if stats_override is None else stats_override
    if info.get("ready") and info.get("winner") in HOOK_TEMPLATES:
        if random.random() < 0.8:
            return info["winner"]
    return random.choice(list(HOOK_TEMPLATES.keys()))


def record_hook_impression(variant: str) -> None:
    if variant not in HOOK_TEMPLATES:
        return
    ab_tester.record_hook_event(variant, "impression", value=1)


def record_hook_click(variant: str) -> None:
    if variant not in HOOK_TEMPLATES:
        return
    ab_tester.record_hook_event(variant, "outbound_click", value=1)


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
    body_budget = max(60, 320 - len(safe_title))
    safe_body = (description or "").strip().replace("\r\n", " ").replace("\n", " ")[:body_budget].strip()

    text = HOOK_TEMPLATES[chosen].format(
        title=safe_title,
        body=safe_body,
        anime=safe_anime,
    )
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    text = text.strip()[:500]

    if record_impression:
        record_hook_impression(chosen)
    return text, chosen


def format_hook_stats_message(html: bool = False) -> str:
    """Build a concise Telegram summary of IFTTT Hook A/B results from ab_tester."""
    info = get_hook_stats()
    stats = info["stats"]
    advisory = ab_tester.run_ab_advisory_check()

    if html:
        lines = [
            "🧪 <b>IFTTT Hook A/B Split</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        ]
    else:
        lines = [
            "🧪 *IFTTT Hook A/B Split*",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        ]

    for name, data in stats.items():
        imps = data["impressions"]
        clks = data["outbound_clicks"]
        ctr = f"{(clks / imps * 100):.1f}%" if imps else "0.0%"
        badge = " 🏆" if info["winner"] == name else ""
        if html:
            lines.append(f"• <code>{_html.escape(name)}</code>{badge}: {imps} sent | {clks} out-clicks ({ctr})")
        else:
            lines.append(f"• `{name}`{badge}: {imps} sent | {clks} out-clicks ({ctr})")

    lines.append("")
    if info["ready"]:
        if html:
            lines.append(f"Winner: <code>{_html.escape(info['winner'])}</code> (80% traffic / 20% test)")
        else:
            lines.append(f"Winner: `{info['winner']}` (80% traffic / 20% test)")
    else:
        lines.append(
            f"Status: Exploring ({_html.escape(advisory['recommendation']) if html else advisory['recommendation']})"
        )
    return "\n".join(lines)
