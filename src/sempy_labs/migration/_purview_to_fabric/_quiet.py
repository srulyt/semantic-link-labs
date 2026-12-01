"""Silences Semantic Link Labs status prints during the tool's internal calls.

Helpers such as ``save_as_delta_table`` and ``apply_tags`` print a status line
per call. The tool makes hundreds of those calls per action and reports outcomes
in its own widget, so the lines would push the widget out of view. Errors are
raised as exceptions and are not affected.
"""

import io
import sys
import threading
from contextlib import contextmanager
from typing import Iterator

_LOCK = threading.Lock()
_DEPTH = 0
_SAVED = None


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
        yield
    finally:
        with _LOCK:
            _DEPTH -= 1
            if _DEPTH == 0:
                sys.stdout = _SAVED
                _SAVED = None
