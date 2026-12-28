"""Version 1 routes: prediction, model information, sample profiles, history.

No ``from __future__ import annotations`` here: the request model is built at
start-up from the model's feature specification, and FastAPI needs the real
class object in the endpoint signature.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ValidationError

from app.core.errors import AppError, ErrorResponse, pydantic_details
from app.db.mongo import DatabaseUnavailableError, load_sample_profiles
from app.schemas.predict import (
    BatchRequest,
    BatchResponse,
    PredictionRecord,
    PredictResponse,
    Profile,
)
from app.services.prediction import PredictionService, example_answers

logger = logging.getLogger("vaxreach.api")

ERRORS = {
    422: {"model": ErrorResponse, "description": "Invalid or insufficient input."},
    503: {"model": ErrorResponse, "description": "A required component is not available."},
}
NOT_FOUND = {404: {"model": ErrorResponse, "description": "No such record."}}


def _db_unavailable() -> AppError:
    return AppError(503, "database_unavailable", "The database is not available. See GET /health.")


async def _score_and_store(
    request: Request, answers: dict[str, Any], profile_id: str | None = None
) -> dict[str, Any]:
    service: PredictionService = request.app.state.prediction
    # CPU-bound (about 50 ms, including one TreeSHAP pass): keep it off the event loop.
    result = await run_in_threadpool(service.predict, answers)
    prediction_id = f"pred_{uuid.uuid4().hex[:16]}"
    record = {
        "id": prediction_id,
        "created_at": datetime.now(UTC),
        "request_id": getattr(request.state, "request_id", None),
        "profile_id": profile_id,
        "answers": answers,
        "result": {"prediction_id": prediction_id, **result},
        # Copied to the top level so history can be filtered without unpacking `result`.
        "probability": result["probability"],
        "label": result["label"],
        "risk_tier": result["risk_tier"],
        "model_version": result["model_version"],
    }
    try:
        await request.app.state.db.insert_prediction(record)
    except DatabaseUnavailableError:
        # The prediction itself is still valid: return it and say it was not saved.
        logger.warning("prediction computed but not saved: database unavailable")
        return {"prediction_id": None, **result, "warnings": [*result["warnings"], "not_saved"]}
    return {"prediction_id": prediction_id, **result}


def build_router(service: PredictionService) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    PredictRequest: type[BaseModel] = service.request_model  # noqa: N806

    @router.post(
        "/predict",
        response_model=PredictResponse,
        responses=ERRORS,
        tags=["prediction"],
        summary="Predict seasonal flu vaccination for one resident",
        description=(
            "Scores one questionnaire and explains the result.\n\n"
            "* **Input** - any subset of the 26 questions listed by `GET /api/v1/model/info`. "
            "Omit a field or send `null` when a question was not answered; never guess. "
            "Values outside a question's legal answers and unknown field names are rejected "
            "with 422 and the name of the offending field. At least one of the five questions "
            "outreach can act on must be answered.\n"
            "* **Output** - `probability` of vaccinating, `label` and `risk_tier` (who to "
            "contact first), `top_factors` (per-question contributions in log-odds), "
            "`barriers` with the answers behind them (`barrier_details`, what to talk about) "
            "and the attitude `persona` (how to say it).\n"
            "* `warnings` may contain `low_completeness` (fewer than 22 answers: on average "
            "the probability runs up to about 4 points too high, and with one to three "
            "answers it can be much too low), `key_question_unanswered` (the doctor-"
            "recommendation or health-insurance question is blank: the estimate is less "
            "certain), `persona_unavailable` (fewer than two opinion questions answered) or "
            "`not_saved` (database unavailable; the prediction is still valid).\n\n"
            "Decision support only - not a diagnosis and not medical advice."
        ),
    )
    async def predict(payload: PredictRequest, request: Request) -> dict[str, Any]:
        return await _score_and_store(request, payload.model_dump(exclude_none=True))

    @router.post(
        "/predict/batch",
        response_model=BatchResponse,
        responses={422: ERRORS[422], 503: ERRORS[503]},
        tags=["prediction"],
        summary="Score a work list of residents (nothing is saved)",
        description=(
            "Scores up to 200 questionnaires for the **Prioritise** page: probability, "
            "priority tier, barriers (the first with its answer), persona, completeness and "
            "warnings per row. Each row is validated exactly like `POST /api/v1/predict`; a "
            "row that fails gets `ok: false` and the error, the others are still scored. "
            "Nothing is stored and no language model is called, so the list can be re-scored "
            "freely; `POST /api/v1/predict` is the call that records a prediction."
        ),
    )
    async def predict_batch(payload: BatchRequest, request: Request) -> dict[str, Any]:
        svc: PredictionService = request.app.state.prediction

        def score_all() -> list[dict[str, Any]]:
            rows = []
            for item in payload.items:
                try:
                    answers = PredictRequest.model_validate(item.answers).model_dump(
                        exclude_none=True
                    )
                    result = svc.predict(answers)
                except ValidationError as exc:
                    details = pydantic_details(exc.errors(), prefix=("answers",))
                    fields = ", ".join(d["field"] for d in details if d["field"])
                    rows.append({"id": item.id, "ok": False, "error": {
                        "code": "validation_error",
                        "message": f"{len(details)} answer(s) invalid: {fields}.",
                        "details": details}})  # fmt: skip
                    continue
                except AppError as exc:
                    error = {"code": exc.code, "message": exc.message, "details": exc.details}
                    rows.append({"id": item.id, "ok": False, "error": error})
                    continue
                details = result["barrier_details"]
                prediction = {
                    "probability": result["probability"], "label": result["label"],
                    "risk_tier": result["risk_tier"], "barriers": result["barriers"],
                    "primary_barrier": details[0] if details else None,
                    "persona": (result["persona"] or {}).get("name"),
                    "input_completeness": result["input_completeness"],
                    "warnings": result["warnings"]}  # fmt: skip
                if payload.include_explanations:
                    prediction["explanation"] = {
                        k: result[k]
                        for k in ("threshold", "top_factors", "barrier_details", "persona",
                                  "base_value")
                    }  # fmt: skip
                rows.append({"id": item.id, "ok": True, "prediction": prediction})
            return rows

        # CPU-bound, about 50 ms a row: off the event loop.
        rows = await run_in_threadpool(score_all)
        scored = sum(r["ok"] for r in rows)
        return {
            "model_version": svc.predictor.metadata["model_version"],
            "scored": scored,
            "failed": len(rows) - scored,
            "saved": False,
            "items": rows,
        }

    @router.get(
        "/model/info",
        tags=["prediction"],
        responses={503: ERRORS[503]},
        summary="Model version, metrics, questions, barrier codes and personas",
        description=(
            "Everything a client needs to render the questionnaire and interpret a prediction: "
            "the 26 questions with their wording and legal answers, ordered by importance "
            "(`rank` 1 = most informative, ask it first); the decision threshold and priority "
            "tiers; cross-validation and hold-out metrics; the barrier vocabulary; the four "
            "personas; and the model's limitations."
        ),
    )
    async def model_info(request: Request) -> dict[str, Any]:
        return request.app.state.prediction.model_info()

    @router.get(
        "/profiles",
        response_model=list[Profile],
        tags=["profiles"],
        summary="Sample residents",
        description=(
            "Example questionnaires taken from the unlabelled part of the survey, for trying "
            "the application without typing a form. Served from the database, or from the "
            "copy bundled with the service when the database is unavailable."
        ),
    )
    async def list_profiles(request: Request) -> list[dict[str, Any]]:
        try:
            return await request.app.state.db.list_profiles()
        except DatabaseUnavailableError:
            return load_sample_profiles()

    async def _profile(request: Request, profile_id: str) -> dict[str, Any]:
        try:
            profile = await request.app.state.db.get_profile(profile_id)
        except DatabaseUnavailableError:
            profile = next((p for p in load_sample_profiles() if p["id"] == profile_id), None)
        if profile is None:
            raise AppError(404, "not_found", f"No profile with id {profile_id!r}.")
        return profile

    ProfileId = Annotated[str, Path(description="Profile ID, e.g. P-001.", max_length=64)]  # noqa: N806

    @router.get(
        "/profiles/{profile_id}",
        response_model=Profile,
        responses=NOT_FOUND,
        tags=["profiles"],
        summary="One sample resident",
    )
    async def get_profile(profile_id: ProfileId, request: Request) -> dict[str, Any]:
        return await _profile(request, profile_id)

    @router.post(
        "/profiles/{profile_id}/predict",
        response_model=PredictResponse,
        responses={**NOT_FOUND, **ERRORS},
        tags=["prediction"],
        summary="Predict for a stored sample resident",
        description="Same as `POST /api/v1/predict`, using the stored answers of the profile.",
    )
    async def predict_profile(profile_id: ProfileId, request: Request) -> dict[str, Any]:
        profile = await _profile(request, profile_id)
        # Stored answers go through the same validation as a posted questionnaire.
        try:
            answers = PredictRequest.model_validate(profile["answers"])
        except ValueError as exc:
            raise AppError(
                422, "invalid_profile", f"Profile {profile_id!r} has invalid answers: {exc}"
            ) from exc
        return await _score_and_store(
            request, answers.model_dump(exclude_none=True), profile_id=profile_id
        )

    @router.get(
        "/predictions",
        response_model=list[PredictionRecord],
        responses={503: ERRORS[503]},
        tags=["history"],
        summary="Recent predictions, newest first",
    )
    async def list_predictions(
        request: Request,
        limit: Annotated[
            int, Query(ge=1, le=500, description="Maximum number of records (at most 500).")
        ] = 20,
        profile_id: Annotated[
            str | None, Query(max_length=64, description="Only this profile's predictions.")
        ] = None,
    ) -> list[dict[str, Any]]:
        try:
            return await request.app.state.db.list_predictions(limit=limit, profile_id=profile_id)
        except DatabaseUnavailableError as exc:
            raise _db_unavailable() from exc

    @router.get(
        "/predictions/{prediction_id}",
        response_model=PredictionRecord,
        responses={**NOT_FOUND, 503: ERRORS[503]},
        tags=["history"],
        summary="One stored prediction",
    )
    async def get_prediction(
        prediction_id: Annotated[str, Path(max_length=64)], request: Request
    ) -> dict[str, Any]:
        try:
            record = await request.app.state.db.get_prediction(prediction_id)
        except DatabaseUnavailableError as exc:
            raise _db_unavailable() from exc
        if record is None:
            raise AppError(404, "not_found", f"No prediction with id {prediction_id!r}.")
        return record

    return router


__all__ = ["build_router", "example_answers"]
