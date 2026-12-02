"""Python end of the live browser check: a real controller on the offline fakes, driven
over stdin/stdout by ``live.js`` (protocol lines start with ``@@``)."""

import builtins
import json
import os
import sys
import tempfile

_print = builtins.print
# Keep stdout for the protocol.
builtins.print = lambda *a, **k: _print(*a, **dict(k, file=sys.stderr))

from tests.purview_to_fabric.test_decide import _controller  # noqa: E402
from sempy_labs.migration._purview_to_fabric import _widget  # noqa: E402


class Recorder:
    """The widget's traits, recording which ones each action changed."""

    def __init__(self, values):
        object.__setattr__(self, "changed", set())
        for key, value in values.items():
            object.__setattr__(self, key, value)

    def __setattr__(self, name, value):
        self.changed.add(name)
        object.__setattr__(self, name, value)


def emit(message):
    sys.stdout.write("@@" + json.dumps(message, default=str) + "\n")
    sys.stdout.flush()


def main():
    controller, widget, *_ = _controller()
    recorder = Recorder({k: v for k, v in vars(widget).items() if k != "sent"})
    controller.widget = recorder
    controller.handle({"action": "view", "view": "groups", "queue": "needs"})
    traits = {k: v for k, v in vars(recorder).items() if k != "changed"}
    traits["tab"] = "connect"
    path = os.path.join(tempfile.mkdtemp(prefix="p2f-live-"), "widget.mjs")
    with open(path, "w", encoding="utf-8") as f:
        f.write(_widget._WIDGET_JS)
    emit({"type": "esm", "path": path})
    emit({"type": "traits", "traits": traits})
    for line in sys.stdin:
        recorder.changed.clear()
        controller.handle(json.loads(line))
        emit(
            {
                "type": "traits",
                "traits": {k: getattr(recorder, k) for k in recorder.changed},
            }
        )


if __name__ == "__main__":
    main()
