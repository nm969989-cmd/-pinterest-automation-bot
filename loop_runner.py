"""
loop_runner.py — Declarative IST Scheduler Runner (Pass 28)
============================================================
Runs scheduled automation loops behind clean seams:
  - MetadataStore: persistent slot dedup & auto_freeze state
  - Clock: timezone-aware UTC clock (zero datetime.utcnow())
  - WorkerMutex: prevents cron + Telegram callbacks from double-waking InstaBox
"""

from __future__ import annotations

import dataclasses
import datetime
import os
import threading
from typing import Any, Callable, Protocol

from catalog_policy import MetadataStore
from logger import get_logger

logger = get_logger(__name__)

_IST_OFFSET = datetime.timedelta(hours=5, minutes=30)
RETRY_COOLDOWN_SECONDS = 15 * 60


class Clock(Protocol):
    def now_utc(self) -> datetime.datetime: ...


class _SystemClock:
    def now_utc(self) -> datetime.datetime:
        return datetime.datetime.now(datetime.timezone.utc)


class _DbMetadataStore:
    def get(self, key: str, default: str = "") -> str:
        from database import get_metadata
        return str(get_metadata(key, default) or default)

    def set(self, key: str, value: str) -> None:
        from database import set_metadata
        set_metadata(key, str(value))


class WorkerMutex:
    """Thread-safe non-blocking mutex protecting the single free-tier InstaBox worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._holder: str = ""

    def acquire(self, owner: str = "loop") -> bool:
        acquired = self._lock.acquire(blocking=False)
        if acquired:
            with self._state_lock:
                self._holder = str(owner or "loop")
        return acquired

    def release(self) -> None:
        with self._state_lock:
            self._holder = ""
        try:
            self._lock.release()
        except RuntimeError:
            pass

    @property
    def holder(self) -> str:
        with self._state_lock:
            return self._holder


# Process-wide shared mutex so cron & Telegram callbacks share the same InstaBox lock.
SHARED_INSTABOX_MUTEX = WorkerMutex()


def _is_flag_enabled(flag_name: str) -> bool:
    clean = str(flag_name or "").strip()
    if not clean:
        return True
    env_val = os.getenv(clean)
    if env_val is not None and env_val.strip() != "":
        return env_val.strip().lower() in ("true", "1", "yes")
    try:
        import config as _cfg
        if hasattr(_cfg, clean):
            val = getattr(_cfg, clean)
            if isinstance(val, bool):
                return val
            return str(val).strip().lower() in ("true", "1", "yes")
    except Exception:
        pass
    return True


def _to_ist(now_utc: datetime.datetime | None) -> datetime.datetime:
    if now_utc is None:
        utc = datetime.datetime.now(datetime.timezone.utc)
    elif now_utc.tzinfo is None:
        utc = now_utc.replace(tzinfo=datetime.timezone.utc)
    else:
        utc = now_utc.astimezone(datetime.timezone.utc)
    return utc + _IST_OFFSET


@dataclasses.dataclass
class LoopSpec:
    id: str
    schedule_kind: str  # "hourly" | "daily" | "weekly" | "interval_hours" | "manual"
    hour_ist: int | None = None
    minute_ist: int = 0
    weekday: int | None = None  # 0=Monday .. 6=Sunday
    fn: Callable[[], Any] = lambda: {"ok": True}
    needs_instabox: bool = False
    enabled_flag: str = "AUTO_4PLATFORM_ENABLED"
    skip_when_frozen: bool = False
    interval_hours: int = 1


class LoopRunner:
    """Declarative IST loop scheduler with slot dedup, freeze guard, and InstaBox mutex."""

    def __init__(
        self,
        metadata_store: MetadataStore | None = None,
        clock: Clock | None = None,
        worker_mutex: WorkerMutex | None = None,
    ) -> None:
        self._meta: MetadataStore = metadata_store if metadata_store is not None else _DbMetadataStore()
        self._clock: Clock = clock if clock is not None else _SystemClock()
        self._mutex: WorkerMutex = worker_mutex if worker_mutex is not None else SHARED_INSTABOX_MUTEX
        self._loops: dict[str, LoopSpec] = {}
        self._in_flight: set[str] = set()
        self._lock = threading.RLock()

    def register_loop(self, spec: LoopSpec) -> None:
        if not spec or not spec.id:
            raise ValueError("LoopSpec.id is required")
        with self._lock:
            self._loops[spec.id] = spec

    def list_loops(self) -> list[LoopSpec]:
        with self._lock:
            return list(self._loops.values())

    def slot_key(self, spec: LoopSpec, now_ist: datetime.datetime) -> str:
        kind = str(spec.schedule_kind or "").strip().lower()
        date_part = now_ist.strftime("%Y-%m-%d")
        if kind == "hourly":
            return f"loop_slot:{spec.id}:{date_part}T{now_ist.hour:02d}"
        if kind == "interval_hours":
            step = max(1, int(spec.interval_hours or 1))
            bucket = (now_ist.hour // step) * step
            return f"loop_slot:{spec.id}:{date_part}T{bucket:02d}"
        if kind == "daily":
            return f"loop_slot:{spec.id}:{date_part}"
        if kind == "weekly":
            iso_year, iso_week, _ = now_ist.isocalendar()
            return f"loop_slot:{spec.id}:{iso_year}-W{iso_week:02d}"
        return f"loop_slot:{spec.id}:{date_part}"

    def is_due(self, spec: LoopSpec, now_ist: datetime.datetime) -> bool:
        kind = str(spec.schedule_kind or "").strip().lower()
        if kind == "manual":
            return False
        if not _is_flag_enabled(spec.enabled_flag):
            return False

        minute = int(spec.minute_ist or 0)
        if kind == "hourly":
            if now_ist.minute < minute:
                return False
        elif kind == "interval_hours":
            step = max(1, int(spec.interval_hours or 1))
            bucket_hour = (now_ist.hour // step) * step
            if (now_ist.hour, now_ist.minute) < (bucket_hour, minute):
                return False
        elif kind == "daily":
            if spec.hour_ist is None:
                return False
            if (now_ist.hour, now_ist.minute) < (int(spec.hour_ist), minute):
                return False
        elif kind == "weekly":
            if spec.weekday is None or now_ist.weekday() != int(spec.weekday):
                return False
            if spec.hour_ist is None:
                return False
            if (now_ist.hour, now_ist.minute) < (int(spec.hour_ist), minute):
                return False
        else:
            return False

        key = self.slot_key(spec, now_ist)
        try:
            existing = str(self._meta.get(key, "") or "").strip()
        except Exception:
            existing = ""
        if existing:
            return False

        # Respect transient retry cooldown so failures don't hammer every tick
        # without burning the permanent day/week/bucket slot.
        retry_key = f"{key}:retry_until"
        try:
            retry_raw = str(self._meta.get(retry_key, "") or "").strip()
            if retry_raw:
                now_ts = (now_ist - _IST_OFFSET).replace(tzinfo=datetime.timezone.utc).timestamp()
                if now_ts < float(retry_raw):
                    return False
        except Exception:
            pass
        return True

    def _is_frozen(self) -> bool:
        try:
            return str(self._meta.get("auto_freeze", "0") or "0").strip() == "1"
        except Exception:
            return False

    def _execute_spec(
        self,
        spec: LoopSpec,
        slot_key: str | None = None,
        owner: str = "cron",
    ) -> dict[str, Any]:
        if spec.skip_when_frozen and self._is_frozen():
            return {"ok": True, "skipped": True, "reason": "auto_freeze", "loop_id": spec.id}

        acquired = False
        if spec.needs_instabox:
            acquired = self._mutex.acquire(owner=f"{owner}:{spec.id}")
            if not acquired:
                return {
                    "ok": False,
                    "skipped": True,
                    "reason": "instabox_busy",
                    "holder": self._mutex.holder,
                    "loop_id": spec.id,
                }

        try:
            result = spec.fn()
            succeeded = not (isinstance(result, dict) and result.get("ok") is False)
            if slot_key:
                now_dt = self._clock.now_utc()
                if succeeded:
                    try:
                        self._meta.set(slot_key, now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
                        self._meta.set(f"{slot_key}:retry_until", "")
                    except Exception as exc:
                        logger.warning(f"[LoopRunner] failed to mark slot {slot_key}: {exc}")
                else:
                    try:
                        retry_until = now_dt.timestamp() + RETRY_COOLDOWN_SECONDS
                        self._meta.set(f"{slot_key}:retry_until", f"{retry_until:.3f}")
                    except Exception as exc:
                        logger.warning(f"[LoopRunner] failed to mark retry cooldown {slot_key}: {exc}")
            return {
                "ok": succeeded,
                "skipped": False,
                "loop_id": spec.id,
                "result": result,
            }
        except Exception as exc:
            logger.error(f"[LoopRunner] loop '{spec.id}' failed: {exc}")
            if slot_key:
                try:
                    retry_until = self._clock.now_utc().timestamp() + RETRY_COOLDOWN_SECONDS
                    self._meta.set(f"{slot_key}:retry_until", f"{retry_until:.3f}")
                except Exception as meta_exc:
                    logger.warning(f"[LoopRunner] failed to mark retry cooldown {slot_key}: {meta_exc}")
            return {
                "ok": False,
                "skipped": False,
                "loop_id": spec.id,
                "error": str(exc)[:200],
            }
        finally:
            if acquired:
                self._mutex.release()
            with self._lock:
                self._in_flight.discard(spec.id)

    def tick(
        self,
        now_utc: datetime.datetime | None = None,
        async_spawn: bool = False,
    ) -> dict[str, Any]:
        """Evaluate all registered loops against now_utc (in IST) and run due ones."""
        current_utc = now_utc if now_utc is not None else self._clock.now_utc()
        now_ist = _to_ist(current_utc)
        ran: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []

        with self._lock:
            specs = list(self._loops.values())

        for spec in specs:
            if not self.is_due(spec, now_ist):
                continue
            key = self.slot_key(spec, now_ist)
            if spec.skip_when_frozen and self._is_frozen():
                skipped.append({"loop_id": spec.id, "reason": "auto_freeze"})
                continue

            if async_spawn:
                with self._lock:
                    if spec.id in self._in_flight:
                        skipped.append({"loop_id": spec.id, "reason": "in_flight"})
                        continue
                    self._in_flight.add(spec.id)
                try:
                    t = threading.Thread(
                        target=self._execute_spec,
                        args=(spec, key, "cron"),
                        daemon=True,
                        name=f"loop-{spec.id}",
                    )
                    t.start()
                    ran.append({"loop_id": spec.id, "spawned": True, "slot": key})
                except Exception as exc:
                    with self._lock:
                        self._in_flight.discard(spec.id)
                    logger.error(f"[LoopRunner] failed to spawn thread for '{spec.id}': {exc}")
                    skipped.append({"loop_id": spec.id, "reason": "spawn_failed"})
            else:
                with self._lock:
                    if spec.id in self._in_flight:
                        skipped.append({"loop_id": spec.id, "reason": "in_flight"})
                        continue
                    self._in_flight.add(spec.id)
                res = self._execute_spec(spec, slot_key=key, owner="cron")
                if res.get("skipped"):
                    skipped.append(res)
                else:
                    ran.append(res)

        return {
            "ok": True,
            "ist_time": now_ist.strftime("%Y-%m-%d %H:%M"),
            "ran": ran,
            "skipped": skipped,
        }

    def run_now(self, loop_id: str) -> dict[str, Any]:
        """Manually trigger a registered loop (shares InstaBox mutex & freeze guard)."""
        with self._lock:
            spec = self._loops.get(str(loop_id or "").strip())
        if not spec:
            return {"ok": False, "skipped": True, "reason": "unknown_loop", "loop_id": loop_id}
        return self._execute_spec(spec, slot_key=None, owner="manual")
