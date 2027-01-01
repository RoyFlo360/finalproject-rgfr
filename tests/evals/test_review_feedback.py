"""Unit tests: review feedback -> golden cases (spec 020).

Pure functions only: digit normalisation, case shaping from fabricated rows and
golden-set merge against ``tmp_path`` files. The real
``evals/golden_set.json`` is never read or written here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from evals.review_feedback import build_case, merge_review_cases, normalize_code

QUERY = "leche en polvo descremada para importar"


def _row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "request_id": "req_1",
        "decision": "accepted",
        "final_code": None,
        "result_code": "04021001",
        "query_text": QUERY,
    }
    row.update(overrides)
    return row


def _golden(tmp_path: Path, cases: list[dict[str, Any]]) -> Path:
    path = tmp_path / "golden_set.json"
    path.write_text(
        json.dumps({"cases": cases}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


# --- normalize_code ---------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("04021001", "04021001"),
        ("0402.10.01", "04021001"),
        ("0402.10.01.99", "0402100199"),
        ("0402100199", "0402100199"),
        (" 0402-10-01 ", "04021001"),
    ],
)
def test_normalize_code_keeps_only_8_or_10_digit_codes(value: str, expected: str) -> None:
    assert normalize_code(value) == expected


def test_normalize_code_rejects_missing_short_and_long_values() -> None:
    for value in (None, "", "abc", "1234", "0402", "040210011234", "04021001012345"):
        assert normalize_code(value) is None, value


# --- build_case -------------------------------------------------------------


def test_build_case_shapes_an_accepted_row() -> None:
    assert build_case(_row()) == {
        "id": "review-req_1",
        "query": QUERY,
        "expected_codes": ["04021001"],
        "category": "reviewed",
    }


def test_build_case_accepted_prefers_final_code_and_falls_back_to_result_code() -> None:
    with_final = build_case(_row(final_code="04021099"))
    assert with_final is not None and with_final["expected_codes"] == ["04021099"]
    without_final = build_case(_row(final_code=None))
    assert without_final is not None and without_final["expected_codes"] == ["04021001"]
    # A present but unusable final_code falls back to the recorded result code.
    garbage_final = build_case(_row(final_code="1234"))
    assert garbage_final is not None and garbage_final["expected_codes"] == ["04021001"]


@pytest.mark.parametrize("decision", ["modified", "rejected"])
def test_build_case_modified_and_rejected_require_a_final_code(decision: str) -> None:
    with_final = build_case(_row(decision=decision, final_code="04021099"))
    assert with_final is not None
    assert with_final["expected_codes"] == ["04021099"]
    assert with_final["category"] == "reviewed"
    assert build_case(_row(decision=decision, final_code=None)) is None


def test_build_case_normalises_a_formatted_final_code() -> None:
    case = build_case(_row(decision="modified", final_code="0402.10.99"))
    assert case is not None
    assert case["expected_codes"] == ["04021099"]


def test_build_case_skips_unknown_decisions() -> None:
    assert build_case(_row(decision="maybe")) is None
    assert build_case(_row(decision="")) is None
    assert build_case(_row(decision=None)) is None


def test_build_case_skips_missing_short_or_invisible_queries() -> None:
    assert build_case(_row(query_text=None)) is None
    assert build_case(_row(query_text="una leche")) is None
    assert build_case(_row(query_text="   uni\u200bdad   ")) is None
    assert build_case(_row(query_text="diez carac")) is not None  # 10 visible chars


def test_build_case_skips_rows_without_a_usable_code() -> None:
    assert build_case(_row(result_code=None)) is None
    assert build_case(_row(result_code="1234")) is None
    assert build_case(_row(result_code="0402.10.0")) is None


def test_build_case_skips_rows_without_a_request_id() -> None:
    assert build_case(_row(request_id=None)) is None
    assert build_case(_row(request_id="")) is None


# --- merge_review_cases -----------------------------------------------------


def test_merge_appends_only_new_ids_and_returns_the_count(tmp_path: Path) -> None:
    existing = {"id": "ali-001", "query": QUERY, "expected_codes": ["04021001"],
                "category": "alimentos"}
    path = _golden(tmp_path, [existing])
    new_case = {"id": "review-req_9", "query": "queso fresco para venta al por menor",
                "expected_codes": ["04061001"], "category": "reviewed"}
    duplicate = {"id": "ali-001", "query": "otra consulta larga aqui",
                 "expected_codes": ["04021099"], "category": "reviewed"}

    added = merge_review_cases(path, [duplicate, new_case])

    assert added == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert [case["id"] for case in payload["cases"]] == ["ali-001", "review-req_9"]
    assert payload["cases"][0] == existing


def test_merge_preserves_other_top_level_keys(tmp_path: Path) -> None:
    path = tmp_path / "golden_set.json"
    path.write_text(
        json.dumps({"version": 1, "cases": []}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    case = {"id": "review-req_1", "query": QUERY, "expected_codes": ["04021001"],
            "category": "reviewed"}
    assert merge_review_cases(path, [case]) == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["cases"] == [case]


def test_merge_dedupes_within_the_input_batch(tmp_path: Path) -> None:
    path = _golden(tmp_path, [])
    case = {"id": "review-req_1", "query": QUERY, "expected_codes": ["04021001"],
            "category": "reviewed"}
    assert merge_review_cases(path, [case, dict(case)]) == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert [item["id"] for item in payload["cases"]] == ["review-req_1"]


def test_merge_returns_zero_and_leaves_the_file_byte_identical(tmp_path: Path) -> None:
    raw = '{\r\n  "cases": [\r\n    {\r\n      "id": "ali-001"\r\n    }\r\n  ]\r\n}\r\n'
    path = tmp_path / "golden_set.json"
    path.write_bytes(raw.encode("utf-8"))
    case = {"id": "ali-001", "query": QUERY, "expected_codes": ["04021001"],
            "category": "reviewed"}
    assert merge_review_cases(path, [case]) == 0
    assert path.read_bytes() == raw.encode("utf-8")


def test_merge_writes_unescaped_utf8_json_with_trailing_newline(tmp_path: Path) -> None:
    path = _golden(tmp_path, [])
    case = {"id": "review-req_1", "query": "café tostado en grano para cafetería",
            "expected_codes": ["09012199"], "category": "reviewed"}
    assert merge_review_cases(path, [case]) == 1
    text_out = path.read_bytes().decode("utf-8")
    assert "café" in text_out and "cafetería" in text_out
    assert "\\u" not in text_out
    assert text_out.endswith("\n") and not text_out.endswith("\n\n")
    assert text_out == json.dumps({"cases": [case]}, ensure_ascii=False, indent=2) + "\n"


def test_merge_rejects_a_file_without_a_cases_list(tmp_path: Path) -> None:
    path = tmp_path / "not_golden.json"
    path.write_text('{"nope": 1}', encoding="utf-8")
    with pytest.raises(ValueError):
        merge_review_cases(path, [])
