"""Knowledge-base service and endpoints: background loading, provider changes, /qa,
/kb/search, /kb/documents and /health capabilities. In-memory store, fake models."""

from __future__ import annotations

import time
from typing import Any

import pytest
from app.main import create_app
from app.rag.artifact import load_artifact
from app.rag.qa import SENTINEL
from app.services.knowledge import KnowledgeBaseService
from app.services.prediction import PredictionService
from fastapi.testclient import TestClient

from tests.conftest import FakeDatabase, make_settings, wait_for_knowledge
from tests.fakes_kb import (
    FakeChatGenerator,
    FakeDocumentEmbedder,
    FakeKnowledgeStore,
    FakeTextEmbedder,
)

ARTIFACT = load_artifact()
KEYS = {"deepseek_api_key": "test-llm-key", "dashscope_api_key": "test-embedding-key"}
SAMPLE = {"opinion_seas_vacc_effective": 2, "opinion_seas_risk": 2, "age_group": "65+ Years"}


def make_client(
    service: PredictionService,
    *,
    settings: Any = None,
    db: FakeDatabase | None = None,
    reply: Any = "Flu vaccines cannot give you flu [1].",
    query_vector: list[float] | None = None,  # default: a real passage vector (relevant hit)
    document_embedder: FakeDocumentEmbedder | None = None,
    **kb_options: Any,
) -> TestClient:
    settings = settings or make_settings(**KEYS)
    db = db or FakeDatabase()
    llm = FakeChatGenerator(reply)
    knowledge = KnowledgeBaseService(
        settings,
        db.knowledge_store(),
        text_embedder_factory=lambda s: FakeTextEmbedder(
            query_vector or chunk_vector(ARTIFACT.chunks[0]["chunk_id"])
        ),
        document_embedder_factory=lambda s: document_embedder or FakeDocumentEmbedder(),
        generator_factory=lambda s: llm,
        retry_seconds=kb_options.pop("retry_seconds", 0.05),
        recheck_seconds=kb_options.pop("recheck_seconds", 0.05),
        **kb_options,
    )
    client = TestClient(create_app(settings, prediction=service, database=db, knowledge=knowledge))
    client.llm = llm  # type: ignore[attr-defined]
    return client


def chunk_vector(chunk_id: str) -> list[float]:
    index = next(i for i, c in enumerate(ARTIFACT.chunks) if c["chunk_id"] == chunk_id)
    return [float(x) for x in ARTIFACT.embeddings[index]]


# --- background loading and /health ------------------------------------------------------


def test_knowledge_base_loads_from_the_packaged_build(client: TestClient, db: FakeDatabase) -> None:
    body = client.get("/health").json()
    kb = body["checks"]["knowledge_base"]
    assert kb["status"] == "ready"
    assert kb["chunks"] == len(ARTIFACT.chunks) == len(db.kb_store.docs)
    assert kb["documents"] == len(ARTIFACT.documents)
    assert kb["embedding"] == ARTIFACT.signature and kb["build_id"] == ARTIFACT.build_id
    assert db.kb_store.registry == ARTIFACT.documents
    # No key at all: keyword search only, and that does not make the service degraded.
    assert kb["search_methods"] == ["keyword"]
    assert body["status"] == "ok"


def test_capabilities_without_keys(client: TestClient) -> None:
    caps = client.get("/health").json()["capabilities"]
    assert caps["prediction"] == {"available": True, "reason": None, "method": None}
    assert caps["knowledge_search"]["available"] is True
    assert caps["knowledge_search"]["method"] == "keyword"
    assert "DASHSCOPE_API_KEY" in caps["knowledge_search"]["reason"]
    assert caps["qa"]["available"] is False and "DEEPSEEK_API_KEY" in caps["qa"]["reason"]
    assert caps["agent"]["available"] is False


def test_capabilities_with_keys(service: PredictionService) -> None:
    with make_client(service) as c:
        wait_for_knowledge(c)
        body = c.get("/health").json()
    assert body["checks"]["knowledge_base"]["search_methods"] == ["vector", "hybrid", "keyword"]
    caps = body["capabilities"]
    assert caps["knowledge_search"] == {"available": True, "reason": None, "method": "vector"}
    assert caps["qa"] == {"available": True, "reason": None, "method": None}


def test_startup_does_not_wait_for_the_database(service: PredictionService) -> None:
    db = FakeDatabase()
    db.kb_store.available = False
    with make_client(service, db=db) as c:
        wait_for_knowledge(c, ("waiting_for_database",))
        health = c.get("/health").json()
        assert health["checks"]["knowledge_base"]["status"] == "waiting_for_database"
        assert health["status"] == "degraded"
        assert health["capabilities"]["knowledge_search"]["available"] is False
        # Predictions are served while the knowledge base is unavailable.
        assert c.post("/api/v1/predict", json=SAMPLE).status_code == 200
        response = c.post("/api/v1/qa", json={"question": "Can the flu shot give me flu?"})
        assert response.status_code == 503
        error = response.json()["error"]
        assert error["code"] == "knowledge_base_unavailable"
        assert error["details"][0]["input"] == "waiting_for_database"
        # The database arrives late: the knowledge base is loaded without a restart.
        db.kb_store.available = True
        wait_for_knowledge(c)
        assert c.get("/health").json()["status"] == "ok"


def test_database_lost_while_serving_is_noticed_at_once(service: PredictionService) -> None:
    db = FakeDatabase()
    with make_client(service, db=db, recheck_seconds=60) as c:  # no periodic check soon
        wait_for_knowledge(c)
        db.kb_store.available = False
        response = c.post("/api/v1/kb/search", json={"question": "flu shot side effects"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "knowledge_base_unavailable"
        health = c.get("/health").json()
        assert health["checks"]["knowledge_base"]["status"] == "waiting_for_database"
        assert c.post("/api/v1/predict", json=SAMPLE).status_code == 200


def test_no_database_configured(client_no_db: TestClient) -> None:
    kb = client_no_db.get("/health").json()["checks"]["knowledge_base"]
    assert kb["status"] == "waiting_for_database" and kb["detail"] == "no database configured"
    documents = client_no_db.get("/api/v1/kb/documents")
    assert documents.status_code == 200 and documents.json()["count"] == len(ARTIFACT.documents)
    search = client_no_db.post("/api/v1/kb/search", json={"question": "flu shot side effects"})
    assert search.status_code == 503
    assert search.json()["error"]["code"] == "knowledge_base_unavailable"


def test_current_data_is_not_loaded_again(service: PredictionService) -> None:
    db = FakeDatabase()
    with make_client(service, db=db) as c:
        wait_for_knowledge(c)
    assert db.kb_store.loads == 1
    with make_client(service, db=db) as c:  # restart against the same database
        wait_for_knowledge(c)
    assert db.kb_store.loads == 1


def test_lost_or_interrupted_data_is_reloaded(service: PredictionService) -> None:
    db = FakeDatabase()
    with make_client(service, db=db) as c:
        wait_for_knowledge(c)
        db.kb_store.drop()  # e.g. the database volume was removed while running
        deadline = time.monotonic() + 10
        while db.kb_store.loads < 2:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        wait_for_knowledge(c)
    # A load that stopped half-way is marked incomplete and redone at the next start.
    db.kb_store.meta = {"complete": False}
    with make_client(service, db=db) as c:
        wait_for_knowledge(c)
    assert db.kb_store.loads == 3 and len(db.kb_store.docs) == len(ARTIFACT.chunks)


# --- embedding provider changes -----------------------------------------------------------


def test_changed_provider_without_key_keeps_keyword_search(service: PredictionService) -> None:
    settings = make_settings(embedding_provider="openai", deepseek_api_key="test-llm-key")
    with make_client(service, settings=settings) as c:
        wait_for_knowledge(c, ("rebuild_required",))
        body = c.get("/health").json()
        kb = body["checks"]["knowledge_base"]
        assert kb["missing_env"] == "OPENAI_API_KEY"
        assert kb["embedding"] == ARTIFACT.signature  # the packaged vectors were loaded
        assert kb["required_embedding"]["provider"] == "openai"
        assert body["status"] == "ok"  # a missing key is not a degraded service
        assert body["capabilities"]["knowledge_search"]["method"] == "keyword"
        result = c.post("/api/v1/kb/search", json={"question": "flu shot side effects"}).json()
        assert result["method"] == "keyword" and result["passages"]
        vector = c.post("/api/v1/kb/search", json={"question": "side effects", "method": "vector"})
        assert vector.status_code == 503
        assert vector.json()["error"]["details"][0]["field"] == "OPENAI_API_KEY"


def test_changed_provider_with_key_recomputes_the_vectors(service: PredictionService) -> None:
    settings = make_settings(embedding_provider="openai", openai_api_key="test-openai-key")
    db = FakeDatabase()
    seen: list[dict[str, Any]] = []
    embedder = FakeDocumentEmbedder()
    with make_client(service, settings=settings, db=db, document_embedder=embedder) as c:
        original_run = embedder.run

        def observing_run(documents):  # noqa: ANN001, ANN202
            seen.append(c.app.state.knowledge.status())
            return original_run(documents=documents)

        embedder.run = observing_run  # type: ignore[method-assign]
        wait_for_knowledge(c)
        kb = c.get("/health").json()["checks"]["knowledge_base"]
    assert embedder.embedded == len(ARTIFACT.chunks)
    assert seen and seen[0]["status"] == "rebuilding" and seen[0]["phase"] == "embedding"
    assert seen[-1]["progress"]["total"] == len(ARTIFACT.chunks)
    assert seen[0]["from_embedding"] == ARTIFACT.signature
    assert kb["embedding"]["provider"] == "openai" and kb["chunks"] == len(ARTIFACT.chunks)
    # The recomputed vectors are kept: a restart does not embed again.
    again = FakeDocumentEmbedder()
    with make_client(service, settings=settings, db=db, document_embedder=again) as c:
        wait_for_knowledge(c)
    assert again.embedded == 0
    # Switching back to the packaged provider reloads the packaged vectors.
    with make_client(service, db=db) as c:
        wait_for_knowledge(c)
        assert c.get("/health").json()["checks"]["knowledge_base"]["embedding"] == (
            ARTIFACT.signature
        )


# --- /qa -----------------------------------------------------------------------------


def test_qa_without_llm_key_names_the_variable(client: TestClient) -> None:
    response = client.post("/api/v1/qa", json={"question": "Can the flu shot give me flu?"})
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "provider_not_configured"
    assert error["details"][0]["field"] == "DEEPSEEK_API_KEY"
    assert "DEEPSEEK_API_KEY" in error["message"]


def test_qa_answers_with_citations_that_point_to_real_passages(
    service: PredictionService,
) -> None:
    target = "cdc-flu-misconceptions#000"
    with make_client(service, query_vector=chunk_vector(target)) as c:
        wait_for_knowledge(c)
        response = c.post("/api/v1/qa", json={"question": "Can the flu shot give you the flu?"})
        prompt = c.llm.prompts[0]
    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] and not body["abstained"]
    assert body["answer"] == "Flu vaccines cannot give you flu [1]."
    assert body["retrieval"] == {"method": "vector", "top_k": 5, "passages": 5}
    citation = body["citations"][0]
    stored = {c["chunk_id"]: c for c in ARTIFACT.chunks}
    assert citation["chunk_id"] in stored
    assert citation["doc_id"] == stored[citation["chunk_id"]]["doc_id"]
    assert citation["url"].startswith("https://")
    assert stored[target]["text"][:200] in prompt  # the passage was given to the model


def test_qa_drops_invented_citation_numbers(service: PredictionService) -> None:
    with make_client(service, reply="Real [1]. Invented [12].") as c:
        wait_for_knowledge(c)
        body = c.post("/api/v1/qa", json={"question": "flu vaccine safety"}).json()
    assert body["grounded"] is False and "[12]" not in body["answer"]
    assert [x["n"] for x in body["citations"]] == [1]


def test_qa_abstains_instead_of_inventing(service: PredictionService) -> None:
    with make_client(service, reply=SENTINEL) as c:
        wait_for_knowledge(c)
        body = c.post("/api/v1/qa", json={"question": "What is the oseltamivir dose?"}).json()
    assert body["abstained"] is True and body["abstain_reason"] == "model_abstained"
    assert body["citations"] == [] and "does not contain enough information" in body["answer"]


def test_qa_with_llm_key_only_uses_keyword_retrieval(service: PredictionService) -> None:
    settings = make_settings(deepseek_api_key="test-llm-key")
    with make_client(service, settings=settings) as c:
        wait_for_knowledge(c)
        body = c.post("/api/v1/qa", json={"question": "flu shot side effects soreness"}).json()
    assert body["retrieval"]["method"] == "keyword" and not body["abstained"]


def test_qa_provider_error_is_a_502(service: PredictionService) -> None:
    def fail(_: str) -> str:
        raise ConnectionError("provider down")

    with make_client(service, reply=fail) as c:
        wait_for_knowledge(c)
        response = c.post("/api/v1/qa", json={"question": "flu vaccine safety"})
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "provider_error"


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "flu", "filters": {"barrier_codes": ["bogus"]}},
        {"question": "flu", "filters": {"categories": ["recipes"]}},
        {"question": "flu", "filters": {"doc_id": ["x"]}},
        {"question": "flu", "top_k": 50},
        {"question": "", "top_k": 5},
        {"question": "flu", "temperature": 1},
    ],
)
def test_qa_rejects_invalid_requests(client: TestClient, payload: dict) -> None:
    response = client.post("/api/v1/qa", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# --- /kb/search and /kb/documents -------------------------------------------------------------


def test_search_works_without_any_key_and_never_calls_the_llm(client: TestClient) -> None:
    response = client.post(
        "/api/v1/kb/search", json={"question": "Can the flu shot give you the flu?", "top_k": 3}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "keyword" and len(body["passages"]) == 3
    first = body["passages"][0]
    assert first["rank"] == 1 and first["found_by"] == ["keyword"] and first["score"] is None
    assert {"doc_id", "title", "publisher", "url", "chunk_id", "text", "category"} <= set(first)


def test_vector_search_returns_the_semantic_match(service: PredictionService) -> None:
    target = "cpstf-client-reminders#000"
    with make_client(service, query_vector=chunk_vector(target)) as c:
        wait_for_knowledge(c)
        body = c.post(
            "/api/v1/kb/search", json={"question": "what helps people remember", "method": "vector"}
        ).json()
        assert c.llm.prompts == []
    assert body["method"] == "vector"
    assert body["passages"][0]["chunk_id"] == target
    assert body["passages"][0]["score"] == pytest.approx(1.0, abs=1e-4)


def test_search_filters(client: TestClient) -> None:
    documents = {d["doc_id"]: d for d in client.get("/api/v1/kb/documents").json()["documents"]}
    payload = {
        "question": "vaccine cost insurance free",
        "filters": {"barrier_codes": ["access_barrier"]},
    }
    tagged = client.post("/api/v1/kb/search", json=payload).json()["passages"]
    assert tagged and all(
        "access_barrier" in documents[p["doc_id"]]["barrier_codes"] for p in tagged
    )
    category = client.post(
        "/api/v1/kb/search",
        json={"question": "vaccination rates", "filters": {"categories": ["interventions"]}},
    ).json()["passages"]
    assert category and all(p["category"] == "interventions" for p in category)


def test_documents_endpoint(client: TestClient) -> None:
    body = client.get("/api/v1/kb/documents").json()
    assert body["count"] == len(ARTIFACT.documents)
    assert set(body["categories"]) == {"vaccine_facts", "communication", "interventions"}
    assert body["knowledge_base"]["status"] == "ready"
    doc = body["documents"][0]
    assert doc["license"] and doc["url"].startswith("https://") and doc["chunks"] > 0


def test_openapi_documents_the_knowledge_endpoints(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    for path in ("/api/v1/qa", "/api/v1/kb/search", "/api/v1/kb/documents"):
        assert path in spec["paths"]
    qa = spec["paths"]["/api/v1/qa"]["post"]
    assert {"200", "422", "502", "503"} <= set(qa["responses"])
    assert "example" in spec["components"]["schemas"]["QARequest"]


def test_knowledge_store_is_isolated_per_fake_database() -> None:
    assert FakeDatabase().knowledge_store() is not FakeDatabase().knowledge_store()
    assert isinstance(FakeDatabase().knowledge_store(), FakeKnowledgeStore)


# --- concurrency -------------------------------------------------------------------------


def test_concurrent_searches_and_answers_do_not_wait_for_each_other(
    service: PredictionService,
) -> None:
    """Each request borrows its own pipeline, so none queues behind another one that is
    only waiting for the provider, and the pipelines are reused afterwards.

    The test counts how many provider calls are in progress at the same time instead of
    timing the requests: each fake call waits until four calls are in progress (at most
    5 s). Serialised requests would never get beyond one."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from haystack import component

    class InFlight:
        def __init__(self) -> None:
            self.lock = threading.Lock()
            self.now = 0
            self.most = 0
            self.all_in = threading.Event()

        def __enter__(self) -> None:
            with self.lock:
                self.now += 1
                self.most = max(self.most, self.now)
                if self.now >= 4:
                    self.all_in.set()
            self.all_in.wait(timeout=5)

        def __exit__(self, *exc: object) -> None:
            with self.lock:
                self.now -= 1

        def reset(self) -> None:
            self.now, self.most = 0, 0
            self.all_in.clear()

    embedding_calls, generation_calls = InFlight(), InFlight()

    @component
    class SlowEmbedder(FakeTextEmbedder):
        @component.output_types(embedding=list[float])
        def run(self, text: str) -> dict[str, list[float]]:
            with embedding_calls:
                return {"embedding": chunk_vector(ARTIFACT.chunks[0]["chunk_id"])}

    @component
    class SlowGenerator(FakeChatGenerator):
        @component.output_types(replies=list)
        def run(self, messages: list) -> dict[str, list]:
            with generation_calls:
                # @component rebuilds the class: zero-argument super() does not work here.
                return FakeChatGenerator.run(self, messages)

    settings = make_settings(**KEYS)
    db = FakeDatabase()
    knowledge = KnowledgeBaseService(
        settings,
        db.knowledge_store(),
        text_embedder_factory=lambda s: SlowEmbedder(),
        document_embedder_factory=lambda s: FakeDocumentEmbedder(),
        generator_factory=lambda s: SlowGenerator(),
        retry_seconds=0.05,
        recheck_seconds=0.05,
    )
    with TestClient(
        create_app(settings, prediction=service, database=db, knowledge=knowledge)
    ) as c:
        wait_for_knowledge(c)
        for path, counter in (
            ("/api/v1/kb/search", embedding_calls),
            ("/api/v1/qa", generation_calls),
        ):
            embedding_calls.reset()
            generation_calls.reset()
            with ThreadPoolExecutor(4) as pool:
                codes = list(
                    pool.map(
                        lambda i, p=path: (
                            c.post(p, json={"question": f"flu shot safety {i}"}).status_code
                        ),
                        range(4),
                    )
                )
            assert codes == [200] * 4, path
            assert counter.most == 4, (path, counter.most)  # all four were in progress at once
        embedding_calls.all_in.set()  # later single calls must not wait
        built = knowledge._retrievers.created
        c.post("/api/v1/kb/search", json={"question": "again"})
        assert knowledge._retrievers.created == built  # an idle pipeline was reused
    assert 2 <= built <= 4


def test_qa_and_search_beyond_their_concurrency_cap_get_429(service: PredictionService) -> None:
    """One more /qa (or /kb/search) than the cap gets 429 at once, with Retry-After."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from haystack import component

    release = threading.Event()

    @component
    class HeldGenerator(FakeChatGenerator):
        @component.output_types(replies=list)
        def run(self, messages: list) -> dict[str, list]:
            release.wait(timeout=5)
            return FakeChatGenerator.run(self, messages)

    settings = make_settings(**KEYS, qa_max_concurrency=1)
    db = FakeDatabase()
    knowledge = KnowledgeBaseService(
        settings,
        db.knowledge_store(),
        text_embedder_factory=lambda s: FakeTextEmbedder(
            vector=chunk_vector(ARTIFACT.chunks[0]["chunk_id"])
        ),
        document_embedder_factory=lambda s: FakeDocumentEmbedder(),
        generator_factory=lambda s: HeldGenerator(),
        retry_seconds=0.05,
        recheck_seconds=0.05,
    )
    with TestClient(
        create_app(settings, prediction=service, database=db, knowledge=knowledge)
    ) as c:
        wait_for_knowledge(c)
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(c.post, "/api/v1/qa", json={"question": "flu shot safety"})
            app_state = c.app.state
            for _ in range(500):  # until the first request holds the slot
                if getattr(app_state, "qa_slots", None) and app_state.qa_slots.in_use:
                    break
                threading.Event().wait(0.01)
            busy = c.post("/api/v1/qa", json={"question": "flu shot safety again"})
            release.set()
            assert first.result().status_code == 200
        assert busy.status_code == 429
        assert busy.json()["error"]["code"] == "qa_busy"
        assert busy.headers["Retry-After"] == "5"
        assert app_state.qa_slots.in_use == 0  # released after the request
        assert c.post("/api/v1/qa", json={"question": "and again"}).status_code == 200
