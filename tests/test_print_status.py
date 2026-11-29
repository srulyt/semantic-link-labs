import io
from contextlib import redirect_stdout

import pytest

import sempy_labs._helper_functions as helper_functions
import sempy_labs.admin._domains as domains
import sempy_labs.lakehouse._shortcuts as shortcuts
import sempy_labs._icons as icons

DOMAIN_ID = "9eba6944-daff-4441-b9b5-630ce34238fd"


class _Cp1252Console:
    """Simulates a Windows console whose stdout encoding cannot encode emoji."""

    def __init__(self):
        self._buffer = io.BytesIO()
        self.stream = io.TextIOWrapper(self._buffer, encoding="cp1252", newline="\n")

    def output(self):
        self.stream.flush()
        return self._buffer.getvalue().decode("cp1252")


@pytest.fixture
def console():
    return _Cp1252Console()


def test_print_status_replaces_unencodable_characters(console):
    with redirect_stdout(console.stream):
        helper_functions._print_status(f"{icons.green_dot} Done")

    assert console.output() == "? Done\n"


def test_print_status_keeps_utf8_output(capsys):
    helper_functions._print_status(f"{icons.green_dot} Done")

    assert capsys.readouterr().out == f"{icons.green_dot} Done\n"


def test_delete_domain_succeeds_on_cp1252_console(monkeypatch, console):
    calls = []
    monkeypatch.setattr(domains, "_base_api", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)

    with redirect_stdout(console.stream):
        domains.delete_domain("Finance")

    assert calls[0]["method"] == "delete"
    assert "'Finance' domain has been deleted" in console.output()


def test_delete_shortcut_succeeds_on_cp1252_console(monkeypatch, console):
    calls = []
    monkeypatch.setattr(shortcuts, "_base_api", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(
        shortcuts, "resolve_workspace_name_and_id", lambda workspace: ("WS", "w")
    )
    monkeypatch.setattr(
        shortcuts,
        "resolve_lakehouse_name_and_id",
        lambda lakehouse, workspace: ("LH", "l"),
    )

    with redirect_stdout(console.stream):
        shortcuts.delete_shortcut("sales")

    assert calls[0]["method"] == "delete"
    assert "'sales' shortcut" in console.output()
