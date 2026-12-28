"""One error format for the whole API.

Every error response has the same body::

    {"error": {"code": "...", "message": "...", "details": [...]}, "request_id": "..."}

``details`` lists the offending fields for validation errors and is empty otherwise.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("vaxreach.errors")


class ErrorDetail(BaseModel):
    field: str | None = Field(None, description="Request field the problem refers to.")
    message: str = Field(..., description="What is wrong with it.")
    input: Any | None = Field(None, description="The value that was received.")


class ErrorBody(BaseModel):
    code: str = Field(..., description="Stable machine-readable error code.")
    message: str = Field(..., description="Human-readable explanation.")
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str | None = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "error": {
                    "code": "validation_error",
                    "message": "1 field is invalid: opinion_seas_risk.",
                    "details": [
                        {
                            "field": "opinion_seas_risk",
                            "message": "Input should be 1, 2, 3, 4 or 5",
                            "input": 9,
                        }
                    ],
                },
                "request_id": "3f1c0a7e5b6d4c2f",
            }
        }
    }


class AppError(Exception):
    """An expected failure that maps to a specific HTTP status and error code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = headers


def _body(request: Request, code: str, message: str, details: list[dict] | None = None) -> dict:
    return {
        "error": {"code": code, "message": message, "details": details or []},
        "request_id": getattr(request.state, "request_id", None),
    }


MODEL_FIELDS_HINT = "Unknown field. The accepted fields are listed by GET /api/v1/model/info."
SCHEMA_HINT = "Unknown field. See GET /docs for the accepted request schema."


def _field_name(loc: tuple) -> str | None:
    parts = [str(p) for p in loc if p not in ("body", "query", "path")]
    return ".".join(parts) or None


def _validation_details(request: Request, exc: RequestValidationError) -> list[dict]:
    # Only the body of this one endpoint is a questionnaire (the rows of a batch are
    # validated one by one and call ``pydantic_details`` themselves).
    is_questionnaire = request.url.path.rstrip("/") == "/api/v1/predict"
    return pydantic_details(exc.errors(), questionnaire=is_questionnaire)


def pydantic_details(errors: Any, prefix: tuple = (), *, questionnaire: bool = True) -> list[dict]:
    """``details`` entries for pydantic errors (also used for rows of a batch).

    ``questionnaire`` says whether the fields are the model's questions, which decides
    where an unknown field is explained. The ``profile`` of an agent request always is."""
    details = []
    for err in errors:
        err = {**err, "loc": (*prefix, *err["loc"])}
        message = err["msg"].removeprefix("Value error, ")
        if err["type"] == "extra_forbidden":
            answers = questionnaire or "profile" in err["loc"][:-1]
            message = MODEL_FIELDS_HINT if answers else SCHEMA_HINT
        detail: dict[str, Any] = {"field": _field_name(err["loc"]), "message": message}
        value = err.get("input")
        if isinstance(value, str | int | float | bool):
            detail["input"] = value
        details.append(detail)
    return details


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            _body(request, exc.code, exc.message, exc.details),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if any(e["type"] == "json_invalid" for e in errors):
            # The pydantic location of a JSON error is a character position, not a field.
            err = next(e for e in errors if e["type"] == "json_invalid")
            position = err["loc"][-1] if isinstance(err["loc"][-1], int) else None
            details = [{"field": None, "message": err.get("ctx", {}).get("error", err["msg"])}]
            message = "The request body is not valid JSON"
            message += f" (problem near character {position})." if position is not None else "."
            return JSONResponse(_body(request, "invalid_json", message, details), status_code=422)
        details = _validation_details(request, exc)
        fields = [d["field"] for d in details if d["field"]]
        if not fields:
            # A rule about the request as a whole, e.g. "profile or profile_id, not both".
            message = " ".join(d["message"] for d in details)
        else:
            noun = "field is" if len(details) == 1 else "fields are"
            message = f"{len(details)} {noun} invalid: {', '.join(fields)}."
        return JSONResponse(_body(request, "validation_error", message, details), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return JSONResponse(
            _body(request, code, str(exc.detail)), status_code=exc.status_code, headers=exc.headers
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            _body(request, "internal_error", "An unexpected error occurred."), status_code=500
        )
