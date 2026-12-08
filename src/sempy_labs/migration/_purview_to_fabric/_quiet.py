"""Silences Semantic Link Labs status prints during the tool's internal calls.

Helpers such as ``save_as_delta_table`` and ``apply_tags`` print a status line
per call. The tool makes hundreds of those calls per action and reports outcomes
in its own widget, so the lines would push the widget out of view. Errors are
raised as exceptions and are not affected.

Semantic Link logs every failed REST call with its traceback. In a Fabric notebook
those records go to Fabric's telemetry; elsewhere (a workstation) its logger has no
handler, so Python prints them to stderr, including expected answers the tool
handles, such as 404 for an item that no longer exists. While the tool works, such
records are dropped when nothing but that stderr fallback would receive them.
"""

import io
import logging
import sys
import threading
from contextlib import contextmanager
from typing import Any, Iterator

_LOCK = threading.Lock()
_DEPTH = 0
_SAVED = None
_LOG_DEPTH = 0
SEMPY_LOGGER = "SemPy"


class _Drop(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False


_DROP = _Drop()


def _only_last_resort(logger: logging.Logger) -> bool:
    """Whether the logger's records reach no handler but Python's stderr fallback."""

    current: Any = logger
    while current is not None:
        if current.handlers:
            return False
        if not current.propagate:
            return True
        current = current.parent
    return True


@contextmanager
def quiet_logs() -> Iterator[None]:
    """Drop Semantic Link's log records while inside, when they would only be printed
    to stderr (never when a handler, such as Fabric telemetry, receives them)."""

    global _LOG_DEPTH
    logger = logging.getLogger(SEMPY_LOGGER)
    with _LOCK:
        if _LOG_DEPTH == 0 and _only_last_resort(logger):
            logger.addFilter(_DROP)
        _LOG_DEPTH += 1
    try:
        yield
    finally:
        with _LOCK:
            _LOG_DEPTH -= 1
            if _LOG_DEPTH == 0:
                logger.removeFilter(_DROP)


IDENTITY_LOGGERS = ("azure.identity", "msal")
_IDENTITY_DEPTH = 0
_IDENTITY_LEVELS: dict = {}


@contextmanager
def quiet_identity_logs() -> Iterator[None]:
    """Keep azure-identity's warnings about a failed token request (for example
    "DeviceCodeCredential.get_token failed: AADSTS...") out of the notebook's output
    while the tool asks for a token: the tool reports the failure itself, and a line
    printed below the widget stays there after a later sign-in succeeds."""

    global _IDENTITY_DEPTH
    loggers = [logging.getLogger(name) for name in IDENTITY_LOGGERS]
    with _LOCK:
        if _IDENTITY_DEPTH == 0:
            for logger in loggers:
                _IDENTITY_LEVELS[logger.name] = logger.level
                logger.setLevel(logging.ERROR)
        _IDENTITY_DEPTH += 1
    try:
        yield
    finally:
        with _LOCK:
            _IDENTITY_DEPTH -= 1
            if _IDENTITY_DEPTH == 0:
                for logger in loggers:
                    logger.setLevel(_IDENTITY_LEVELS.pop(logger.name, logging.NOTSET))


class _Sink(io.TextIOBase):
    def write(self, text: str) -> int:
        return len(text)


@contextmanager
def quiet_output() -> Iterator[None]:
    """Discard ``print`` output while any thread is inside an internal call.

    ``contextlib.redirect_stdout`` is not safe across threads: overlapping
    exits restore each other's replacement and can leave output discarded for
    good. The first entry swaps ``sys.stdout`` and the last exit restores it.
    """

    global _DEPTH, _SAVED
    with _LOCK:
        if _DEPTH == 0:
            _SAVED = sys.stdout
            sys.stdout = _Sink()
        _DEPTH += 1
    try:
        with quiet_logs():
            yield
    finally:
        with _LOCK:
            _DEPTH -= 1
            if _DEPTH == 0:
                sys.stdout = _SAVED
                _SAVED = None
