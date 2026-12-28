"""Concurrency caps for endpoints that call paid provider APIs.

The agent has its own cap (``AGENT_MAX_CONCURRENCY``, ``app.agent.service``). ``/qa`` and
``/kb/search`` use ``Slots``: a request beyond the cap gets 429 at once, with
``Retry-After``, instead of piling up calls to the provider.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from app.core.errors import AppError

RETRY_AFTER_S = 5


class Slots:
    """A counter of requests in progress. All requests run on one event loop and the
    check and the increment happen without an ``await`` in between, so no lock is needed."""

    def __init__(self, code: str, what: str, setting: str, limit: int) -> None:
        self.code = code
        self.what = what
        self.setting = setting
        self.limit = limit
        self.in_use = 0

    @contextmanager
    def take(self) -> Iterator[None]:
        if self.in_use >= self.limit:
            raise AppError(
                429,
                self.code,
                f"{self.what} is already handling {self.in_use} request(s), the most it runs at "
                f"once ({self.setting}={self.limit}). Try again in a few seconds.",
                [{"field": self.setting, "message": str(self.limit)}],
                headers={"Retry-After": str(RETRY_AFTER_S)},
            )
        self.in_use += 1
        try:
            yield
        finally:
            self.in_use -= 1
