"""Unit tests: the in-process usage ledger (spec 022)."""

from __future__ import annotations

import threading

from customs_rag.observability.usage_ledger import UsageLedger


def test_empty_ledger_totals_are_zero() -> None:
    totals = UsageLedger().totals()
    assert totals == {
        "calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0,
        "total_tokens": 0, "cost_usd": 0.0, "by_event": {},
    }


def test_record_aggregates_overall_and_by_event() -> None:
    ledger = UsageLedger()
    ledger.record("classification", model="deepseek", tokens_in=100, tokens_out=50, cost_usd=0.0001)
    ledger.record("classification", tokens_in=10, tokens_out=5, cost_usd=0.0002, cache_hit=True)
    ledger.record("scope_gate", tokens_in=7, tokens_out=3, cost_usd=0.00001)
    totals = ledger.totals()
    assert (totals["calls"], totals["cache_hits"]) == (3, 1)
    assert (totals["input_tokens"], totals["output_tokens"], totals["total_tokens"]) == (117, 58, 175)
    assert totals["cost_usd"] == round(0.00031, 6)
    assert totals["by_event"]["classification"]["calls"] == 2
    assert totals["by_event"]["classification"]["cache_hits"] == 1
    assert totals["by_event"]["scope_gate"]["calls"] == 1
    assert totals["by_event"]["scope_gate"]["total_tokens"] == 10


def test_cache_hit_adds_no_tokens_or_cost() -> None:
    ledger = UsageLedger()
    ledger.record("classification", cache_hit=True)
    totals = ledger.totals()
    assert totals["cache_hits"] == 1
    assert totals["total_tokens"] == 0 and totals["cost_usd"] == 0.0


def test_totals_is_a_snapshot_not_live() -> None:
    ledger = UsageLedger()
    ledger.record("classification", tokens_in=1, tokens_out=1)
    first = ledger.totals()
    ledger.record("classification", tokens_in=1, tokens_out=1)
    assert first["calls"] == 1 and ledger.totals()["calls"] == 2


def test_thread_safety_accumulates_every_call() -> None:
    ledger = UsageLedger()

    def _worker() -> None:
        for _ in range(100):
            ledger.record("classification", tokens_in=1, tokens_out=2, cost_usd=0.000001)

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    totals = ledger.totals()
    assert totals["calls"] == 800 and totals["total_tokens"] == 2400


def test_reset_clears_totals() -> None:
    ledger = UsageLedger()
    ledger.record("classification", tokens_in=1, tokens_out=1, cost_usd=0.5)
    ledger.reset()
    assert ledger.totals()["calls"] == 0 and ledger.totals()["cost_usd"] == 0.0
