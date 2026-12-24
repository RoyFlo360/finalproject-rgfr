"""Golden-set evals CLI for the customs classification API.

Loads ``evals/golden_set.json``, sends each query to ``POST /v1/classify`` (via
an in-process FastAPI ``TestClient`` by default, or a live server with
``--http``), and reports retrieval/answer metrics against ``evals/thresholds.json``:

- ``recall_at_5``: an expected code appears among the top-5 candidate codes.
- ``mrr``: mean reciprocal rank of the first expected code in the candidate list.
- ``top_1`` / ``top_3``: an expected code is the first / among the first 3 codes.
- ``citation_coverage``: answered responses that carry at least one citation
  and a non-null result, divided by the number of answered responses.
- ``abstention_rate``: share of responses with status ``abstained``.

The runner never crashes on an empty corpus or a failing case: per-case errors
are recorded and the summary still prints. Exit code is 0 unless ``--gate`` is
passed and a metric is below its threshold (then 1).

Codes are compared on their digits (8-digit fracción vs. 10-digit NICO child);
an expected 8-digit code is matched by any candidate that starts with it.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_SET_PATH = REPO_ROOT / "evals" / "golden_set.json"
THRESHOLDS_PATH = REPO_ROOT / "evals" / "thresholds.json"
MAX_CANDIDATE_LOOKAHEAD = 5


def _digits(value: Any) -> str:
    if value is None:
        return ""
    return "".join(ch for ch in str(value) if ch.isdigit())


def _codes_match(candidate: str, expected: str) -> bool:
    if not candidate or not expected:
        return False
    if candidate == expected:
        return True
    shorter, longer = (candidate, expected) if len(candidate) <= len(expected) else (expected, candidate)
    return len(shorter) >= 8 and longer.startswith(shorter)


def _ranked_codes(answer: dict[str, Any]) -> list[str]:
    """Candidate codes in rank order; the chosen result code leads if not listed."""
    candidates = answer.get("candidates") or []
    ordered = sorted(
        (c for c in candidates if isinstance(c, dict)),
        key=lambda c: c.get("rank") if isinstance(c.get("rank"), int) else 999,
    )
    codes: list[str] = []
    for cand in ordered:
        code = _digits(cand.get("code")) or _digits(cand.get("formatted_code"))
        if code and code not in codes:
            codes.append(code)
    result = answer.get("result") or {}
    result_code = _digits(result.get("code")) if isinstance(result, dict) else ""
    if result_code and not any(_codes_match(code, result_code) for code in codes):
        codes.insert(0, result_code)
    return codes


def _first_match_rank(codes: list[str], expected_codes: list[str]) -> int | None:
    for index, code in enumerate(codes):
        for expected in expected_codes:
            if _codes_match(code, expected):
                return index + 1
    return None


def _evaluate_case(answer: dict[str, Any], expected_codes: list[str]) -> dict[str, Any]:
    status = answer.get("status") or "unknown"
    codes = _ranked_codes(answer)
    top = codes[:MAX_CANDIDATE_LOOKAHEAD]
    rank = _first_match_rank(codes, expected_codes)
    citations = answer.get("citations") or []
    has_result = answer.get("result") is not None
    answered = status == "answered"
    return {
        "status": status,
        "rank": rank,
        "recall_at_5": bool(rank is not None and rank <= 5),
        "top_1": bool(rank == 1),
        "top_3": bool(rank is not None and rank <= 3),
        "reciprocal_rank": (1.0 / rank) if rank else 0.0,
        "citation_ok": bool(answered and len(citations) >= 1 and has_result),
        "answered": answered,
        "abstained": status == "abstained",
        "returned_codes": top,
        "citations": len(citations),
    }


def _load_cases(limit: int | None) -> list[dict[str, Any]]:
    payload = json.loads(GOLDEN_SET_PATH.read_text(encoding="utf-8"))
    cases = payload.get("cases") if isinstance(payload, dict) else payload
    if not isinstance(cases, list):
        raise ValueError("golden_set.json must be a list or {'cases': [...]}")
    cases = [case for case in cases if isinstance(case, dict)]
    if limit is not None:
        cases = cases[: max(0, limit)]
    return cases


def _load_thresholds() -> dict[str, float]:
    if not THRESHOLDS_PATH.is_file():
        return {}
    payload = json.loads(THRESHOLDS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}
    return {k: float(v) for k, v in payload.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _post_json_http(url: str, query: str, timeout: float) -> tuple[int, dict[str, Any]]:
    import httpx  # imported lazily: only the --http mode needs it

    endpoint = url.rstrip("/") + "/v1/classify"
    response = httpx.post(endpoint, json={"query": query}, timeout=timeout)
    try:
        body = response.json()
    except ValueError:
        body = {"error": {"code": "invalid_json", "message": response.text[:200]}}
    return response.status_code, body if isinstance(body, dict) else {}


def _make_transport(args: argparse.Namespace, stack: Any):
    """Return a callable(query) -> (status_code, json_body).

    In-process mode enters the FastAPI ``TestClient`` context manager (via
    ``stack``) so application lifespan hooks run and shut down cleanly.
    """
    if args.http:
        url = args.http

        def _http(query: str) -> tuple[int, dict[str, Any]]:
            return _post_json_http(url, query, args.timeout)

        return _http

    if str(REPO_ROOT / "src") not in sys.path and (REPO_ROOT / "src").is_dir():
        sys.path.insert(0, str(REPO_ROOT / "src"))
    from fastapi.testclient import TestClient

    from customs_rag.api.main import create_app
    from customs_rag.shared.config import Settings, get_settings

    if args.live_llm:
        # Real providers: settings come from the environment / repo .env (keys).
        get_settings.cache_clear()
        settings = Settings(LLM_FAKE=False)
    else:
        # Hermetic default (FakeLLM): the lazy dependency factories call
        # get_settings(), which prefers environment variables over .env. Force
        # LLM_FAKE in the process environment so no factory can reach a real
        # provider; restore the environment when the run finishes.
        previous_fake = os.environ.get("LLM_FAKE")
        os.environ["LLM_FAKE"] = "true"

        def _restore_env() -> None:
            if previous_fake is None:
                os.environ.pop("LLM_FAKE", None)
            else:
                os.environ["LLM_FAKE"] = previous_fake
            get_settings.cache_clear()

        stack.callback(_restore_env)
        get_settings.cache_clear()
        settings = get_settings()
    app = create_app(settings)
    client = stack.enter_context(TestClient(app, raise_server_exceptions=False))

    def _inproc(query: str) -> tuple[int, dict[str, Any]]:
        response = client.post("/v1/classify", json={"query": query})
        try:
            body = response.json()
        except ValueError:
            body = {"error": {"code": "invalid_json", "message": response.text[:200]}}
        return response.status_code, body if isinstance(body, dict) else {}

    return _inproc


def run(args: argparse.Namespace) -> dict[str, Any]:
    cases = _load_cases(args.limit)
    thresholds = _load_thresholds()
    with contextlib.ExitStack() as stack:
        transport = _make_transport(args, stack)
        return _run_cases(cases, thresholds, transport, args)


def _run_cases(
    cases: list[dict[str, Any]],
    thresholds: dict[str, float],
    transport: Any,
    args: argparse.Namespace,
) -> dict[str, Any]:

    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    misses: list[dict[str, Any]] = []
    answered_total = 0
    citation_ok_total = 0
    abstained_total = 0

    for case in cases:
        case_id = str(case.get("id", ""))
        query = str(case.get("query", ""))
        expected = [_digits(code) for code in (case.get("expected_codes") or []) if _digits(code)]
        try:
            status_code, body = transport(query)
        except Exception as exc:  # noqa: BLE001 - a broken case must not stop the run
            errors.append({"id": case_id, "error": f"{type(exc).__name__}: {exc}"})
            results.append({"id": case_id, "ok": False})
            continue
        if status_code != 200:
            err = body.get("error") if isinstance(body.get("error"), dict) else {}
            errors.append(
                {"id": case_id, "status_code": status_code, "code": err.get("code"), "message": err.get("message")}
            )
            results.append({"id": case_id, "ok": False, "status_code": status_code})
            continue

        outcome = _evaluate_case(body, expected)
        outcome["id"] = case_id
        outcome["ok"] = True
        results.append(outcome)
        if outcome["answered"]:
            answered_total += 1
            if outcome["citation_ok"]:
                citation_ok_total += 1
        if outcome["abstained"]:
            abstained_total += 1
        if not outcome["recall_at_5"]:
            misses.append(
                {
                    "id": case_id,
                    "expected": expected,
                    "status": outcome["status"],
                    "returned": outcome["returned_codes"],
                }
            )

    evaluated = [r for r in results if r.get("ok")]
    total = len(cases)
    count = len(evaluated)
    if count:
        recall_at_5 = sum(1 for r in evaluated if r["recall_at_5"]) / count
        top_1 = sum(1 for r in evaluated if r["top_1"]) / count
        top_3 = sum(1 for r in evaluated if r["top_3"]) / count
        mrr = sum(r["reciprocal_rank"] for r in evaluated) / count
    else:
        recall_at_5 = top_1 = top_3 = mrr = 0.0
    citation_coverage = (citation_ok_total / answered_total) if answered_total else 0.0
    abstention_rate = (abstained_total / count) if count else 0.0

    metrics = {
        "recall_at_5": round(recall_at_5, 4),
        "mrr": round(mrr, 4),
        "top_1": round(top_1, 4),
        "top_3": round(top_3, 4),
        "citation_coverage": round(citation_coverage, 4),
        "abstention_rate": round(abstention_rate, 4),
    }

    gate_failures: list[dict[str, Any]] = []
    for key in ("recall_at_5", "top_3_accuracy", "citation_coverage"):
        if key not in thresholds:
            continue
        observed = metrics["top_3"] if key == "top_3_accuracy" else metrics.get(key)
        threshold = thresholds[key]
        if observed is None or observed < threshold:
            gate_failures.append({"metric": key, "observed": observed, "threshold": threshold})

    summary: dict[str, Any] = {
        "cases": total,
        "evaluated": count,
        "errors": len(errors),
        "answered": answered_total,
        "abstained": abstained_total,
        "no_evidence": sum(1 for r in evaluated if r.get("status") == "no_evidence"),
        "metrics": metrics,
        "thresholds": thresholds,
        "gate": {
            "passed": not gate_failures and count > 0 and total > 0,
            "failures": gate_failures,
        },
        "misses": misses[: args.max_misses],
        "error_samples": errors[: args.max_misses],
    }
    if args.verbose:
        summary["results"] = results
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the customs-rag golden-set evals.")
    parser.add_argument("--limit", type=int, default=None, help="evaluate only the first N cases")
    parser.add_argument("--http", default="", help="base URL of a running API (default: in-process TestClient)")
    parser.add_argument("--live-llm", action="store_true", help="use the real LLM instead of FakeLLM (in-process mode)")
    parser.add_argument("--output", default="", help="write the JSON summary to this path")
    parser.add_argument("--gate", action="store_true", help="exit 1 when a metric is below evals/thresholds.json")
    parser.add_argument("--timeout", type=float, default=60.0, help="per-request timeout in seconds (--http mode)")
    parser.add_argument("--max-misses", type=int, default=25, help="how many misses/errors to include in the summary")
    parser.add_argument("--verbose", action="store_true", help="include per-case results in the JSON summary")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        summary = run(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(summary, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        out_path = Path(args.output)
        if not out_path.is_absolute():
            out_path = REPO_ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        print(f"report written to {out_path}", file=sys.stderr)

    if args.gate and not summary["gate"]["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
