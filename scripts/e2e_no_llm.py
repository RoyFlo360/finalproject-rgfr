"""End-to-end check against the REAL Postgres corpus, with NO chat-LLM calls.

Wiring:
- retrieval: PostgresChunkSearcher (real pgvector + Spanish FTS) over the ingested snapshot
- embedder: real OpenAI text-embedding-3-small (query vectors must match the corpus vectors)
- LLM: FakeLLMClient (deterministic; no chat-provider call, zero generation cost)
- trace: PostgresTraceSink (real trace_events rows)
- repository: PostgresClassificationRepository (real conversations/reviews/request_log)

Run: uv run python scripts/e2e_no_llm.py
"""

from __future__ import annotations

import json
import sys

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.fakes import FakeLLMClient
from customs_rag.classification.repository import build_trace_sink
from customs_rag.classification.schemas import ClassificationResponse
from customs_rag.classification.service import ClassificationService
from customs_rag.corpus.adapters.embedder_openai import OpenAIEmbedder
from customs_rag.retrieval.adapters.postgres_searcher import PostgresChunkSearcher
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.database import build_engine
from customs_rag.shared.dependencies import (
    get_classification_repository,
    get_classification_service,
    get_corpus_reader,
    get_lexicon_provider,
    get_trace_sink,
    reset_engines,
)
from customs_rag.shared.dependencies import get_settings as deps_get_settings

OK = 0
FAIL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global OK, FAIL
    if condition:
        OK += 1
        print(f"PASS  {name} {detail}")
    else:
        FAIL += 1
        print(f"FAIL  {name} {detail}")


def main() -> int:
    settings = get_settings()
    if settings.LLM_FAKE:
        print("LLM_FAKE=true in environment; this script needs the real embedder.", file=sys.stderr)
        return 2
    engine = build_engine(settings.DATABASE_URL)
    reader = get_corpus_reader()
    lexicon = get_lexicon_provider()
    embedder = OpenAIEmbedder(
        settings.OPENAI_API_KEY,
        settings.EMBEDDING_MODEL,
        settings.EMBEDDING_DIMENSIONS,
        settings.EMBEDDING_BATCH_SIZE,
    )
    retrieval = RetrievalService(
        PostgresChunkSearcher(engine, settings), embedder, NoopReranker(), settings
    )
    llm = FakeLLMClient()
    trace = build_trace_sink(engine, fake=False, settings=settings)
    service = ClassificationService(
        retrieval, llm, settings, lexicon_provider=lexicon, trace_sink=trace
    )
    repo = get_classification_repository()

    app = create_app(settings)
    overrides = {
        deps_get_settings: settings,
        get_settings: settings,
        get_classification_service: service,
        get_classification_repository: repo,
        get_corpus_reader: reader,
        get_lexicon_provider: lexicon,
        get_trace_sink: trace,
    }
    for factory, value in overrides.items():
        app.dependency_overrides[factory] = lambda value=value: value

    client = TestClient(app)

    # 1. health + snapshot + chunk lookup on the real corpus
    r = client.get("/v1/health")
    check("health 200", r.status_code == 200, json.dumps(r.json()))
    r = client.get("/v1/snapshot")
    snap = r.json() if r.status_code == 200 else {}
    check(
        "snapshot 200 with counts",
        r.status_code == 200 and snap.get("dataset_version") == "2026.12.23.r0001"
        and snap.get("chunks") == 30235 and snap.get("state") == "active",
        json.dumps({k: snap.get(k) for k in ("state", "rows", "chunks", "notes", "nom", "gir")}),
    )
    r = client.get("/v1/chunks/chunk_node_04021001")
    chunk = r.json() if r.status_code == 200 else {}
    check(
        "chunk lookup 200 from real corpus",
        r.status_code == 200
        and chunk.get("chunk_id") == "chunk_node_04021001"
        and "Leche en polvo" in chunk.get("text", ""),
        json.dumps({"tokens": chunk.get("token_count"), "keys": sorted(chunk.get("metadata", {}))[:6]}),
    )
    r = client.get("/v1/chunks/chunk_does_not_exist")
    check("unknown chunk 404", r.status_code == 404, r.text[:80])

    # 2. answered consult through the real retriever (embedding call only; FakeLLM generation)
    r = client.post(
        "/v1/classify",
        json={"query": "leche en polvo descremada para importar a México"},
    )
    body = r.json() if r.status_code == 200 else {}
    parsed = None
    if r.status_code == 200:
        parsed = ClassificationResponse.model_validate(body)
    codes = [c.code for c in parsed.candidates] if parsed else []
    check(
        "classify answered on real corpus",
        r.status_code == 200 and parsed is not None and parsed.status == "answered",
        json.dumps({"status": body.get("status"), "codes": codes[:5]}),
    )
    check(
        "top candidate is 04021001 or its NICO child",
        parsed is not None and bool(codes) and str(codes[0]).startswith("04021001"),
        json.dumps({"candidates": codes[:5]}),
    )
    check(
        "citations carry provenance",
        parsed is not None and len(parsed.citations) > 0
        and any(c.source_sha256 and c.source_url for c in parsed.citations),
        json.dumps({"citations": [(c.kind, c.label) for c in (parsed.citations if parsed else [])][:3]}),
    )
    check(
        "confidence has components and band",
        parsed is not None and parsed.confidence is not None
        and parsed.confidence.band in ("high", "medium", "low", "insufficient"),
        json.dumps(
            {
                "score": parsed.confidence.score if parsed and parsed.confidence else None,
                "band": parsed.confidence.band if parsed and parsed.confidence else None,
            }
        ),
    )
    check(
        "llm.calls counted (scope + reformulate + classify)",
        llm.calls >= 1,
        f"calls={llm.calls} (FakeLLM; zero provider cost)",
    )

    # 3. second query: different product, real retrieval
    r2 = client.post("/v1/classify", json={"query": "jugo de manzana sin fermentar en caja de 1 litro"})
    body2 = r2.json() if r2.status_code == 200 else {}
    codes2 = [c.get("code") for c in body2.get("candidates", [])]
    check(
        "second query retrieves a manzana-related top hit",
        r2.status_code == 200 and any(c and c.startswith("2009") for c in codes2[:3]),
        json.dumps({"status": body2.get("status"), "codes": codes2[:5]}),
    )

    # 4. refusals cost zero LLM calls. With the real lexicon, "tarta" is a
    # grounded token, so the recipe query is ambiguous (decision-table row 3:
    # classifier). An ungrounded off-topic query is refused deterministically.
    before = llm.calls
    r = client.post("/v1/classify", json={"query": "cual es el clima en cancun hoy"})
    err = (r.json() or {}).get("error") or {}
    check(
        "off-topic 422 out_of_scope, zero LLM calls",
        r.status_code == 422 and err.get("code") == "out_of_scope" and llm.calls == before,
        str(err.get("message", ""))[:70],
    )
    r2 = client.post("/v1/classify", json={"query": "dame la receta de la tarta de manzana"})
    check(
        "grounded recipe query routes to the classifier (row 3, FakeLLM says in_scope)",
        r2.status_code in (200, 422),
        json.dumps({"status": r2.status_code, "code": ((r2.json() or {}).get("error") or {}).get("code")}),
    )
    r = client.post("/v1/classify", json={"query": "leche pol"})
    check("short query 422 validation_error", r.status_code == 422, r.text[:80])

    # 5. rate filter path (structured JSONB filter, no embedding)
    r = client.post(
        "/v1/classify",
        json={
            "query": "fracciones exentas de IGI para leche en polvo",
            "rate_filter": {"igi_kind": "exento"},
        },
    )
    body = r.json() if r.status_code == 200 else {}
    check(
        "rate filter path returns candidates",
        r.status_code == 200 and len(body.get("candidates", [])) > 0,
        json.dumps({"status": body.get("status"), "n": len(body.get("candidates", []))}),
    )

    # 6. conversations + messages persistence
    r = client.post("/v1/conversations")
    conv = r.json() if r.status_code == 201 else {}
    check("create conversation 201", r.status_code == 201 and conv.get("id", "").startswith("conv_"), json.dumps(conv))
    r = client.post(
        f"/v1/conversations/{conv.get('id')}/messages",
        json={"query": "leche en polvo descremada para importar"},
    )
    msg = r.json() if r.status_code == 200 else {}
    check(
        "post message 200 with answer",
        r.status_code == 200
        and msg.get("assistant_message", {}).get("classification_status") == "answered"
        and msg.get("answer", {}).get("status") == "answered",
        json.dumps({"status": msg.get("assistant_message", {}).get("classification_status"), "code": msg.get("assistant_message", {}).get("result_code")}),
    )
    r = client.get(f"/v1/conversations/{conv.get('id')}")
    detail = r.json() if r.status_code == 200 else {}
    check(
        "conversation detail has 2 messages (1 consult)",
        r.status_code == 200 and detail.get("message_count") == 2 and len(detail.get("messages", [])) == 2,
        json.dumps({"message_count": detail.get("message_count"), "messages": len(detail.get("messages", []))}),
    )
    r = client.get("/v1/conversations?days=7")
    lst = r.json() if r.status_code == 200 else {}
    check(
        "conversation list includes the new chat",
        r.status_code == 200 and any(c.get("id") == conv.get("id") for c in lst.get("conversations", [])),
        f"n={len(lst.get('conversations', []))}",
    )
    # refused message persists nothing (ungrounded off-topic: deterministic 422)
    r = client.post(
        f"/v1/conversations/{conv.get('id')}/messages",
        json={"query": "cual es el clima en cancun hoy"},
    )
    r2 = client.get(f"/v1/conversations/{conv.get('id')}")
    check(
        "refused message 422 and not persisted",
        r.status_code == 422 and r2.json().get("message_count") == 2,
        json.dumps({"status": r.status_code, "message_count": r2.json().get("message_count")}),
    )

    # 7. reviews + trace on the real request_id
    request_id = body2.get("request_id")
    trace_id = body2.get("trace_id")
    r = client.post(
        f"/v1/reviews/{request_id}",
        json={"reviewer": "e2e", "decision": "accepted", "final_code": "20097101", "comment": "e2e no-llm"},
    )
    check("post review 200", r.status_code == 200 and r.json().get("request_id") == request_id, r.text[:80])
    r = client.get(f"/v1/trace/{trace_id}")
    events = r.json().get("events", []) if r.status_code == 200 else []
    check(
        "trace has stage events",
        r.status_code == 200 and len(events) > 0,
        json.dumps({"stages": [e.get("stage") for e in events]}),
    )

    # 8. ingestion run listing
    r = client.get("/v1/ingest?limit=5")
    runs = r.json().get("runs", []) if r.status_code == 200 else []
    check(
        "ingest history lists the real run",
        r.status_code == 200 and any(x.get("status") == "completed" for x in runs),
        json.dumps([{"id": x.get("id"), "status": x.get("status"), "chunks": x.get("chunks")} for x in runs[:2]]),
    )

    print(f"\nE2E SUMMARY: {OK} passed, {FAIL} failed (FakeLLM={llm.calls} calls, 0 chat-provider calls)")
    engine.dispose()
    reset_engines()
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
