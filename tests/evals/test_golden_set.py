"""Evals contract tests: golden set shape, thresholds file and snapshot codes.

``evals/golden_set.json`` and ``evals/thresholds.json`` are delivered by the
evals owner (spec 006); these tests fail at read until those files exist (the
TDD red state) and then guard their shape. The ``@real_data`` test proves every
expected code exists in the DuckDB snapshot.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from customs_rag.shared.text import visible_length
from tests.conftest import snapshot_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_SET = REPO_ROOT / "evals" / "golden_set.json"
THRESHOLDS = REPO_ROOT / "evals" / "thresholds.json"

MIN_CASES = 50
MIN_QUERY_CHARS = 10
REQUIRED_CASE_KEYS = ("id", "query", "expected_codes", "category")
REQUIRED_THRESHOLD_KEYS = ("recall_at_5", "top_3_accuracy", "citation_coverage")


def _load_json(path: Path) -> Any:
    assert path.is_file(), f"{path} does not exist"
    return json.loads(path.read_text(encoding="utf-8"))


def _golden_cases() -> list[Any]:
    payload = _load_json(GOLDEN_SET)
    cases = payload.get("cases") if isinstance(payload, dict) else payload
    assert isinstance(cases, list), "golden_set.json must be a list or {'cases': [...]}"
    return cases


def _dict_cases() -> list[dict[str, Any]]:
    return [case for case in _golden_cases() if isinstance(case, dict)]


def _thresholds() -> dict[str, Any]:
    payload = _load_json(THRESHOLDS)
    assert isinstance(payload, dict), "thresholds.json must be a JSON object"
    return payload


def test_golden_set_has_at_least_fifty_cases() -> None:
    assert len(_golden_cases()) >= MIN_CASES


def test_every_case_is_an_object_with_the_required_keys() -> None:
    problems: list[str] = []
    for index, case in enumerate(_golden_cases()):
        if not isinstance(case, dict):
            problems.append(f"case #{index}: not a JSON object")
            continue
        missing = [key for key in REQUIRED_CASE_KEYS if key not in case]
        if missing:
            problems.append(f"{case.get('id', f'#{index}')}: missing {', '.join(missing)}")
    assert not problems, "; ".join(problems)


def test_case_ids_are_unique_non_empty_strings() -> None:
    ids = [case.get("id") for case in _dict_cases()]
    invalid = [case_id for case_id in ids if not isinstance(case_id, str) or not case_id.strip()]
    assert not invalid, f"every case id must be a non-empty string: {invalid[:5]}"
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    assert not duplicates, "duplicate case ids: " + ", ".join(duplicates)


def test_queries_are_strings_of_at_least_ten_characters() -> None:
    problems = [
        f"{case.get('id')}: query must be a string of at least {MIN_QUERY_CHARS} characters"
        for case in _dict_cases()
        if not isinstance(case.get("query"), str) or len(case["query"]) < MIN_QUERY_CHARS
    ]
    assert not problems, "; ".join(problems)


def test_queries_pass_the_visible_length_gate() -> None:
    problems = [
        f"{case.get('id')}: visible_length={visible_length(case['query'])}"
        for case in _dict_cases()
        if isinstance(case.get("query"), str)
        and visible_length(case["query"]) < MIN_QUERY_CHARS
    ]
    assert not problems, "queries below the 10-visible-character gate: " + "; ".join(problems)


def test_expected_codes_are_non_empty_lists_of_digit_strings() -> None:
    problems: list[str] = []
    for case in _dict_cases():
        label = case.get("id")
        codes = case.get("expected_codes")
        if not isinstance(codes, list) or not codes:
            problems.append(f"{label}: expected_codes must be a non-empty list")
            continue
        for code in codes:
            if (
                not isinstance(code, str)
                or not code.isascii()
                or not code.isdigit()
                or len(code) not in (8, 10)
            ):
                problems.append(f"{label}: invalid code {code!r}")
    assert not problems, "; ".join(problems)


def test_categories_are_non_empty_strings() -> None:
    problems = [
        f"{case.get('id')}: category must be a non-empty string"
        for case in _dict_cases()
        if not isinstance(case.get("category"), str) or not case["category"].strip()
    ]
    assert not problems, "; ".join(problems)


def test_thresholds_declare_the_required_metrics() -> None:
    thresholds = _thresholds()
    missing = [key for key in REQUIRED_THRESHOLD_KEYS if key not in thresholds]
    assert not missing, "thresholds.json is missing: " + ", ".join(missing)


def test_threshold_values_are_numbers_between_zero_and_one() -> None:
    thresholds = _thresholds()
    problems: list[str] = []
    for key in REQUIRED_THRESHOLD_KEYS:
        value = thresholds.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= 1
        ):
            problems.append(f"{key}={value!r}")
    assert not problems, "thresholds must be numbers in [0, 1]: " + "; ".join(problems)


@pytest.mark.real_data
def test_every_expected_code_exists_in_the_snapshot() -> None:
    from customs_rag.corpus.adapters.extract_duckdb import read_snapshot

    directory = snapshot_dir()
    assert directory is not None, "the real_data marker should skip without a snapshot"
    data = read_snapshot(directory / "arancel_mx.duckdb")
    codes = {row["code"] for row in data.rows}
    assert codes, "the snapshot returned no rows"
    missing = sorted(
        f"{case.get('id')}:{code}"
        for case in _dict_cases()
        for code in case.get("expected_codes", [])
        if code not in codes
    )
    assert not missing, "expected codes not present in the snapshot: " + ", ".join(missing)
