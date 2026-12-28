import logging

from app.main import create_app
from app.services.prediction import PredictionService, library_mismatches
from fastapi.testclient import TestClient

from tests.conftest import FakeDatabase, make_settings


def test_health_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"model", "database", "knowledge_base", "llm", "embedding"}
    assert body["checks"]["model"]["status"] == "ok"
    assert body["checks"]["model"]["library_versions_match"] is True
    assert body["checks"]["database"]["status"] == "ok"
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_health_names_the_missing_keys_and_never_fails(client: TestClient) -> None:
    checks = client.get("/health").json()["checks"]
    assert checks["llm"]["status"] == "missing_key"
    assert checks["llm"]["missing_env"] == "DEEPSEEK_API_KEY"
    assert checks["embedding"]["missing_env"] == "DASHSCOPE_API_KEY"
    assert "DEEPSEEK_API_KEY" in checks["llm"]["detail"]


def test_health_never_returns_a_key(service: PredictionService) -> None:
    settings = make_settings(deepseek_api_key="fake-key-one", dashscope_api_key="fake-key-two")
    with TestClient(create_app(settings, prediction=service, database=FakeDatabase())) as c:
        response = c.get("/health")
    assert response.json()["checks"]["llm"]["status"] == "ok"
    assert "fake-key-one" not in response.text and "fake-key-two" not in response.text


def test_health_reports_unknown_provider(service: PredictionService) -> None:
    settings = make_settings(llm_provider="unsupported")
    with TestClient(create_app(settings, prediction=service, database=FakeDatabase())) as c:
        llm = c.get("/health").json()["checks"]["llm"]
    assert llm["status"] == "misconfigured" and "LLM_PROVIDER" in llm["detail"]


def test_health_degraded_without_database(client_no_db: TestClient) -> None:
    body = client_no_db.get("/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"]["status"] == "unavailable"
    assert body["checks"]["model"]["status"] == "ok"


def test_health_reports_library_mismatch(service: PredictionService) -> None:
    recorded = dict(service.predictor.metadata["library_versions"])
    assert library_mismatches(recorded) == []
    recorded["scikit-learn"] = "0.0.1"
    mismatches = library_mismatches(recorded)
    assert [m["package"] for m in mismatches] == ["scikit-learn"]

    drifted = PredictionService(service.predictor)
    drifted.mismatches = mismatches
    with TestClient(create_app(make_settings(), prediction=drifted, database=FakeDatabase())) as c:
        body = c.get("/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["model"]["library_mismatches"][0]["trained_with"] == "0.0.1"


def test_request_id_is_echoed_or_generated(client: TestClient) -> None:
    assert client.get("/health").headers["X-Request-ID"]
    echoed = client.get("/health", headers={"X-Request-ID": "trace-12345678"})
    assert echoed.headers["X-Request-ID"] == "trace-12345678"


def test_unknown_route_uses_the_error_format(client: TestClient) -> None:
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_unexpected_error_keeps_the_request_id_and_is_logged(service: PredictionService) -> None:
    """A 500 carries X-Request-ID, the error format and an access-log line."""
    app = create_app(make_settings(), prediction=service, database=FakeDatabase())

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    access = logging.getLogger("vaxreach.access")  # does not propagate to the root logger
    access.addHandler(handler)
    level = access.level
    access.setLevel(logging.INFO)  # the test settings silence the "vaxreach" loggers
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            response = c.get("/boom", headers={"X-Request-ID": "trace-boom-0001"})
    finally:
        access.removeHandler(handler)
        access.setLevel(level)
    caplog_records = records
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "trace-boom-0001"
    body = response.json()
    assert body["error"]["code"] == "internal_error" and body["request_id"] == "trace-boom-0001"
    assert "kaboom" not in response.text
    assert any("/boom -> 500" in r.getMessage() for r in caplog_records)


def test_cors_allows_the_configured_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    other = client.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers
