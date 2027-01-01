"""
ops_scorecard.py — Unified Pulse & Monday 09:00 IST Ops Card (Pass 28)
=======================================================================
Normalizes 4-platform health scorecards and renders compact Telegram Ops
Cards strictly respecting Bot API limits:
  - Body text <= 3,500 chars
  - Every inline button callback_data ASCII <= 40 UTF-8 bytes
  - Total inline buttons <= 12
"""

from __future__ import annotations

from typing import Any

MAX_CARD_CHARS = 3500
MAX_CALLBACK_BYTES = 40
MAX_INLINE_BUTTONS = 12


def _safe_cb(token: str) -> str:
    """Guarantee callback_data is strictly ASCII and <= 40 UTF-8 bytes."""
    clean = "".join(ch for ch in str(token or "") if 32 <= ord(ch) <= 126).strip()
    while len(clean.encode("utf-8")) > MAX_CALLBACK_BYTES:
        clean = clean[:-1]
    return clean or "hub:pulse"


def collect_pulse(report_dict: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize a watchdog report into a Green/Amber/Red Pulse scorecard."""
    rep = report_dict if isinstance(report_dict, dict) else {}
    raw_status = str(rep.get("status") or "amber").strip().lower()
    status = raw_status if raw_status in ("green", "amber", "red") else "amber"
    checks = rep.get("checks") if isinstance(rep.get("checks"), list) else []

    counts = {"green": 0, "amber": 0, "red": 0}
    issues: list[str] = []
    for chk in checks:
        if not isinstance(chk, dict):
            continue
        st = str(chk.get("status") or "amber").strip().lower()
        if st not in counts:
            st = "amber"
        counts[st] += 1
        if st != "green":
            plat = str(chk.get("platform") or "Other")
            name = str(chk.get("name") or "check")
            detail = str(chk.get("detail") or "")[:120]
            issues.append(f"{plat}/{name}: {detail}")

    if isinstance(rep.get("issues"), list) and not issues:
        issues = [str(i)[:160] for i in rep["issues"][:8]]

    media_raw = rep.get("media_health") if isinstance(rep.get("media_health"), dict) else {}
    media_health = {
        "ok": int(media_raw.get("ok") or 0),
        "clear_and_heal": int(media_raw.get("clear_and_heal") or 0),
        "mirror_r2": int(media_raw.get("mirror_r2") or 0),
        "warn_only": int(media_raw.get("warn_only") or 0),
        "updated_at": str(media_raw.get("updated_at") or "")[:32],
    }

    badge = {"green": "🟢 GREEN", "amber": "🟡 AMBER", "red": "🔴 RED"}[status]
    summary = str(rep.get("summary_text") or "").strip()
    if not summary:
        summary = (
            f"4-Platform Pulse: {badge} "
            f"(G:{counts['green']} A:{counts['amber']} R:{counts['red']})"
        )
    if any(media_health[k] for k in ("ok", "clear_and_heal", "mirror_r2", "warn_only")):
        media_line = (
            f"Media: {media_health['ok']} ok | {media_health['clear_and_heal']} heal | "
            f"{media_health['mirror_r2']} r2 | {media_health['warn_only']} warn"
        )
        if media_line not in summary:
            summary = f"{summary}\n{media_line}"

    return {
        "status": status,
        "badge": badge,
        "counts": counts,
        "checks": checks,
        "issues": issues,
        "media_health": media_health,
        "summary_text": summary,
    }


def collect_weekly_ops(data_dict: dict[str, Any] | None) -> dict[str, Any]:
    """Combine 4-platform weekly metrics into a normalized Ops Card snapshot."""
    d = data_dict if isinstance(data_dict, dict) else {}
    cf = d.get("cf_edge") if isinstance(d.get("cf_edge"), dict) else {}
    ren = d.get("render") if isinstance(d.get("render"), dict) else {}
    ib = d.get("instabox") if isinstance(d.get("instabox"), dict) else {}
    blk = d.get("backlinks") if isinstance(d.get("backlinks"), dict) else {}
    geo = d.get("geo_shares_30d") if isinstance(d.get("geo_shares_30d"), dict) else {}
    store_winners = d.get("store_winners") if isinstance(d.get("store_winners"), dict) else {}
    bundle_drops = d.get("bundle_drops") if isinstance(d.get("bundle_drops"), list) else []
    media_raw = d.get("media_health") if isinstance(d.get("media_health"), dict) else {}

    raw_top_series = ren.get("top_series_7d")
    top_series = list(raw_top_series[:5]) if isinstance(raw_top_series, list) else []

    return {
        "cf_edge": {
            "requests_7d": int(cf.get("requests_7d") or 0),
            "errors_7d": int(cf.get("errors_7d") or 0),
            "d1_lag_hours": round(float(cf.get("d1_lag_hours") or 0.0), 1),
        },
        "render": {
            "ram_mb": round(float(ren.get("ram_mb") or 0.0), 1),
            "clicks_7d": int(ren.get("clicks_7d") or 0),
            "top_series_7d": top_series,
        },
        "instabox": {
            "enriched_7d": int(ib.get("enriched_7d") or 0),
            "archived_7d": int(ib.get("archived_7d") or 0),
            "r2_synced": int(ib.get("r2_synced") or 0),
        },
        "backlinks": {
            "healthy": int(blk.get("healthy") or 0),
            "total": int(blk.get("total") or 0),
            "broken": int(blk.get("broken") or 0),
        },
        "media_health": {
            "ok": int(media_raw.get("ok") or 0),
            "clear_and_heal": int(media_raw.get("clear_and_heal") or 0),
            "mirror_r2": int(media_raw.get("mirror_r2") or 0),
            "warn_only": int(media_raw.get("warn_only") or 0),
            "updated_at": str(media_raw.get("updated_at") or "")[:32],
        },
        "store_winners": store_winners,
        "geo_shares_30d": {
            "IN": int(geo.get("IN") or 0),
            "US": int(geo.get("US") or 0),
            "OTHER": int(geo.get("OTHER") or 0),
            "top_countries": list((geo.get("top_countries") or [])[:5]),
        },
        "bundle_drops": bundle_drops[:5],
        "auto_freeze": bool(d.get("auto_freeze")),
        "auto_freeze_reason": str(d.get("auto_freeze_reason") or "")[:120],
        "sleeping_pins_count": int(d.get("sleeping_pins_count") or 0),
        "price_gaps_count": int(d.get("price_gaps_count") or 0),
        "ab_status": str(d.get("ab_status") or "advisory")[:32],
        "last_recon_month": str(d.get("last_recon_month") or "")[:16],
    }


def render_monday_ops_card(ops: dict[str, Any] | None) -> tuple[str, list[list[dict[str, str]]]]:
    """
    Render Monday 09:00 IST Ops Card text + Telegram inline keyboard rows.
    Strictly enforces:
      - len(text) <= 3500
      - every callback_data ASCII <= 40 UTF-8 bytes
      - total buttons <= 12
    """
    snap = collect_weekly_ops(ops)
    cf = snap["cf_edge"]
    ren = snap["render"]
    ib = snap["instabox"]
    blk = snap["backlinks"]
    geo = snap["geo_shares_30d"]
    sw = snap["store_winners"]
    drops = snap["bundle_drops"]

    lines: list[str] = ["📋 Weekly 4-Platform Ops Card (Mon 09:00 IST)"]
    if snap["auto_freeze"]:
        reason_sfx = f" ({snap['auto_freeze_reason']})" if snap["auto_freeze_reason"] else ""
        lines.append(f"🛑 AUTO-FREEZE ACTIVE{reason_sfx}")

    lines.append(
        f"• CF Edge: {cf['requests_7d']} req | {cf['errors_7d']} err | D1 lag {cf['d1_lag_hours']:.1f}h"
    )
    lines.append(
        f"• Render: {ren['ram_mb']:.1f} MB RAM | {ren['clicks_7d']} clicks (7d)"
    )
    if ren["top_series_7d"]:
        top_txt = ", ".join(
            f"{item.get('name', item) if isinstance(item, dict) else item}"
            for item in ren["top_series_7d"][:3]
        )
        lines.append(f"  Top 7d: {top_txt[:120]}")
    lines.append(
        f"• InstaBox: {ib['enriched_7d']} enriched | {ib['archived_7d']} archived | {ib['r2_synced']} R2"
    )
    lines.append(
        f"• Backlinks: {blk['healthy']}/{blk['total']} ok"
        + (f" ({blk['broken']} broken)" if blk["broken"] else "")
    )
    mh = snap["media_health"]
    if any(mh[k] for k in ("ok", "clear_and_heal", "mirror_r2", "warn_only")):
        lines.append(
            f"• Media: {mh['ok']} ok | {mh['clear_and_heal']} heal | "
            f"{mh['mirror_r2']} r2 | {mh['warn_only']} warn"
        )
    lines.append(
        f"• Geo 30d: IN {geo['IN']} | US {geo['US']} | Other {geo['OTHER']}"
    )
    lines.append(f"• Sleeping dp_* pins: {snap['sleeping_pins_count']}")
    recon_lbl = snap["last_recon_month"] or "pending"
    lines.append(
        f"• P29: {snap['price_gaps_count']} gap(s) | A/B {snap['ab_status']} | Recon {recon_lbl}"
    )

    if drops:
        drop_names = ", ".join(
            str(b.get("title") or b.get("id") or b)[:32] if isinstance(b, dict) else str(b)[:32]
            for b in drops[:3]
        )
        lines.append(f"• Bundle Drops: {drop_names}")

    # Store-winner advisory lines & up to 4 promote buttons
    promote_buttons: list[dict[str, str]] = []
    if sw:
        lines.append("• Store Winners (14d):")
        for cat, info in list(sw.items())[:4]:
            if not isinstance(info, dict):
                continue
            winner = str(info.get("winner") or "").strip().lower()
            lc = int(info.get("leader_clicks") or 0)
            rc = int(info.get("runner_up_clicks") or 0)
            ratio = float(info.get("ratio") or 0.0)
            if not winner:
                continue
            elig = "auto-ok" if info.get("auto_eligible") else "advisory"
            lines.append(f"  - {cat}: {winner} ({lc} vs {rc}, {ratio:.1f}x, {elig})")
            if len(promote_buttons) < 4:
                cat_slug = str(cat).strip().lower()
                st_slug = winner.strip().lower()
                full_cb = f"p28:sw:{cat_slug}:{st_slug}"
                if len(full_cb.encode("utf-8")) <= MAX_CALLBACK_BYTES:
                    cb = full_cb
                    cat_lbl = cat_slug
                    st_lbl = st_slug
                else:
                    prefix = "p28:sw:"
                    avail = MAX_CALLBACK_BYTES - len(prefix.encode("utf-8")) - 1
                    half = avail // 2
                    st_lbl = st_slug[: min(len(st_slug), max(6, half))]
                    cat_lbl = cat_slug[: max(1, avail - len(st_lbl))]
                    cb = _safe_cb(f"{prefix}{cat_lbl}:{st_lbl}")
                promote_buttons.append({
                    "text": f"★ {cat_lbl[:13]}→{st_lbl[:8]}",
                    "callback_data": cb,
                })

    text = "\n".join(lines)
    if len(text) > MAX_CARD_CHARS:
        text = text[: MAX_CARD_CHARS - 3].rstrip() + "..."

    # Build compact inline keyboard (strictly <= 12 buttons total)
    rows: list[list[dict[str, str]]] = []
    if promote_buttons:
        for i in range(0, len(promote_buttons), 2):
            rows.append(promote_buttons[i : i + 2])

    rows.append([
        {"text": "⚡ Enrich", "callback_data": _safe_cb("p28:enr")},
        {"text": "🗄 Archive 3-Strike", "callback_data": _safe_cb("p28:arc")},
    ])
    rows.append([
        {"text": "🔗 Tag Audit", "callback_data": _safe_cb("p28:tag")},
        {"text": "🌐 Backlinks", "callback_data": _safe_cb("p28:blk")},
    ])
    rows.append([
        {"text": "📊 A/B Adv", "callback_data": _safe_cb("p29:ab")},
        {"text": "🧾 Recon CSV", "callback_data": _safe_cb("p29:recon")},
    ])
    resume_label = "▶️ Resume Auto" if snap["auto_freeze"] else "▶️ Resume"
    action_row = [
        {"text": resume_label, "callback_data": _safe_cb("p28:res")},
        {"text": "💓 Pulse", "callback_data": _safe_cb("hub:pulse")},
    ]
    rows.append(action_row)

    # Hard cap total inline buttons at MAX_INLINE_BUTTONS (12)
    trimmed_rows: list[list[dict[str, str]]] = []
    total = 0
    for row in rows:
        keep: list[dict[str, str]] = []
        for btn in row:
            if total >= MAX_INLINE_BUTTONS:
                break
            cb = _safe_cb(btn["callback_data"])
            keep.append({"text": str(btn["text"])[:40], "callback_data": cb})
            total += 1
        if keep:
            trimmed_rows.append(keep)

    return text, trimmed_rows
