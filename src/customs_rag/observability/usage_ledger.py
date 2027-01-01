"""In-process usage ledger: running token and cost totals per event (spec 022).

Thread-safe: requests run on a worker pool, so the lock keeps totals consistent.
A restart starts at zero; per-request cost is already persisted on messages and
trace rows. Events: ``classification`` (generation call) and ``scope_gate`` (the
tiny classifier call).
"""

from __future__ import annotations

import threading
from typing import Any

__all__ = ["UsageLedger"]


def _empty_bucket() -> dict[str, Any]:
    return {
        "calls": 0,
        "cache_hits": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
    }


def _snapshot(bucket: dict[str, Any]) -> dict[str, Any]:
    return {**bucket, "cost_usd": round(float(bucket["cost_usd"]), 6)}


class UsageLedger:
    """Accumulates token and cost usage per event type (in-process)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, dict[str, Any]] = {}

    def record(
        self,
        event: str,
        *,
        model: str = "",
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
        cache_hit: bool = False,
    ) -> None:
        """Add one finished call to the running totals for ``event``."""
        with self._lock:
            bucket = self._events.setdefault(event, _empty_bucket())
            bucket["calls"] += 1
            bucket["cache_hits"] += 1 if cache_hit else 0
            bucket["input_tokens"] += int(tokens_in or 0)
            bucket["output_tokens"] += int(tokens_out or 0)
            bucket["total_tokens"] += int(tokens_in or 0) + int(tokens_out or 0)
            bucket["cost_usd"] += float(cost_usd or 0.0)

    def totals(self) -> dict[str, Any]:
        """A consistent snapshot: overall totals plus a ``by_event`` breakdown."""
        with self._lock:
            combined = _empty_bucket()
            by_event: dict[str, dict[str, Any]] = {}
            for event, bucket in self._events.items():
                by_event[event] = _snapshot(bucket)
                for key in ("calls", "cache_hits", "input_tokens", "output_tokens", "total_tokens"):
                    combined[key] += bucket[key]
                combined["cost_usd"] += bucket["cost_usd"]
            snapshot = _snapshot(combined)
            snapshot["by_event"] = by_event
            return snapshot

    def reset(self) -> None:
        """Clear all totals (tests only)."""
        with self._lock:
            self._events.clear()
