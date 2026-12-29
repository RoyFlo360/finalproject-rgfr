"""Review feedback -> golden-set cases (spec 020).

A human review stored in ``review_decisions`` becomes a golden-set candidate
when the request that produced it still carries its context in ``request_log``
(``query_text`` and ``result_code``, added by migration
``0004_request_log_context``). Rules:

- ``accepted`` -> ``final_code`` when it is a usable 8/10-digit code, else the
  recorded ``result_code``;
- ``modified`` -> ``final_code`` (a modification without a replacement code is
  not exported);
- ``rejected`` -> ``final_code`` (a rejection without a replacement code is not
  a positive golden case);
- rows with no query, a query under 10 visible characters or no usable code
  are skipped, and ids already in the golden set are deduplicated.

The module never logs, prints or returns anything beyond the case dicts; the
caller decides where they are written.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from customs_rag.shared.text import visible_length

MIN_QUERY_CHARS = 10
REVIEW_CASE_CATEGORY = "reviewed"
VALID_CODE_LENGTHS = (8, 10)

_SELECT_REVIEWED = """
SELECT rd.request_id AS request_id,
       rd.decision AS decision,
       rd.final_code AS final_code,
       rl.query_text AS query_text,
       rl.result_code AS result_code
FROM review_decisions AS rd
JOIN request_log AS rl ON rl.request_id = rd.request_id
ORDER BY rd.reviewed_at ASC, rd.request_id ASC
"""


def normalize_code(value: Any) -> str | None:
    """Return the digits of an 8- or 10-digit tariff code, else ``None``."""
    if value is None:
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return digits if len(digits) in VALID_CODE_LENGTHS else None


def review_case_id(request_id: str) -> str:
    """Deterministic golden-set id for a reviewed request."""
    return f"review-{request_id}"


def _expected_code(decision: Any, final_code: Any, result_code: Any) -> str | None:
    final = normalize_code(final_code)
    if decision == "accepted":
        return final if final is not None else normalize_code(result_code)
    if decision in ("modified", "rejected"):
        return final
    return None


def build_case(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """Shape one joined review row into a golden-set case, or ``None`` to skip."""
    request_id = row.get("request_id")
    if not isinstance(request_id, str) or not request_id.strip():
        return None
    query_text = row.get("query_text")
    if not isinstance(query_text, str) or visible_length(query_text) < MIN_QUERY_CHARS:
        return None
    code = _expected_code(row.get("decision"), row.get("final_code"), row.get("result_code"))
    if code is None:
        return None
    return {
        "id": review_case_id(request_id),
        "query": query_text,
        "expected_codes": [code],
        "category": REVIEW_CASE_CATEGORY,
    }


def collect_review_cases(
    engine: Engine, *, existing_ids: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """Join ``review_decisions`` with ``request_log`` and shape golden cases.

    ``existing_ids`` (the golden set's current case ids) and any duplicate id
    within the result are dropped so a merge only adds genuinely new cases.
    """
    seen = {str(case_id) for case_id in existing_ids}
    with engine.connect() as conn:
        rows = conn.execute(text(_SELECT_REVIEWED)).mappings().all()
    cases: list[dict[str, Any]] = []
    for row in rows:
        case = build_case(row)
        if case is None or case["id"] in seen:
            continue
        seen.add(case["id"])
        cases.append(case)
    return cases


def _load_golden(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ValueError(f"{path} must be a JSON object with a 'cases' list")
    return payload


def merge_review_cases(
    golden_set_path: str | Path, cases: Sequence[Mapping[str, Any]]
) -> int:
    """Append the cases whose id is not in the golden set; return the number added.

    The file is rewritten only when something was added: ``ensure_ascii=False``,
    ``indent=2`` and a trailing newline, with every other top-level key kept.
    """
    path = Path(golden_set_path)
    payload = _load_golden(path)
    existing: list[Any] = payload["cases"]
    known = {
        case.get("id")
        for case in existing
        if isinstance(case, Mapping) and isinstance(case.get("id"), str)
    }
    added = 0
    for case in cases:
        if not isinstance(case, Mapping):
            continue
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id.strip() or case_id in known:
            continue
        existing.append(dict(case))
        known.add(case_id)
        added += 1
    if added:
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return added
