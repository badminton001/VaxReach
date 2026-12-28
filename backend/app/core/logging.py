"""Logging setup and the request-ID / access-log middleware."""

from __future__ import annotations

import logging
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

REQUEST_ID_HEADER = "X-Request-ID"
# Largest request body accepted. The biggest legitimate request, an agent
# message of 4,000 characters with a full questionnaire, is about 6 kB.
MAX_REQUEST_BYTES = 64 * 1024
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

access_logger = logging.getLogger("vaxreach.access")


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure the ``vaxreach`` logger once; safe to call repeatedly."""
    root = logging.getLogger("vaxreach")
    root.setLevel(level.upper() if level.upper() in logging.getLevelNamesMapping() else "INFO")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(_RequestIdFilter())
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
        )
        root.addHandler(handler)
        root.propagate = False


def install_request_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def _request_context(request: Request, call_next) -> Response:  # noqa: ANN001
        # Reuse the caller's ID if it sent a sane one, so a request can be traced
        # from the front end through the backend logs.
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if 8 <= len(incoming) <= 64 and incoming.isascii() else ""
        request_id = request_id or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            try:
                response = _too_large(request) or await call_next(request)
            except Exception:  # noqa: BLE001
                # An unexpected error: answer in the API's error format here, so the response
                # still carries the request ID and the access log has the line.
                logging.getLogger("vaxreach.errors").exception(
                    "unhandled error on %s %s", request.method, request.url.path
                )
                response = JSONResponse(
                    {
                        "error": {
                            "code": "internal_error",
                            "message": "An unexpected error occurred.",
                            "details": [],
                        },
                        "request_id": request_id,
                    },
                    status_code=500,
                )
            response.headers[REQUEST_ID_HEADER] = request_id
            access_logger.info(
                "%s %s -> %s in %.0f ms",
                request.method,
                request.url.path,
                response.status_code,
                (time.perf_counter() - started) * 1000,
            )
            return response
        finally:
            request_id_var.reset(token)


def _too_large(request: Request) -> Response | None:
    """413 for a declared body larger than ``MAX_REQUEST_BYTES`` (read before parsing)."""
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) <= MAX_REQUEST_BYTES:
        return None
    return JSONResponse(
        {
            "error": {
                "code": "payload_too_large",
                "message": f"The request body is larger than {MAX_REQUEST_BYTES // 1024} kB.",
                "details": [],
            },
            "request_id": getattr(request.state, "request_id", None),
        },
        status_code=413,
    )
