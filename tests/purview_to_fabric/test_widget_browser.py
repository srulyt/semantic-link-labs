"""The real widget in jsdom against a real controller (optional: needs node and jsdom)."""

import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


def _jsdom_available(node: str) -> bool:
    env = dict(os.environ)
    probe = (
        "require(process.env.JSDOM_HOME ? require('path').join(process.env.JSDOM_HOME, "
        "'node_modules', 'jsdom') : 'jsdom')"
    )
    return (
        subprocess.run(
            [node, "-e", probe], capture_output=True, env=env, cwd=ROOT, timeout=60
        ).returncode
        == 0
    )


def test_ux_regressions_in_the_real_widget():
    node = shutil.which("node")
    if node is None or not _jsdom_available(node):
        pytest.skip("node with jsdom is not available (set JSDOM_HOME)")
    result = subprocess.run(
        [node, os.path.join(HERE, "js", "ux_regressions.js")],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=dict(
            os.environ, P2F_PYTHON=sys.executable, PYTHONPATH=os.path.join(ROOT, "src")
        ),
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr[-2000:]
