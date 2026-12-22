"""`streamlit-mcp check --mcp` runs the check over the MCP protocol (#275)."""

from __future__ import annotations

import json

import pytest

import streamlit_mcp
from streamlit_mcp.cli import McpEngine, check_protocol, main
from streamlit_mcp.decorator import clear_registry, mcp_tool
from streamlit_mcp.server import build_server

DRIVABLE = """
import streamlit as st
from datetime import date
st.text_input("Name", "Ann")
st.number_input("Age", value=30)
st.date_input("Day", date(2026, 1, 5))
st.multiselect("Tags", ["a", "b"], ["a"])
st.text_input("Locked", "x", disabled=True)
st.button("Go")
"""

# #83: a datetime slider reports a value that set_widget can't take back.
DT_SLIDER = """
from datetime import datetime
st.slider("DTSlider", min_value=datetime(2026, 1, 1), max_value=datetime(2026, 12, 31),
          value=datetime(2026, 6, 1))
"""

CLICKS = """
import streamlit as st
if st.button("Submit"):
    raise ValueError("handler blew up on click")
if st.button("Fine"):
    st.success("ok")
"""


def _app(tmp_path, src):
    p = tmp_path / "app.py"
    p.write_text(src, encoding="utf-8")
    return str(p)


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()


def _report(capsys):
    return json.loads(capsys.readouterr().out)


def test_check_over_mcp_passes_and_checks_the_handshake(tmp_path, capsys):
    assert main(["check", _app(tmp_path, DRIVABLE), "--mcp"]) == 0
    out = capsys.readouterr().out
    assert f"initialize     PASS  streamlit-mcp {streamlit_mcp.__version__}" in out
    assert "list_tools     PASS  6 tools" in out
    assert "All 4 settable widgets accept the value they report over MCP." in out


def test_mcp_results_match_the_engine_check(tmp_path, capsys):
    app = _app(tmp_path, DRIVABLE + DT_SLIDER)
    assert main(["check", app, "--json"]) == 1
    engine = _report(capsys)
    assert main(["check", app, "--json", "--mcp"]) == 1
    over_mcp = _report(capsys)
    def status(rep):
        return {r["identifier"]: r["status"] for r in rep["results"]}

    assert status(over_mcp) == status(engine)
    assert status(over_mcp)["DTSlider"] == "fail"  # #83, seen through the protocol too
    assert {r["check"]: r["status"] for r in over_mcp["protocol"]} == {
        "initialize": "pass", "list_tools": "pass"}
    assert "protocol" not in engine  # the default report is unchanged


def test_a_tool_serve_cannot_register_fails_only_over_mcp(tmp_path, capsys):
    src = ('import streamlit as st\nfrom streamlit_mcp import mcp_tool\n'
           'st.text_input("Name", "a")\n'
           '@mcp_tool\ndef tally(*names: str) -> int:\n    """Count."""\n    return len(names)\n')
    app = _app(tmp_path, src)
    assert main(["check", app]) == 0  # the Engine path never builds the server
    capsys.readouterr()
    assert main(["check", app, "--mcp"]) == 1
    err = capsys.readouterr().err
    assert "couldn't build the MCP server" in err and "*args" in err


def test_read_only_tool_is_advertised_with_its_hint(tmp_path, capsys):
    src = ('import streamlit as st\nfrom streamlit_mcp import mcp_tool\n'
           'st.text_input("Name", "a")\n'
           '@mcp_tool(read_only=True)\ndef summary() -> dict:\n    """Sum."""\n'
           '    return {}\n')
    assert main(["check", _app(tmp_path, src), "--mcp", "--json"]) == 0
    (_, tools) = _report(capsys)["protocol"]
    assert tools == {"check": "list_tools", "status": "pass", "detail": "7 tools"}


def test_a_tool_missing_from_list_tools_fails_the_handshake(tmp_path):
    server = build_server(_app(tmp_path, DRIVABLE))

    @mcp_tool
    def late() -> int:  # registered after the server was built, so never advertised
        """Late."""
        return 1

    eng = McpEngine(server)
    try:
        rows = {r["check"]: r for r in check_protocol(eng)}
    finally:
        eng.close()
    assert rows["initialize"]["status"] == "pass"
    assert rows["list_tools"]["status"] == "fail"
    assert "late is not advertised" in rows["list_tools"]["detail"]


def test_a_version_mismatch_fails_the_handshake(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(streamlit_mcp, "__version__", "0.0.0-other")
    assert main(["check", _app(tmp_path, DRIVABLE), "--mcp"]) == 1
    out = capsys.readouterr().out
    assert "initialize     FAIL  server says streamlit-mcp" in out
    assert "expected streamlit-mcp 0.0.0-other" in out
    assert "The MCP handshake check failed." in out


def test_click_over_mcp(tmp_path, capsys):
    assert main(["check", _app(tmp_path, CLICKS), "--mcp", "--click", "--json"]) == 1
    rows = {r["identifier"]: r for r in _report(capsys)["results"]}
    assert rows["Submit"]["status"] == "fail" and "handler blew up" in rows["Submit"]["detail"]
    assert rows["Fine"]["status"] == "pass"


def test_each_click_over_mcp_gets_its_own_session(tmp_path, capsys):
    src = ('import streamlit as st\n'
           'if st.button("Arm"):\n    st.session_state.armed = True\n'
           'if st.button("Fire") and st.session_state.get("armed"):\n'
           '    raise RuntimeError("carried over")\n')
    assert main(["check", _app(tmp_path, src), "--mcp", "--click", "--json"]) == 0
    assert {r["status"] for r in _report(capsys)["results"]} == {"pass"}


def test_check_over_mcp_honors_user(tmp_path, capsys):
    src = ('import streamlit as st\n'
           'if st.user.get("is_logged_in"):\n    st.text_input("Secret", "s")\n')
    assert main(["check", _app(tmp_path, src), "--mcp", "--user", "is_logged_in=true",
                 "--json"]) == 0
    assert [r["identifier"] for r in _report(capsys)["results"]] == ["Secret"]
