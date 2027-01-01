"""
ab_tester.py — Unified A/B Title & Hook Experiment Engine
=========================================================
Pure-stdlib statistical significance engine (zero scipy/numpy dependencies):
  - Two-sided Fisher's Exact Test via math.lgamma log-hypergeometric probabilities
  - Two-proportion pooled z-test via math.erfc
  - Sample-size gating via AB_MIN_IMPRESSIONS_PER_ARM (default 2319 for 1%->2% CTR @ 80% power)
  - Absorbs IFTTT hook stats ledger (single source of truth; ifttt_hooks.py is a thin wrapper)
  - Fixed 14–28 day observation window guard for Outbound Click Rate hook tests
  - Advisory-only check unless AUTO_AB_SWITCH=true

Usage:
  From main.py: call ab_tester.maybe_enqueue_ab_test(...)
  From scheduler: call ab_tester.check_and_decide_ab_tests()
  From ifttt_hooks.py: call record_hook_event / get_hook_leaderboard / evaluate_hook_winner
"""

from __future__ import annotations

import datetime
import html as _html
import json
import math
import os
import re
import threading
import uuid

import config
from logger import get_logger

logger = get_logger(__name__)

# Minimum hours before comparing A vs B title pins
AB_DECISION_HOURS = int(getattr(config, "AB_DECISION_HOURS", 48))
AB_MIN_VISITS = int(getattr(config, "AB_MIN_VISITS", 3))  # legacy guard kept for reference

# Sample-size floor: 1.0% -> 2.0% CTR at alpha=0.05 (two-sided), 80% power
DEFAULT_AB_MIN_IMPRESSIONS_PER_ARM = 2319

# Fixed observation window bounds (days) for Pinterest hook experiments
AB_WINDOW_MIN_DAYS = 14
AB_WINDOW_MAX_DAYS = 28

# Single persisted ledger key (replaces duplicate storage inside ifttt_hooks.py)
KEY_HOOK_STATS = "runtime_ifttt_hook_stats"
DEFAULT_HOOK_KEYS = ("wallpaper_merch", "character_highlight")

_hook_lock = threading.Lock()
_memory_hook_store: dict[str, dict] = {}


def _utc_now() -> datetime.datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.datetime.now(datetime.timezone.utc)


def _ist_today(now_utc: datetime.datetime | None = None) -> str:
    """Return today's YYYY-MM-DD in IST (UTC+5:30)."""
    dt = now_utc or _utc_now()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    ist = dt + datetime.timedelta(hours=5, minutes=30)
    return ist.strftime("%Y-%m-%d")


def _parse_iso_utc(value: str | None) -> datetime.datetime | None:
    if not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def _get_min_imps_per_arm(override: int | None = None) -> int:
    if override is not None:
        return max(1, int(override))
    env_val = os.environ.get("AB_MIN_IMPRESSIONS_PER_ARM", "").strip()
    if env_val:
        try:
            return max(1, int(env_val))
        except ValueError:
            pass
    cfg_val = getattr(config, "AB_MIN_IMPRESSIONS_PER_ARM", DEFAULT_AB_MIN_IMPRESSIONS_PER_ARM)
    try:
        return max(1, int(cfg_val))
    except (TypeError, ValueError):
        return DEFAULT_AB_MIN_IMPRESSIONS_PER_ARM


def _get_auto_ab_switch(override: bool | None = None) -> bool:
    if override is not None:
        return bool(override)
    raw = os.environ.get("AUTO_AB_SWITCH", "false").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _log_comb(n: int, k: int) -> float:
    if k < 0 or k > n:
        return float("-inf")
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_exact_two_sided(a: int, b: int, c: int, d: int) -> float:
    """
    Pure-stdlib two-sided Fisher's Exact Test for a 2x2 contingency table:
        [[a, b],
         [c, d]]
    Uses log-hypergeometric probabilities via math.lgamma (no scipy/numpy).
    Matches scipy.stats.fisher_exact([[a, b], [c, d]], alternative='two-sided').
    """
    a, b, c, d = int(a), int(b), int(c), int(d)
    if a < 0 or b < 0 or c < 0 or d < 0:
        raise ValueError("Contingency table entries must be non-negative integers")

    r1 = a + b
    r2 = c + d
    c1 = a + c
    n = r1 + r2
    if n == 0 or r1 == 0 or r2 == 0 or c1 == 0 or c1 == n:
        return 1.0

    log_denom = _log_comb(n, c1)
    log_p_obs = _log_comb(r1, a) + _log_comb(r2, c1 - a) - log_denom
    # Tiny relative tolerance prevents missing symmetric equal-probability tails
    cutoff = log_p_obs + 1e-12

    lo = max(0, c1 - r2)
    hi = min(r1, c1)
    p_sum = 0.0
    for x in range(lo, hi + 1):
        log_px = _log_comb(r1, x) + _log_comb(r2, c1 - x) - log_denom
        if log_px <= cutoff:
            p_sum += math.exp(log_px)

    return min(1.0, max(0.0, p_sum))


def evaluate_ab_significance(
    clicks_a: int,
    imps_a: int,
    clicks_b: int,
    imps_b: int,
    min_imps_per_arm: int | None = None,
    alpha: float = 0.05,
) -> dict:
    """
    Evaluate statistical significance between arm A and arm B conversion rates.
    - Enforces min_imps_per_arm (defaults to AB_MIN_IMPRESSIONS_PER_ARM env var, 2319).
    - Uses Fisher's Exact Test when any 2x2 cell < 5, else two-proportion pooled z-test (erfc).
    """
    min_required = _get_min_imps_per_arm(min_imps_per_arm)
    ca = max(0, int(clicks_a))
    na = max(0, int(imps_a))
    cb = max(0, int(clicks_b))
    nb = max(0, int(imps_b))

    if ca > na or cb > nb:
        return {
            "test": "invalid",
            "p_value": 1.0,
            "significant": False,
            "underpowered": True,
            "invalid_data": True,
            "min_imps_required": min_required,
            "ctr_a": None,
            "ctr_b": None,
            "winner": None,
            "reason": "invalid_clicks_gt_imps",
        }

    ctr_a = (ca / na) if na > 0 else 0.0
    ctr_b = (cb / nb) if nb > 0 else 0.0

    # 2x2 cells: [[clicks_a, non_clicks_a], [clicks_b, non_clicks_b]]
    a, b = ca, na - ca
    c, d = cb, nb - cb

    if na == 0 or nb == 0:
        return {
            "test": "fisher",
            "p_value": 1.0,
            "significant": False,
            "underpowered": True,
            "min_imps_required": min_required,
            "ctr_a": ctr_a,
            "ctr_b": ctr_b,
            "winner": None,
            "reason": f"Missing impressions (A={na}, B={nb}; need >= {min_required}/arm).",
        }

    if min(a, b, c, d) < 5:
        test_name = "fisher"
        p_value = fisher_exact_two_sided(a, b, c, d)
    else:
        test_name = "z_test"
        total = na + nb
        p_pool = (ca + cb) / total
        se = math.sqrt(p_pool * (1.0 - p_pool) * (1.0 / na + 1.0 / nb))
        if se == 0.0:
            p_value = 1.0
        else:
            z = abs(ctr_a - ctr_b) / se
            p_value = math.erfc(z / math.sqrt(2.0))

    p_value = min(1.0, max(0.0, float(p_value)))
    underpowered = (na < min_required) or (nb < min_required)

    if underpowered:
        return {
            "test": test_name,
            "p_value": p_value,
            "significant": False,
            "underpowered": True,
            "min_imps_required": min_required,
            "ctr_a": ctr_a,
            "ctr_b": ctr_b,
            "winner": None,
            "reason": (
                f"Underpowered sample (A={na}, B={nb}; need >= {min_required}/arm). "
                f"Preliminary {test_name} p={p_value:.4f} — do not peek/switch."
            ),
        }

    if p_value < alpha and ctr_a != ctr_b:
        winner = "A" if ctr_a > ctr_b else "B"
        return {
            "test": test_name,
            "p_value": p_value,
            "significant": True,
            "underpowered": False,
            "min_imps_required": min_required,
            "ctr_a": ctr_a,
            "ctr_b": ctr_b,
            "winner": winner,
            "reason": (
                f"Variant {winner} wins ({test_name} p={p_value:.4f} < alpha={alpha:.2f}; "
                f"A={ctr_a * 100:.2f}%, B={ctr_b * 100:.2f}%)."
            ),
        }

    return {
        "test": test_name,
        "p_value": p_value,
        "significant": False,
        "underpowered": False,
        "min_imps_required": min_required,
        "ctr_a": ctr_a,
        "ctr_b": ctr_b,
        "winner": None,
        "reason": (
            f"No significant difference ({test_name} p={p_value:.4f} >= alpha={alpha:.2f}; "
            f"A={ctr_a * 100:.2f}%, B={ctr_b * 100:.2f}%)."
        ),
    }


# ---------------------------------------------------------------------------
# Unified Hook Experiment Ledger (absorbed from ifttt_hooks.py)
# ---------------------------------------------------------------------------

def _empty_hook_entry() -> dict:
    return {
        "impressions": 0,
        "outbound_clicks": 0,
        "clicks": 0,
        "saves": 0,
        "first_ts": None,
        "last_ts": None,
    }


def _normalize_hook_store(data: object) -> dict[str, dict]:
    out = {k: _empty_hook_entry() for k in DEFAULT_HOOK_KEYS}
    if not isinstance(data, dict):
        return out
    for key, raw in data.items():
        if not isinstance(raw, dict):
            continue
        k = str(key).strip()
        if not k:
            continue
        clicks = int(raw.get("clicks", 0) or 0)
        outbound = int(raw.get("outbound_clicks", clicks) or 0)
        out[k] = {
            "impressions": max(0, int(raw.get("impressions", 0) or 0)),
            "outbound_clicks": max(0, outbound),
            "clicks": max(0, max(clicks, outbound)),
            "saves": max(0, int(raw.get("saves", 0) or 0)),
            "first_ts": raw.get("first_ts"),
            "last_ts": raw.get("last_ts"),
        }
    return out


def _load_hook_store() -> dict[str, dict]:
    try:
        import runtime_config
        raw = runtime_config.get_setting(KEY_HOOK_STATS, "")
        if raw:
            parsed = json.loads(raw)
            norm = _normalize_hook_store(parsed)
            return norm
    except Exception:
        pass
    return _normalize_hook_store(_memory_hook_store)


def _save_hook_store(store: dict[str, dict]) -> None:
    global _memory_hook_store
    _memory_hook_store = {k: dict(v) for k, v in store.items()}
    try:
        import runtime_config
        runtime_config.set_setting(KEY_HOOK_STATS, json.dumps(store), sync=False)
    except Exception as e:
        logger.debug(f"[A/B] Hook ledger runtime_config persist skipped: {e}")


def reset_hook_store() -> None:
    """Clear in-memory/persisted hook ledger (mainly for deterministic tests)."""
    with _hook_lock:
        _save_hook_store({k: _empty_hook_entry() for k in DEFAULT_HOOK_KEYS})


def record_hook_event(
    hook_key: str,
    event_type: str,
    value: int = 1,
    ts: str | datetime.datetime | None = None,
) -> dict:
    """
    Record an experiment event for a hook template in the single ab_tester ledger.
    event_type: 'impression' | 'outbound_click' | 'click' | 'save' (plural also accepted).
    """
    key = str(hook_key or "").strip()
    if not key:
        raise ValueError("hook_key must be non-empty")

    evt = str(event_type or "").strip().lower()
    delta = int(value)
    if delta < 0:
        raise ValueError("value must be non-negative")

    if isinstance(ts, datetime.datetime):
        dt = ts if ts.tzinfo is not None else ts.replace(tzinfo=datetime.timezone.utc)
        ts_iso = dt.astimezone(datetime.timezone.utc).isoformat()
    elif isinstance(ts, str) and ts.strip():
        parsed = _parse_iso_utc(ts)
        ts_iso = parsed.isoformat() if parsed else _utc_now().isoformat()
    else:
        ts_iso = _utc_now().isoformat()

    with _hook_lock:
        store = _load_hook_store()
        entry = store.setdefault(key, _empty_hook_entry())

        if evt in ("impression", "impressions", "exposure", "exposures"):
            entry["impressions"] += delta
        elif evt in ("outbound_click", "outbound_clicks", "click", "clicks"):
            entry["outbound_clicks"] += delta
            entry["clicks"] += delta
        elif evt in ("save", "saves"):
            entry["saves"] += delta
        else:
            raise ValueError(f"Unsupported hook event_type: {event_type!r}")

        cur_first = _parse_iso_utc(entry.get("first_ts"))
        cur_last = _parse_iso_utc(entry.get("last_ts"))
        new_dt = _parse_iso_utc(ts_iso)
        if new_dt is not None:
            if cur_first is None or new_dt < cur_first:
                entry["first_ts"] = new_dt.isoformat()
            if cur_last is None or new_dt > cur_last:
                entry["last_ts"] = new_dt.isoformat()

        _save_hook_store(store)
        return dict(entry)


def _compute_window_days(
    first_ts: str | None,
    last_ts: str | None,
    now: datetime.datetime | None = None,
) -> float:
    start = _parse_iso_utc(first_ts)
    if start is None:
        return 0.0
    end_candidates = []
    parsed_last = _parse_iso_utc(last_ts)
    if parsed_last is not None:
        end_candidates.append(parsed_last)
    ref_now = now or _utc_now()
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=datetime.timezone.utc)
    end_candidates.append(ref_now.astimezone(datetime.timezone.utc))
    end = max(end_candidates)
    return max(0.0, (end - start).total_seconds() / 86400.0)


def get_hook_leaderboard(now: datetime.datetime | None = None) -> list[dict]:
    """Return hook variants sorted by Outbound Click Rate descending."""
    with _hook_lock:
        store = _load_hook_store()

    rows: list[dict] = []
    for key, entry in store.items():
        imps = int(entry.get("impressions", 0))
        outbound = int(entry.get("outbound_clicks", entry.get("clicks", 0)))
        saves = int(entry.get("saves", 0))
        rows.append(
            {
                "hook_key": key,
                "impressions": imps,
                "outbound_clicks": outbound,
                "clicks": int(entry.get("clicks", outbound)),
                "saves": saves,
                "outbound_click_rate": (outbound / imps) if imps > 0 else 0.0,
                "save_rate": (saves / imps) if imps > 0 else 0.0,
                "first_ts": entry.get("first_ts"),
                "last_ts": entry.get("last_ts"),
                "window_days": round(_compute_window_days(entry.get("first_ts"), entry.get("last_ts"), now=now), 2),
            }
        )

    rows.sort(key=lambda r: (r["outbound_click_rate"], r["impressions"], r["outbound_clicks"]), reverse=True)
    return rows


def evaluate_hook_winner(
    hook_a: str,
    hook_b: str,
    min_imps_per_arm: int | None = None,
    alpha: float = 0.05,
    now: datetime.datetime | None = None,
) -> dict:
    """
    Compare two hooks using Outbound Click Rate with fixed 14–28d observation window guard.
    """
    with _hook_lock:
        store = _load_hook_store()

    ea = store.get(hook_a, _empty_hook_entry())
    eb = store.get(hook_b, _empty_hook_entry())

    imps_a = int(ea.get("impressions", 0))
    imps_b = int(eb.get("impressions", 0))
    out_a = int(ea.get("outbound_clicks", ea.get("clicks", 0)))
    out_b = int(eb.get("outbound_clicks", eb.get("clicks", 0)))

    sig = evaluate_ab_significance(
        clicks_a=out_a,
        imps_a=imps_a,
        clicks_b=out_b,
        imps_b=imps_b,
        min_imps_per_arm=min_imps_per_arm,
        alpha=alpha,
    )

    starts = [d for d in (_parse_iso_utc(ea.get("first_ts")), _parse_iso_utc(eb.get("first_ts"))) if d is not None]
    ends = [d for d in (_parse_iso_utc(ea.get("last_ts")), _parse_iso_utc(eb.get("last_ts"))) if d is not None]
    earliest = min(starts).isoformat() if starts else None
    latest = max(ends).isoformat() if ends else None
    window_days = round(_compute_window_days(earliest, latest, now=now), 2) if earliest else 0.0
    window_ok = window_days >= AB_WINDOW_MIN_DAYS
    window_capped = window_days > AB_WINDOW_MAX_DAYS

    winner_hook = None
    if sig["significant"] and not sig["underpowered"] and window_ok:
        winner_hook = hook_a if sig["winner"] == "A" else (hook_b if sig["winner"] == "B" else None)

    reason = sig["reason"]
    significant = sig["significant"]
    winner = sig["winner"]
    if not window_ok:
        significant = False
        winner = None
        reason = (
            f"Observation window too short ({window_days:.1f}d < {AB_WINDOW_MIN_DAYS}d fixed minimum; "
            f"window {AB_WINDOW_MIN_DAYS}–{AB_WINDOW_MAX_DAYS}d). {sig['reason']}"
        )
    elif window_capped:
        reason = f"Observation window exceeded {AB_WINDOW_MAX_DAYS}d ({window_days:.1f}d); evaluate fixed window. {sig['reason']}"

    return {
        **sig,
        "significant": significant,
        "winner": winner,
        "reason": reason,
        "hook_a": hook_a,
        "hook_b": hook_b,
        "metric": "outbound_click_rate",
        "imps_a": imps_a,
        "imps_b": imps_b,
        "outbound_clicks_a": out_a,
        "outbound_clicks_b": out_b,
        "window_days": window_days,
        "window_min_days": AB_WINDOW_MIN_DAYS,
        "window_max_days": AB_WINDOW_MAX_DAYS,
        "window_ok": window_ok,
        "window_capped": window_capped,
        "winner_hook": winner_hook,
    }


def run_ab_advisory_check(
    auto_switch: bool | None = None,
    min_imps_per_arm: int | None = None,
    now: datetime.datetime | None = None,
) -> dict:
    """
    Evaluate hook experiments and return an advisory report.
    Reads AUTO_AB_SWITCH env var (default false — advisory only unless explicitly true).
    """
    should_auto = _get_auto_ab_switch(auto_switch)
    checked_at = (now or _utc_now()).astimezone(datetime.timezone.utc).isoformat()
    board = get_hook_leaderboard(now=now)
    evaluations: list[dict] = []
    applied_switches: list[dict] = []

    if len(board) >= 2:
        # Pairwise champion-vs-challenger comparisons to limit family-wise error
        champion = board[0]["hook_key"]
        for challenger_row in board[1:]:
            challenger = challenger_row["hook_key"]
            ev = evaluate_hook_winner(
                champion,
                challenger,
                min_imps_per_arm=min_imps_per_arm,
                now=now,
            )
            evaluations.append(ev)
            if ev["winner_hook"] and should_auto:
                applied_switches.append(
                    {
                        "pair": [champion, challenger],
                        "winner_hook": ev["winner_hook"],
                        "p_value": ev["p_value"],
                        "test": ev["test"],
                    }
                )

    actionable = [e for e in evaluations if e.get("winner_hook")]
    if not evaluations:
        recommendation = "Need at least 2 hook variants to compare."
    elif not actionable:
        recommendation = "Hold current split — no variant cleared sample size, 14–28d window, and p<0.05."
    elif should_auto:
        recommendation = f"AUTO_AB_SWITCH enabled: {len(applied_switches)} winner(s) eligible for promotion."
    else:
        recommendation = (
            f"Advisory only (AUTO_AB_SWITCH=false): {actionable[0]['winner_hook']} cleared gate — "
            "review before promoting manually."
        )

    summary_lines = [
        f"A/B Advisory ({'auto_switch' if should_auto else 'advisory_only'}): {recommendation}"
    ]
    for ev in evaluations[:3]:
        w_days = ev.get("window_days", 0.0)
        p_val = ev.get("p_value", 1.0)
        summary_lines.append(
            f"- {ev.get('hook_a')} vs {ev.get('hook_b')}: "
            f"p={float(p_val):.4f}, window={float(w_days):.1f}d — {ev.get('reason', '')}"
        )
    summary_text = "\n".join(summary_lines)

    return {
        "auto_switch": should_auto,
        "mode": "auto_switch" if should_auto else "advisory_only",
        "checked_at": checked_at,
        "evaluations": evaluations,
        "applied_switches": applied_switches,
        "recommendation": recommendation,
        "summary_text": summary_text,
    }


# ---------------------------------------------------------------------------
# Title Split Testing (Pinterest Pins)
# ---------------------------------------------------------------------------

def _extract_title_modifier(title: str, anime_name: str = "") -> str:
    """Extracts the intent/modifier segment from a pin title for keyword evolution."""
    if not title:
        return ""
    try:
        from seo_matrix import BASE_SEARCH_MODIFIERS
        for mod in BASE_SEARCH_MODIFIERS:
            if mod.lower() in title.lower():
                return mod
    except Exception:
        pass
    segments = [s.strip() for s in re.split(r"[|\-—🔥]", title) if s.strip()]
    for seg in segments:
        if anime_name and anime_name.lower() in seg.lower() and len(seg) < len(anime_name) + 6:
            continue
        if 5 <= len(seg) <= 40:
            return seg
    return ""


def _generate_b_title(original_title: str, anime_name: str, genre: str = "") -> str:
    """Generate an alternative title variant (B) from the original (A)."""
    try:
        from seo_matrix import build_multi_intent_title
        alt_base = f"{anime_name} Aesthetic 4K Wallpaper Art"
        return build_multi_intent_title(
            alt_base,
            anime_name=anime_name,
            character_name="",
            genre=genre or "wallpaper",
        )
    except Exception:
        parts = original_title.split(" - ")
        if len(parts) >= 2:
            return f"{parts[-1].strip()} | {parts[0].strip()} — {anime_name}"
        return f"{anime_name} Art 4K | {original_title[:40]}"


def maybe_enqueue_ab_test(
    image_path: str,
    image_url: str,
    anime_name: str,
    title_a: str,
    description: str,
    link: str,
    board_id: str = "",
    sha256: str = "",
    phash: str = "",
    is_organic: int = 0,
    genre: str = "",
) -> bool:
    """
    Enqueues 2 pin variants (A and B) for A/B testing if AB_TESTING_ENABLED=true.
    Returns True if an A/B test was created, False if skipped.
    """
    try:
        if not getattr(config, "AB_TESTING_ENABLED", False):
            return False

        from database import enqueue_pin, record_ab_test, record_tracked_link, get_tracked_target_url

        test_id = f"ab_{uuid.uuid4().hex[:8]}"
        title_b = _generate_b_title(title_a, anime_name, genre)

        base_url = (getattr(config, "APP_BASE_URL", "") or "").rstrip("/")

        # Unwrap self-referential bridge/tracker URLs so A/B links don't double-redirect
        real_target = link
        if link and ("/r/" in link or "/p/" in link or "onrender.com" in link):
            m = re.search(r"/(?:r|p)/([A-Za-z0-9_-]+)", link)
            if m:
                unwrapped = get_tracked_target_url(m.group(1))
                if unwrapped and "/r/" not in unwrapped and "/p/" not in unwrapped:
                    real_target = unwrapped

        for variant, title in [("A", title_a), ("B", title_b)]:
            code = f"{test_id}_{variant.lower()}"
            bridge_url = f"{base_url}/p/{code}" if base_url else real_target
            post_id = f"ab_{code}_{uuid.uuid4().hex[:4]}"

            record_tracked_link(
                code=code,
                target_url=real_target,
                anime_name=anime_name,
                title=title,
                image_url=image_url,
            )

            # Equal priority so Variant A and Variant B are queued without launch-order bias.
            priority = 1
            today_str = _ist_today()

            success = enqueue_pin(
                post_id=post_id,
                image_path=image_path,
                title=title,
                description=description,
                link=bridge_url,
                anime_name=anime_name,
                image_url=image_url,
                board_id=board_id,
                priority=priority,
                scheduled_date=today_str,
                sha256=sha256,
                phash=phash,
                is_organic=is_organic,
                allow_duplicate=(variant == "B"),
            )
            if success:
                record_ab_test(
                    test_id=test_id,
                    variant=variant,
                    post_id=post_id,
                    anime_name=anime_name,
                    title=title,
                    image_url=image_url,
                    bridge_code=code,
                )
                logger.info(f"[A/B] Enqueued variant {variant} for '{anime_name}': {title[:60]}")

        return True

    except Exception as e:
        logger.error(f"[A/B] maybe_enqueue_ab_test failed: {e}", exc_info=True)
        return False


def refresh_ab_stats() -> None:
    """Pull latest bridge visit and click counts from DB and update ab_tests table."""
    try:
        from database import get_running_ab_tests, update_ab_test_stats, _get_conn

        tests = get_running_ab_tests()
        if not tests:
            return

        with _get_conn() as conn:
            for t in tests:
                code = t["code"]
                visits = conn.execute(
                    "SELECT COUNT(*) FROM bridge_visits WHERE code = ?", (code,)
                ).fetchone()[0] or 0
                clicks = conn.execute(
                    "SELECT COUNT(*) FROM link_clicks WHERE code = ?", (code,)
                ).fetchone()[0] or 0
                update_ab_test_stats(code, visits, clicks)
    except Exception as e:
        logger.error(f"[A/B] refresh_ab_stats failed: {e}")


def check_and_decide_ab_tests() -> int:
    """
    Evaluates all running A/B tests older than AB_DECISION_HOURS.
    Declares winner only when statistically significant via evaluate_ab_significance
    (and only auto-declares when AUTO_AB_SWITCH=true; otherwise logs advisory).
    Returns count of tests decided.
    """
    try:
        from database import declare_ab_winner, _get_conn

        refresh_ab_stats()
        cutoff_dt = _utc_now() - datetime.timedelta(hours=AB_DECISION_HOURS)
        auto_switch = _get_auto_ab_switch()

        with _get_conn() as conn:
            mature_tests = conn.execute("""
                SELECT DISTINCT test_id FROM ab_tests
                WHERE status = 'running'
                  AND datetime(COALESCE(posted_at, created_at)) <= ?
            """, (cutoff_dt.strftime("%Y-%m-%d %H:%M:%S"),)).fetchall()

        decided = 0
        for (test_id,) in mature_tests:
            try:
                with _get_conn() as conn:
                    variants = conn.execute("""
                        SELECT variant, title, visits, clicks, anime_name, posted_at FROM ab_tests
                        WHERE test_id = ? ORDER BY variant
                    """, (test_id,)).fetchall()

                if len(variants) < 2:
                    continue
                if any(r[5] is None for r in variants):
                    logger.debug(f"[A/B] Test {test_id} used legacy created_at fallback (posted_at NULL).")

                results = {
                    r[0]: {"title": r[1], "visits": r[2], "clicks": r[3], "anime": r[4]}
                    for r in variants
                }
                a, b = results.get("A", {}), results.get("B", {})
                if not a or not b:
                    continue

                sig = evaluate_ab_significance(
                    clicks_a=a.get("clicks", 0),
                    imps_a=a.get("visits", 0),
                    clicks_b=b.get("clicks", 0),
                    imps_b=b.get("visits", 0),
                )
                if not sig["significant"] or not sig["winner"]:
                    logger.debug(f"[A/B] Test {test_id} inconclusive: {sig['reason']}")
                    continue

                if not auto_switch:
                    logger.info(f"[A/B] Advisory only for {test_id}: {sig['reason']}")
                    continue

                winner = sig["winner"]
                loser = "B" if winner == "A" else "A"
                declare_ab_winner(test_id, winner)
                decided += 1

                w_data, l_data = results[winner], results[loser]
                try:
                    from database import record_keyword_evolution
                    w_mod = _extract_title_modifier(w_data["title"], w_data.get("anime", ""))
                    l_mod = _extract_title_modifier(l_data["title"], l_data.get("anime", ""))
                    if w_mod:
                        record_keyword_evolution(w_mod, won=True, clicks=w_data["clicks"], visits=w_data["visits"])
                    if l_mod and l_mod.lower() != (w_mod or "").lower():
                        record_keyword_evolution(l_mod, won=False, clicks=l_data["clicks"], visits=l_data["visits"])
                except Exception as _evo_err:
                    logger.warning(f"[A/B] Keyword evolution extraction error: {_evo_err}")

                w_ctr = round((w_data["clicks"] / max(1, w_data["visits"])) * 100, 1)
                l_ctr = round((l_data["clicks"] / max(1, l_data["visits"])) * 100, 1)

                msg = (
                    f"🔬 <b>A/B Test Result</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🏆 <b>Winner: Variant {winner}</b> ({_html.escape(sig['test'])}, p={sig['p_value']:.4f})\n"
                    f"  Title: <i>{_html.escape(w_data['title'][:70])}</i>\n"
                    f"  Visits: <b>{w_data['visits']}</b> | Clicks: <b>{w_data['clicks']}</b> ({w_ctr}% CTR)\n\n"
                    f"❌ <b>Loser: Variant {loser}</b>\n"
                    f"  Title: <i>{_html.escape(l_data['title'][:70])}</i>\n"
                    f"  Visits: <b>{l_data['visits']}</b> | Clicks: <b>{l_data['clicks']}</b> ({l_ctr}% CTR)\n\n"
                    f"✅ Winner pattern recorded in Evolver!"
                )
                try:
                    from telegram_bot import notify_admin
                    notify_admin(msg, parse_mode="HTML")
                except Exception:
                    pass

                logger.info(f"[A/B] Test {test_id} decided: Variant {winner} won ({sig['reason']}).")
            except Exception as e:
                logger.error(f"[A/B] Decision error for {test_id}: {e}")

        return decided
    except Exception as e:
        logger.error(f"[A/B] check_and_decide_ab_tests failed: {e}")
        return 0


def _escape_md(text: object) -> str:
    """Escape legacy Telegram Markdown special characters."""
    s = str(text or "")
    for ch in ("\\", "_", "*", "`", "[", "]"):
        s = s.replace(ch, f"\\{ch}")
    return s


def format_ab_leaderboard(html: bool = True) -> str:
    """
    Returns a summary of recent A/B title tests (and hook advisory) for /ab.
    Defaults to HTML (safe against unescaped underscores/asterisks); pass html=False
    for legacy Markdown with escaping.
    """
    try:
        from database import _get_conn
        refresh_ab_stats()

        with _get_conn() as conn:
            rows = conn.execute("""
                SELECT test_id, variant, anime_name, title, visits, clicks, status, created_at
                FROM ab_tests ORDER BY created_at DESC LIMIT 20
            """).fetchall()

        if not rows:
            if html:
                return (
                    "🔬 <b>A/B Test Results</b>\n"
                    "No tests run yet. Set <code>AB_TESTING_ENABLED=true</code> in <code>.env</code> to start split testing titles."
                )
            return (
                "🔬 *A/B Test Results*\n"
                "No tests run yet. Set `AB_TESTING_ENABLED=true` in `.env` to start split testing titles."
            )

        if html:
            lines = ["🔬 <b>A/B Title Test Leaderboard</b>", "━━━━━━━━━━━━━━━━━━━━━━━━━━"]
        else:
            lines = ["🔬 *A/B Title Test Leaderboard*", "━━━━━━━━━━━━━━━━━━━━━━━━━━"]

        seen: dict[str, list[str]] = {}
        for r in rows:
            test_id, variant, _anime, title, visits, clicks, status, _created = r
            seen.setdefault(test_id, [])
            icon = "🏆" if status == "winner" else ("❌" if status == "loser" else "⏳")
            ctr = round(clicks / max(1, visits) * 100, 1)
            short_title = title[:50]
            if html:
                seen[test_id].append(
                    f"  {icon} Variant {_html.escape(str(variant))}: <i>{_html.escape(short_title)}</i> | {visits}v {clicks}c ({ctr}% CTR)"
                )
            else:
                seen[test_id].append(
                    f"  {icon} Variant {_escape_md(variant)}: _{_escape_md(short_title)}_ | {visits}v {clicks}c ({ctr}% CTR)"
                )

        for test_id, parts in list(seen.items())[:5]:
            if html:
                lines.append(f"\n<b>{_html.escape(str(test_id))}</b>")
            else:
                lines.append(f"\n*{_escape_md(test_id)}*")
            lines.extend(parts)

        return "\n".join(lines)
    except Exception as e:
        return f"❌ Failed to generate A/B leaderboard: {_html.escape(str(e)) if html else _escape_md(e)}"
