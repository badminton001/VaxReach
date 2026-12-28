"""The prediction API: contract, validation, degraded modes."""

from __future__ import annotations

import numpy as np
import pytest
from app.db.mongo import MongoDatabase
from app.main import create_app
from app.services.prediction import (
    LOW_COMPLETENESS_BELOW,
    WARNING_MESSAGES,
    PredictionService,
    example_answers,
)
from fastapi.testclient import TestClient

from ml.barriers import barrier_codes
from ml.data import load_split
from ml.explain import form_order
from ml.features import KEY_QUESTIONS, ONLINE_FEATURES
from ml.inference import Predictor
from ml.missingness import answered_in_order_bias, completeness_threshold
from tests.conftest import FakeDatabase, make_settings

URL = "/api/v1/predict"

# One legal answer for every question: a completely filled questionnaire.
FULL = {
    **{f: 0 for f in ONLINE_FEATURES if f.startswith("behavioral_")},
    "doctor_recc_seasonal": 1,
    "chronic_med_condition": 1,
    "child_under_6_months": 0,
    "health_worker": 0,
    "health_insurance": 1,
    "opinion_seas_vacc_effective": 5,
    "opinion_seas_risk": 4,
    "opinion_seas_sick_from_vacc": 1,
    "household_adults": 1,
    "household_children": 0,
    "age_group": "65+ Years",
    "education": "College Graduate",
    "income_poverty": "> $75,000",
    "race": "White",
    "sex": "Female",
    "marital_status": "Married",
    "rent_or_own": "Own",
    "employment_status": "Not in Labor Force",
    "census_msa": "MSA, Not Principle  City",
}


# --- normal input ------------------------------------------------------------------


def test_predict_matches_the_model(client: TestClient, service: PredictionService) -> None:
    """The API returns exactly what ml.inference.Predictor (and the notebook) returns."""
    response = client.post(URL, json=example_answers())
    assert response.status_code == 200
    body = response.json()
    direct = service.predictor.predict_one(example_answers())
    for key, value in direct.items():
        assert body[key] == value, key
    assert body["probability"] == 0.1086
    assert body["label"] == "unlikely_to_vaccinate" and body["risk_tier"] == "high_priority"
    assert body["threshold"] == service.predictor.metadata["decision"]["threshold"]
    assert set(body["barriers"]) <= set(barrier_codes())
    assert [d["code"] for d in body["barrier_details"]] == body["barriers"]
    assert (
        body["barrier_details"][0]["value"]
        == example_answers()[body["barrier_details"][0]["question"]]
    )
    assert body["persona"]["name"]
    assert body["input_completeness"] == pytest.approx(14 / 26, abs=1e-4)
    assert body["warnings"] == ["low_completeness"]


def test_full_questionnaire_has_no_warnings(client: TestClient) -> None:
    assert set(FULL) == set(ONLINE_FEATURES)
    body = client.post(URL, json=FULL).json()
    assert body["input_completeness"] == 1.0
    assert body["warnings"] == []
    assert body["label"] == "likely_to_vaccinate" and body["risk_tier"] == "low_priority"
    assert body["barriers"] == ["needs_reminder"]  # fallback: nothing specific stands out
    assert body["barrier_details"][0]["question"] is None


def test_prediction_is_stored_and_can_be_read_back(client: TestClient, db: FakeDatabase) -> None:
    body = client.post(URL, json=example_answers()).json()
    pid = body["prediction_id"]
    assert pid.startswith("pred_") and pid in db.predictions
    stored = db.predictions[pid]
    assert stored["answers"] == example_answers()
    assert stored["probability"] == body["probability"]
    assert stored["request_id"]

    record = client.get(f"/api/v1/predictions/{pid}").json()
    assert record["id"] == pid and record["result"] == body
    listed = client.get("/api/v1/predictions", params={"limit": 5}).json()
    assert [r["id"] for r in listed] == [pid]
    assert client.get("/api/v1/predictions/pred_missing").status_code == 404
    assert client.get("/api/v1/predictions", params={"limit": 0}).status_code == 422


def test_null_means_not_answered(client: TestClient) -> None:
    with_null = client.post(URL, json={"opinion_seas_risk": 2, "age_group": None}).json()
    without = client.post(URL, json={"opinion_seas_risk": 2}).json()
    assert with_null["probability"] == without["probability"]
    assert with_null["input_completeness"] == pytest.approx(1 / 26, abs=1e-4)


# --- sparse input ------------------------------------------------------------------


def test_empty_questionnaire_is_rejected(client: TestClient, db: FakeDatabase) -> None:
    for payload in ({}, {"age_group": None, "opinion_seas_risk": None}):
        response = client.post(URL, json=payload)
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "empty_questionnaire"
        assert "opinion_seas_vacc_effective" in error["message"]
    assert db.predictions == {}


def test_questionnaire_without_an_actionable_answer_is_rejected(client: TestClient) -> None:
    response = client.post(URL, json={"age_group": "65+ Years", "sex": "Male", "race": "White"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "questionnaire_too_sparse"
    assert {d["field"] for d in error["details"]} == {
        "opinion_seas_vacc_effective",
        "opinion_seas_risk",
        "opinion_seas_sick_from_vacc",
        "doctor_recc_seasonal",
        "health_insurance",
    }


def test_few_answers_give_a_warning(client: TestClient) -> None:
    body = client.post(URL, json={"opinion_seas_risk": 1, "opinion_seas_vacc_effective": 2}).json()
    assert 0 <= body["probability"] <= 1
    assert "low_completeness" in body["warnings"]
    assert body["persona"] is not None  # two opinion answers are enough for a persona


def test_low_completeness_boundary(client: TestClient) -> None:
    keys = list(FULL)
    below = {k: FULL[k] for k in keys[-(LOW_COMPLETENESS_BELOW - 1) :]}
    at = {k: FULL[k] for k in keys[-LOW_COMPLETENESS_BELOW:]}
    assert "low_completeness" in client.post(URL, json=below).json()["warnings"]
    assert "low_completeness" not in client.post(URL, json=at).json()["warnings"]


def test_low_completeness_covers_every_count_with_a_large_bias() -> None:
    """The threshold is set on cross-validation (notebook section 16.2). On the hold-out
    split, answering the form from the top, the saved model's mean probability stays
    within 2 points of the fully answered one from some count on; the warning must cover
    every count below it."""
    predictor = Predictor.load()
    _, test = load_split()
    ranked = [r["question"] for r in predictor.metadata["question_importance"]]
    order = form_order(predictor.features, ranked)
    bias = answered_in_order_bias(
        [(np.arange(len(test)), predictor.pipeline)], test[predictor.features], order
    )
    assert completeness_threshold(bias, tolerance_pts=2.0) <= LOW_COMPLETENESS_BELOW
    assert str(LOW_COMPLETENESS_BELOW) in WARNING_MESSAGES["low_completeness"]


@pytest.mark.parametrize(
    "answers",
    [
        {"doctor_recc_seasonal": 0, "health_insurance": 1, "age_group": "18 - 34 Years"},
        {"opinion_seas_risk": 2, "doctor_recc_seasonal": 0},  # one opinion is not enough
    ],
)
def test_persona_is_null_without_opinion_answers(client: TestClient, answers: dict) -> None:
    body = client.post(URL, json=answers).json()
    assert body["persona"] is None
    assert "persona_unavailable" in body["warnings"]


# --- invalid input -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("opinion_seas_risk", 9),
        ("opinion_seas_risk", 0),
        ("opinion_seas_risk", -3),
        ("opinion_seas_risk", "abc"),
        ("opinion_seas_risk", "4"),
        ("opinion_seas_risk", 2.5),
        ("health_insurance", 2),
        ("household_adults", 4),
        ("age_group", "200 Years"),
        ("age_group", 3),
        ("sex", ""),
        ("education", ["College Graduate"]),
    ],
)
def test_illegal_values_are_rejected_with_the_field_name(
    client: TestClient, field: str, value: object
) -> None:
    response = client.post(URL, json={"doctor_recc_seasonal": 1, field: value})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert [d["field"] for d in error["details"]] == [field]
    assert field in error["message"]
    assert "Input should be" in error["details"][0]["message"]


@pytest.mark.parametrize("field", ["h1n1_concern", "h1n1_vaccine", "hhs_geo_region", "foo"])
def test_fields_outside_the_online_set_are_rejected(client: TestClient, field: str) -> None:
    response = client.post(URL, json={"opinion_seas_risk": 2, field: 1})
    assert response.status_code == 422
    detail = response.json()["error"]["details"][0]
    assert detail["field"] == field and "Unknown field" in detail["message"]


def test_unknown_field_hint_names_the_right_place(client: TestClient) -> None:
    """Questionnaire fields are listed by /model/info; every other body by /docs."""

    def hint(response, status: int = 422) -> str:
        assert response.status_code == status, response.text
        return response.json()["error"]["details"][0]["message"]

    questions = "Unknown field. The accepted fields are listed by GET /api/v1/model/info."
    schema = "Unknown field. See GET /docs for the accepted request schema."
    assert hint(client.post(URL, json={"opinion_seas_risk": 2, "foo": 1})) == questions
    rows = [{"id": "a", "answers": {"opinion_seas_risk": 2, "foo": 1}}]
    row = client.post(f"{URL}/batch", json={"items": rows}).json()["items"][0]
    assert row["error"]["details"][0]["message"] == questions
    assert hint(client.post(f"{URL}/batch", json={"items": rows, "foo": 1})) == schema
    for path, body in {
        "/api/v1/kb/search": {"question": "flu shot side effects", "foo": 1},
        "/api/v1/qa": {"question": "flu shot side effects", "foo": 1},
        "/api/v1/agent/run": {"message": "Prepare a plan.", "foo": 1},
        "/api/v1/agent/chat": {"message": "Prepare a plan.", "foo": 1},
    }.items():
        assert hint(client.post(path, json=body)) == schema, path


def test_limitations_describe_both_directions_of_sparse_input(client: TestClient) -> None:
    text = " ".join(client.get("/api/v1/model/info").json()["limitations"])
    assert "(4-21 answered items) drift slightly high" in text
    assert "(1-3 answered items) underestimate" in text and "12.7 percentage points" in text


def test_all_problems_are_reported_together(client: TestClient) -> None:
    response = client.post(URL, json={"opinion_seas_risk": 9, "sex": "X", "foo": 1})
    error = response.json()["error"]
    assert {d["field"] for d in error["details"]} == {"opinion_seas_risk", "sex", "foo"}
    assert error["message"].startswith("3 fields are invalid")


def test_body_must_be_a_json_object(client: TestClient) -> None:
    assert client.post(URL, json=[1, 2]).status_code == 422
    response = client.post(URL, content="not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_json"  # not "1 field is invalid: 1."
    assert error["message"].startswith("The request body is not valid JSON")
    assert error["details"][0]["field"] is None


def test_oversized_body_is_refused_before_parsing(client: TestClient) -> None:
    """A body above 64 kB gets 413 in the error format, with the request ID."""
    response = client.post(
        URL, content=b"{" + b" " * (70 * 1024) + b"}", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "payload_too_large"
    assert body["request_id"] == response.headers["X-Request-ID"]


# --- threshold consistency -----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "shown", "label", "tier"),
    [
        (0.59994, 0.5999, "unlikely_to_vaccinate", "medium_priority"),
        (0.59996, 0.6, "likely_to_vaccinate", "low_priority"),
        (0.6, 0.6, "likely_to_vaccinate", "low_priority"),
        (0.60004, 0.6, "likely_to_vaccinate", "low_priority"),
        (0.29994, 0.2999, "unlikely_to_vaccinate", "high_priority"),
        (0.29996, 0.3, "unlikely_to_vaccinate", "medium_priority"),
        (0.3, 0.3, "unlikely_to_vaccinate", "medium_priority"),
    ],
)
def test_label_and_tier_agree_with_the_probability_shown(
    client: TestClient,
    service: PredictionService,
    monkeypatch: pytest.MonkeyPatch,
    raw: float,
    shown: float,
    label: str,
    tier: str,
) -> None:
    """Near a cut-off the rounded probability must never contradict label or tier."""
    monkeypatch.setattr(service.predictor, "predict_proba", lambda df: np.array([raw]))
    body = client.post(URL, json=example_answers()).json()
    assert (body["probability"], body["label"], body["risk_tier"]) == (shown, label, tier)
    threshold = body["threshold"]
    assert (body["label"] == "likely_to_vaccinate") == (body["probability"] >= threshold)
    assert (body["risk_tier"] == "low_priority") == (body["label"] == "likely_to_vaccinate")


def test_blank_key_question_is_flagged(client: TestClient) -> None:
    """Leaving the doctor or insurance question blank adds key_question_unanswered."""
    for question in KEY_QUESTIONS:
        answers = {k: v for k, v in FULL.items() if k != question}
        body = client.post(URL, json=answers).json()
        assert body["warnings"] == ["key_question_unanswered"], question
    body = client.post(URL, json={**FULL, "health_insurance": None}).json()
    assert body["warnings"] == ["key_question_unanswered"]


# --- degraded modes ----------------------------------------------------------------


def test_database_unavailable_still_predicts(client_no_db: TestClient) -> None:
    response = client_no_db.post(URL, json=example_answers())
    assert response.status_code == 200
    body = response.json()
    assert body["prediction_id"] is None
    assert body["probability"] == 0.1086
    assert body["warnings"] == ["low_completeness", "not_saved"]
    history = client_no_db.get("/api/v1/predictions")
    assert history.status_code == 503
    assert history.json()["error"]["code"] == "database_unavailable"


def test_model_not_loaded(tmp_path) -> None:  # noqa: ANN001
    broken = PredictionService.load(tmp_path)  # no artifacts in this directory
    assert not broken.ready and "FileNotFoundError" in broken.load_error
    with TestClient(create_app(make_settings(), prediction=broken, database=FakeDatabase())) as c:
        response = c.post(URL, json=example_answers())
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "model_unavailable"
        assert c.get("/api/v1/model/info").status_code == 503
        health = c.get("/health").json()
        assert health["status"] == "degraded"
        assert health["checks"]["model"]["status"] == "unavailable"
        # input is still validated, and the documentation is still complete
        assert c.post(URL, json={"opinion_seas_risk": 9}).status_code == 422
        schema = c.get("/openapi.json").json()["components"]["schemas"]["PredictRequest"]
        assert set(schema["properties"]) == set(ONLINE_FEATURES)


async def test_real_client_degrades_when_the_server_is_unreachable() -> None:
    """MongoDatabase against a closed local port: no hang, a clear error, no exception at start."""
    from app.db.mongo import DatabaseUnavailableError

    database = MongoDatabase("mongodb://127.0.0.1:1/?directConnection=true", "x", timeout_ms=200)
    await database.start()
    try:
        assert database.available is False
        assert (await database.status())["status"] == "unavailable"
        with pytest.raises(DatabaseUnavailableError):
            await database.insert_prediction({"id": "pred_x"})
    finally:
        await database.close()


# --- model info, profiles, documentation ---------------------------------------------


def test_model_info(client: TestClient, service: PredictionService) -> None:
    info = client.get("/api/v1/model/info").json()
    meta = service.predictor.metadata
    assert info["model_version"] == meta["model_version"]
    assert info["decision"]["threshold"] == 0.6
    assert info["metrics"]["test"]["roc_auc"] == meta["metrics"]["test"]["roc_auc"]

    features = info["features"]
    assert {f["name"] for f in features} == set(ONLINE_FEATURES)
    assert [f["rank"] for f in features] == list(range(1, 27))
    assert [f["name"] for f in features[:4]] == [
        "opinion_seas_vacc_effective",
        "opinion_seas_risk",
        "age_group",
        "doctor_recc_seasonal",
    ]
    assert {f["name"] for f in features if f["key_question"]} == set(KEY_QUESTIONS)
    assert info["input_rules"]["key_questions"] == list(KEY_QUESTIONS)
    importances = [f["importance"] for f in features]
    assert importances == sorted(importances, reverse=True)
    assert all(f["question"] and f["values"] for f in features)
    actionable = {f["name"]: f["barrier_code"] for f in features if f["actionable"]}
    assert actionable == {
        "opinion_seas_vacc_effective": "doubts_effectiveness",
        "opinion_seas_risk": "low_perceived_risk",
        "opinion_seas_sick_from_vacc": "fears_side_effects",
        "doctor_recc_seasonal": "no_doctor_recommendation",
        "health_insurance": "access_barrier",
    }
    assert set(info["input_rules"]["requires_one_of"]) == set(actionable)
    assert [b["code"] for b in info["barrier_codes"]] == barrier_codes()
    assert [p["name"] for p in info["personas"]][0] == "Vaccine Skeptic"
    assert set(info["warnings"]) == {
        "low_completeness",
        "key_question_unanswered",
        "persona_unavailable",
        "not_saved",
    }
    assert info["disclaimer"] and info["limitations"]


def test_every_sample_profile_is_valid_and_scorable(client: TestClient) -> None:
    profiles = client.get("/api/v1/profiles").json()
    assert len(profiles) >= 12
    tiers, saw_null_persona = set(), False
    for profile in profiles:
        assert set(profile["answers"]) <= set(ONLINE_FEATURES)
        response = client.post(f"/api/v1/profiles/{profile['id']}/predict")
        assert response.status_code == 200, profile["id"]
        body = response.json()
        assert body == {
            **client.post(URL, json=profile["answers"]).json(),
            **{"prediction_id": body["prediction_id"]},
        }
        tiers.add(body["risk_tier"])
        saw_null_persona |= body["persona"] is None
    assert tiers == {"high_priority", "medium_priority", "low_priority"}
    assert saw_null_persona
    stored = client.get("/api/v1/predictions", params={"profile_id": "P-001"}).json()
    assert len(stored) == 1 and stored[0]["profile_id"] == "P-001"
    assert client.get("/api/v1/profiles/P-001").json()["id"] == "P-001"
    assert client.get("/api/v1/profiles/P-999").status_code == 404
    assert client.post("/api/v1/profiles/P-999/predict").status_code == 404


def test_profiles_fall_back_to_the_bundled_copy(client_no_db: TestClient) -> None:
    assert len(client_no_db.get("/api/v1/profiles").json()) >= 12
    assert client_no_db.get("/api/v1/profiles/P-001").status_code == 200
    body = client_no_db.post("/api/v1/profiles/P-001/predict").json()
    assert body["prediction_id"] is None and "not_saved" in body["warnings"]


def test_openapi_documents_the_prediction_endpoint(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json").json()
    operation = spec["paths"]["/api/v1/predict"]["post"]
    assert operation["summary"] and operation["description"]
    assert {"200", "422", "503"} <= set(operation["responses"])
    request = spec["components"]["schemas"]["PredictRequest"]
    assert set(request["properties"]) == set(ONLINE_FEATURES)
    assert request["additionalProperties"] is False
    assert request["example"] == example_answers()
    risk = request["properties"]["opinion_seas_risk"]
    assert "risk of getting sick" in risk["description"]
    assert "example" in spec["components"]["schemas"]["PredictResponse"]
    assert "/api/v1/model/info" in spec["paths"]


# --- work-list scoring (Prioritise page) --------------------------------------------------


def test_batch_scores_valid_rows_and_reports_invalid_ones(client: TestClient) -> None:
    before = len(client.get("/api/v1/predictions?limit=500").json())
    response = client.post(
        "/api/v1/predict/batch",
        json={
            "items": [
                {"id": "a", "answers": example_answers()},
                {"id": "b", "answers": {"opinion_seas_risk": 9}},
                {"id": "c", "answers": {"age_group": "65+ Years"}},
                {"id": "d", "answers": FULL},
            ]
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scored"] == 2 and body["failed"] == 2 and body["saved"] is False
    a, b, c, d = body["items"]
    assert [r["id"] for r in body["items"]] == ["a", "b", "c", "d"]  # request order
    single = client.post(URL, json=example_answers()).json()
    assert a["ok"] and a["prediction"]["probability"] == single["probability"]
    assert a["prediction"]["primary_barrier"] == single["barrier_details"][0]
    assert a["prediction"]["warnings"] == ["low_completeness"]
    assert not b["ok"] and b["error"]["code"] == "validation_error"
    assert b["error"]["details"][0]["field"] == "answers.opinion_seas_risk"
    assert not c["ok"] and c["error"]["code"] == "questionnaire_too_sparse"
    assert d["ok"] and d["prediction"]["input_completeness"] == 1.0
    # nothing was stored (only the single prediction above)
    assert len(client.get("/api/v1/predictions?limit=500").json()) == before + 1


def test_batch_can_return_the_explanation_without_saving(client: TestClient) -> None:
    """The Prioritise page hands a scored resident to the workbench, which
    shows this explanation instead of making (and storing) a new prediction."""
    before = len(client.get("/api/v1/predictions?limit=500").json())
    items = [{"id": "a", "answers": FULL}]
    plain = client.post("/api/v1/predict/batch", json={"items": items}).json()
    assert "explanation" not in plain["items"][0]["prediction"] or (
        plain["items"][0]["prediction"]["explanation"] is None
    )
    body = client.post(
        "/api/v1/predict/batch", json={"items": items, "include_explanations": True}
    ).json()
    explanation = body["items"][0]["prediction"]["explanation"]
    assert len(client.get("/api/v1/predictions?limit=500").json()) == before
    single = client.post(URL, json=FULL).json()
    for key in ("threshold", "top_factors", "barrier_details", "persona", "base_value"):
        assert explanation[key] == single[key], key


def test_batch_size_is_limited(client: TestClient) -> None:
    items = [{"id": str(i), "answers": {"opinion_seas_risk": 2}} for i in range(201)]
    response = client.post("/api/v1/predict/batch", json={"items": items})
    assert response.status_code == 422
    assert client.post("/api/v1/predict/batch", json={"items": []}).status_code == 422
