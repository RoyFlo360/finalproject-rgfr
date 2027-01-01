"""Integration tests: review feedback -> golden cases (spec 020).

A temporary SQLite database built with ``alembic upgrade head`` (same pattern as
``test_conversation_ordering.py``). No Postgres, no network.

Covers: migration 0004 adds ``request_log.query_text`` / ``result_code`` (and
downgrades cleanly); ``record_request`` persists them on insert and update
without clearing an existing value when ``None``; the exporter applies the
accepted/modified/rejected rules and the skip rules; the merge dedupes by id
against a golden file in ``tmp_path`` (the real golden set is never touched).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from alembic import command
from customs_rag.classification.fakes import FakeClassificationRepository
from customs_rag.classification.repository import PostgresClassificationRepository
from customs_rag.classification.schemas import ReviewRequest
from evals.review_feedback import collect_review_cases, merge_review_cases

ROOT = Path(__file__).resolve().parents[2]
QUERY = "leche en polvo descremada para importar"
NEW_REVISION = "0004_request_log_context"
PREVIOUS_REVISION = "0003_conversations"


def _config(db_path: Path) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    config.attributes["configure_logger"] = False
    return config


def _engine(tmp_path: Path, name: str = "review_feedback.db") -> tuple[Engine, Path]:
    db_path = tmp_path / name
    command.upgrade(_config(db_path), "head")
    return create_engine(f"sqlite:///{db_path.as_posix()}"), db_path


def _columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def _seed(
    engine: Engine,
    request_id: str,
    *,
    decision: str = "accepted",
    final_code: str | None = None,
    query_text: str | None = QUERY,
    result_code: str | None = "04021001",
    status: str = "answered",
) -> None:
    """Insert one request_log row and one review_decisions row directly."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO request_log "
                "(request_id, trace_id, status, query_text, result_code) "
                "VALUES (:request_id, :trace_id, :status, :query_text, :result_code)"
            ),
            {
                "request_id": request_id,
                "trace_id": f"tr_{request_id}",
                "status": status,
                "query_text": query_text,
                "result_code": result_code,
            },
        )
        conn.execute(
            text(
                "INSERT INTO review_decisions "
                "(request_id, reviewer, decision, final_code, comment) "
                "VALUES (:request_id, 'ana', :decision, :final_code, NULL)"
            ),
            {
                "request_id": request_id,
                "decision": decision,
                "final_code": final_code,
            },
        )


# --- migration 0004 ---------------------------------------------------------


def test_request_log_has_the_new_nullable_text_columns(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    columns = {column["name"]: column for column in inspect(engine).get_columns("request_log")}
    for name in ("query_text", "result_code"):
        assert name in columns, f"request_log.{name} is missing"
        assert columns[name]["type"].__class__.__name__.upper() == "TEXT"
        assert columns[name]["nullable"] is True
    assert {"request_id", "trace_id", "status", "created_at"} <= set(columns)


def test_downgrade_and_upgrade_of_0004_round_trips(tmp_path: Path) -> None:
    db_path = tmp_path / "migration_0004.db"
    config = _config(db_path)
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        assert {"query_text", "result_code"} <= _columns(engine, "request_log")
    finally:
        engine.dispose()

    command.downgrade(config, PREVIOUS_REVISION)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        assert _columns(engine, "request_log") == {
            "request_id",
            "trace_id",
            "status",
            "created_at",
        }
        with engine.connect() as conn:
            heads = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        assert [row[0] for row in heads] == [PREVIOUS_REVISION]
    finally:
        engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        assert {"query_text", "result_code"} <= _columns(engine, "request_log")
        with engine.connect() as conn:
            heads = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        assert [row[0] for row in heads] == [NEW_REVISION]
    finally:
        engine.dispose()


# --- record_request ---------------------------------------------------------


def _request_row(engine: Engine, request_id: str) -> dict[str, Any]:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT trace_id, status, query_text, result_code FROM request_log "
                "WHERE request_id = :request_id"
            ),
            {"request_id": request_id},
        ).mappings().one()
    return dict(row)


def test_record_request_inserts_query_text_and_result_code(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    repo = PostgresClassificationRepository(engine)
    repo.record_request(
        "req_1", "tr_1", "answered", query_text=QUERY, result_code="04021001"
    )
    row = _request_row(engine, "req_1")
    assert row["trace_id"] == "tr_1"
    assert row["status"] == "answered"
    assert row["query_text"] == QUERY
    assert row["result_code"] == "04021001"


def test_record_request_update_sets_given_values_and_keeps_existing_ones(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    repo = PostgresClassificationRepository(engine)
    repo.record_request(
        "req_1", "tr_1", "abstained", query_text=QUERY, result_code=None
    )
    row = _request_row(engine, "req_1")
    assert row["query_text"] == QUERY and row["result_code"] is None

    # The replay/update branch: a provided result_code is set, and a None
    # query_text never clears the stored value.
    repo.record_request(
        "req_1", "tr_2", "answered", query_text=None, result_code="04021001"
    )
    row = _request_row(engine, "req_1")
    assert row["trace_id"] == "tr_2"
    assert row["status"] == "answered"
    assert row["query_text"] == QUERY
    assert row["result_code"] == "04021001"

    # Both None: only trace_id/status change.
    repo.record_request("req_1", "tr_3", "abstained")
    row = _request_row(engine, "req_1")
    assert row["trace_id"] == "tr_3"
    assert row["status"] == "abstained"
    assert row["query_text"] == QUERY
    assert row["result_code"] == "04021001"


def test_record_request_keeps_the_three_positional_argument_call(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    repo = PostgresClassificationRepository(engine)
    repo.record_request("req_legacy", "tr_legacy", "abstained")
    row = _request_row(engine, "req_legacy")
    assert row == {
        "trace_id": "tr_legacy",
        "status": "abstained",
        "query_text": None,
        "result_code": None,
    }


# --- collect_review_cases ---------------------------------------------------


def test_collect_review_cases_applies_the_decision_rules(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    # accepted, final_code wins over result_code
    _seed(engine, "req_acc_final", decision="accepted", final_code="04021099")
    # accepted, no final_code -> result_code
    _seed(engine, "req_acc_result", decision="accepted", final_code=None)
    # accepted, no final_code and no result_code -> skipped
    _seed(engine, "req_acc_no_code", decision="accepted", final_code=None, result_code=None)
    # modified with final_code -> exported
    _seed(engine, "req_mod", decision="modified", final_code="0402.10.01")
    # modified without final_code -> skipped (result_code is not a replacement)
    _seed(engine, "req_mod_none", decision="modified", final_code=None)
    # rejected with final_code -> exported; rejected without -> skipped
    _seed(engine, "req_rej", decision="rejected", final_code="04021099")
    _seed(engine, "req_rej_none", decision="rejected", final_code=None)
    # skip rules: no query text, query shorter than 10 visible chars
    _seed(engine, "req_no_query", query_text=None, final_code="04021001")
    _seed(engine, "req_short", query_text="una leche", final_code="04021001")
    # request_log row with no review -> ignored
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO request_log "
                "(request_id, trace_id, status, query_text, result_code) "
                "VALUES ('req_unreviewed', 'tr_u', 'answered', :q, '04021001')"
            ),
            {"q": QUERY},
        )
    # review_decisions row whose request_log row has no query -> skipped
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO request_log (request_id, trace_id, status) "
                "VALUES ('req_orphan_log', 'tr_o', 'answered')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO review_decisions "
                "(request_id, reviewer, decision, final_code) "
                "VALUES ('req_orphan_log', 'ana', 'accepted', '04021001')"
            )
        )

    cases = collect_review_cases(engine)

    by_id = {case["id"]: case for case in cases}
    assert set(by_id) == {
        "review-req_acc_final",
        "review-req_acc_result",
        "review-req_mod",
        "review-req_rej",
    }
    assert by_id["review-req_acc_final"] == {
        "id": "review-req_acc_final",
        "query": QUERY,
        "expected_codes": ["04021099"],
        "category": "reviewed",
    }
    assert by_id["review-req_acc_result"]["expected_codes"] == ["04021001"]
    assert by_id["review-req_mod"]["expected_codes"] == ["04021001"]
    assert by_id["review-req_rej"]["expected_codes"] == ["04021099"]
    assert all(case["category"] == "reviewed" for case in cases)


def test_collect_review_cases_dedupes_against_existing_ids(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    _seed(engine, "req_kept", final_code="04021001")
    _seed(engine, "req_new", final_code="04021099")

    cases = collect_review_cases(
        engine, existing_ids={"ali-001", "review-req_kept"}
    )

    assert [case["id"] for case in cases] == ["review-req_new"]


def test_collect_review_cases_accepts_a_digit_result_code_with_a_8_or_10_digit_check(
    tmp_path: Path,
) -> None:
    engine, _ = _engine(tmp_path)
    _seed(engine, "req_8", result_code="04021001")
    _seed(engine, "req_10", result_code="0402100199")
    _seed(engine, "req_bad", result_code="0402")

    ids = {case["id"]: case["expected_codes"] for case in collect_review_cases(engine)}

    assert ids == {
        "review-req_8": ["04021001"],
        "review-req_10": ["0402100199"],
    }


def test_collect_review_cases_is_empty_without_reviews(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)
    assert collect_review_cases(engine) == []


# --- merge_review_cases -----------------------------------------------------


def test_merge_review_cases_dedupes_and_preserves_existing_golden_cases(tmp_path: Path) -> None:
    golden = tmp_path / "golden_set.json"
    existing = {
        "id": "ali-001",
        "query": "leche en polvo descremada para importar a México",
        "expected_codes": ["04021001"],
        "category": "alimentos",
    }
    golden.write_text(
        json.dumps({"cases": [existing]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    engine, _ = _engine(tmp_path)
    _seed(engine, "req_merge", decision="accepted", final_code="04021099")
    _seed(engine, "req_already", decision="accepted", final_code="04021001")

    cases = collect_review_cases(
        engine, existing_ids={"ali-001", "review-req_already"}
    )
    assert [case["id"] for case in cases] == ["review-req_merge"]
    added = merge_review_cases(
        golden,
        [*cases, {**cases[0], "id": "ali-001"}],
    )

    assert added == 1
    payload = json.loads(golden.read_text(encoding="utf-8"))
    assert payload["cases"][0] == existing
    assert [case["id"] for case in payload["cases"]] == ["ali-001", "review-req_merge"]
    # Idempotent: a second merge adds nothing.
    assert merge_review_cases(golden, cases) == 0


# --- routers pass the query and the result code -----------------------------


def test_classify_router_records_query_text_and_result_code() -> None:
    from tests.conftest import build_settings
    from tests.integration.test_reviews_trace_chunks_api import QUERY as Q
    from tests.integration.test_reviews_trace_chunks_api import build_test_app

    repo = FakeClassificationRepository()
    app, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05), repo=repo)
    client = TestClient(app)

    response = client.post("/v1/classify", json={"query": Q})
    assert response.status_code == 200, response.text
    body = response.json()
    log = {entry["request_id"]: entry for entry in repo.get_request_log()}
    assert body["request_id"] in log
    entry = log[body["request_id"]]
    assert entry["query_text"] == Q
    assert entry["result_code"] == body["result"]["code"]


def test_conversations_router_records_query_text_and_result_code() -> None:
    from tests.conftest import build_settings
    from tests.integration.test_conversations_api import QUERY as Q
    from tests.integration.test_conversations_api import build_test_app

    repo = FakeClassificationRepository()
    app, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05), repo=repo)
    client = TestClient(app)

    conversation_id = client.post("/v1/conversations").json()["id"]
    response = client.post(
        f"/v1/conversations/{conversation_id}/messages", json={"query": Q}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    log = {entry["request_id"]: entry for entry in repo.get_request_log()}
    entry = log[body["answer"]["request_id"]]
    assert entry["query_text"] == Q
    assert entry["result_code"] == body["answer"]["result"]["code"]


def test_abstained_classification_records_a_null_result_code() -> None:
    from tests.conftest import build_settings
    from tests.integration.test_reviews_trace_chunks_api import build_test_app

    repo = FakeClassificationRepository()
    # ABSTENTION_THRESHOLD=1.0 forces an abstained answer with no result.
    app, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=1.0), repo=repo)
    client = TestClient(app)

    response = client.post("/v1/classify", json={"query": "objeto misterioso sin codigo"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "abstained" and body["result"] is None
    entry = {e["request_id"]: e for e in repo.get_request_log()}[body["request_id"]]
    assert entry["query_text"] == "objeto misterioso sin codigo"
    assert entry["result_code"] is None


def test_fake_repository_keeps_the_three_positional_argument_call() -> None:
    repo = FakeClassificationRepository()
    repo.record_request("req_1", "tr_1", "answered")
    repo.record_request("req_2", "tr_2", "answered", query_text=QUERY, result_code="04021001")
    log = {entry["request_id"]: entry for entry in repo.get_request_log()}
    assert log["req_1"] == {
        "request_id": "req_1",
        "trace_id": "tr_1",
        "status": "answered",
        "query_text": None,
        "result_code": None,
    }
    assert log["req_2"]["query_text"] == QUERY
    assert log["req_2"]["result_code"] == "04021001"


def test_fake_repository_add_review_still_works_with_a_recorded_request() -> None:
    repo = FakeClassificationRepository()
    repo.record_request("req_1", "tr_1", "answered", query_text=QUERY, result_code="04021001")
    record = repo.add_review(
        "req_1", ReviewRequest(reviewer="ana", decision="accepted", final_code="04021001")
    )
    assert record.request_id == "req_1" and record.final_code == "04021001"
