"""Try a request again when the trouble looks short: a dropped connection, a time-out, a busy server.

An answer such as 404 is final and is raised at once. Two sources have their own rules and do not use
``with_retry``: Open-Meteo (``weather.openmeteo.call_with_retry`` knows its rate limits) and websites
(``web.polite`` keeps its waiting time between any two requests).
"""

from __future__ import annotations

import http.client
import logging
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")
TRANSIENT_STATUS = (429, 500, 502, 503, 504)  # too many requests, or trouble on the server's side
TRIES = 3
WAIT_S = 5.0

log = logging.getLogger(__name__)


def is_transient(exc: BaseException) -> bool:
    """Whether the same request may work a moment later."""
    # urllib puts the HTTP status on the error itself, requests puts it on the error's response.
    status = getattr(exc, "code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if status is not None:
        return status in TRANSIENT_STATUS
    return isinstance(exc, (OSError, http.client.HTTPException))  # time-outs and URLError are OSErrors


def with_retry(call: Callable[[], T], what: str, tries: int = TRIES, wait_s: float = WAIT_S,
               sleep: Callable[[float], None] | None = None) -> T:
    """The result of ``call()``, tried up to ``tries`` times with a longer wait each time."""
    for attempt in range(1, tries + 1):
        try:
            return call()
        except Exception as exc:
            if attempt == tries or not is_transient(exc):
                raise
            log.warning("%s: %s: %s; try %d of %d follows", what, type(exc).__name__, exc, attempt + 1, tries)
            (sleep or time.sleep)(wait_s * attempt)
    raise AssertionError("unreachable")
