"""`streamlit-mcp call --mcp` runs the call sequence over the MCP protocol (#277)."""

from __future__ import annotations

import json

import pytest

from streamlit_mcp.cli import main
from streamlit_mcp.decorator import clear_registry

TOOLS = '''
import datetime
import streamlit as st
from streamlit_mcp import mcp_tool

@mcp_tool
def summary():
    """A set and a datetime."""
    return {"tags": {"a"}, "when": datetime.datetime(2026, 5, 20, 9, 30)}

@mcp_tool
def add(a: int, b: int) -> int:
    """Add."""
    return a + b

@mcp_tool
def greet(name: str) -> str:
    """Greet."""
    return f"hi {name}"

@mcp_tool
def nothing():
    """Nothing."""
    return None

@mcp_tool(read_only=True)
def peek() -> dict:
    """Read only."""
    return {"ok": True}

st.text_input("Name")
'''

COUNTER = '''
import streamlit as st
st.number_input("N", value=1)
st.session_state.token = "s3cret"
if "count" not in st.session_state:
    st.session_state.count = 0
if st.button("Inc"):
    st.session_state.count += 1
st.write(f"count {st.session_state.count}")
'''


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()


def _app(tmp_path, src):
    p = tmp_path / "app.py"
    p.write_text(src, encoding="utf-8")
    return str(p)


def _json(capsys):
    return json.loads(capsys.readouterr().out)


def test_tool_result_is_what_the_agent_receives(tmp_path, capsys):
    # The #148 case: over MCP a set arrives as a list and a datetime as ISO 8601.
    assert main(["call", _app(tmp_path, TOOLS), "--tool", "summary", "--json", "--mcp"]) == 0
    assert _json(capsys) == {"tags": ["a"], "when": "2026-05-20T09:30:00"}


def test_scalar_results_are_unwrapped(tmp_path, capsys):
    app = _app(tmp_path, TOOLS)
    assert main(["call", app, "--tool", "add", "--arg", "a=2", "--arg", "b=3", "--json",
                 "--mcp"]) == 0
    assert _json(capsys) == 5
    assert main(["call", app, "--tool", "greet", "--arg", "name=Ann", "--mcp"]) == 0
    assert capsys.readouterr().out.strip() == "hi Ann"
    assert main(["call", app, "--tool", "nothing", "--json", "--mcp"]) == 0
    assert _json(capsys) is None


def test_tool_arguments_are_validated_by_the_server(tmp_path, capsys):
    assert main(["call", _app(tmp_path, TOOLS), "--tool", "add", "--arg", "a=x", "--arg", "b=1",
                 "--mcp"]) == 1
    assert "valid integer" in capsys.readouterr().err


def test_an_unknown_tool_is_a_clean_error(tmp_path, capsys):
    assert main(["call", _app(tmp_path, TOOLS), "--tool", "nope", "--mcp"]) == 1
    err = capsys.readouterr().err
    assert "no semantic tool named 'nope'" in err and "summary" in err


def test_read_only_applies_on_the_server(tmp_path, capsys):
    app = _app(tmp_path, TOOLS)
    assert main(["call", app, "--tool", "add", "--arg", "a=1", "--arg", "b=1", "--read-only",
                 "--mcp"]) == 1
    assert "read-only" in capsys.readouterr().err
    assert main(["call", app, "--tool", "peek", "--read-only", "--json", "--mcp"]) == 0
    assert _json(capsys) == {"ok": True}
    assert main(["call", _app(tmp_path, COUNTER), "--set", "N=5", "--read-only", "--mcp"]) == 1
    assert "read-only" in capsys.readouterr().err


def test_a_drive_sequence_matches_the_engine(tmp_path, capsys):
    app = _app(tmp_path, COUNTER)
    argv = ["call", app, "--set", "N=5", "--click", "Inc", "--click", "Inc", "--read", "--state",
            "--json"]
    assert main(argv) == 0
    engine = _json(capsys)
    assert main(argv + ["--mcp"]) == 0
    over_mcp = _json(capsys)
    assert over_mcp == engine
    assert over_mcp["session_state"]["count"] == 2


def test_state_text_over_mcp(tmp_path, capsys):
    assert main(["call", _app(tmp_path, COUNTER), "--click", "Inc", "--state", "--mcp"]) == 0
    out = capsys.readouterr().out
    assert "count = 1" in out


def test_redact_applies_over_mcp(tmp_path, capsys):
    assert main(["call", _app(tmp_path, COUNTER), "--state", "--redact", "token", "--json",
                 "--mcp"]) == 0
    assert "s3cret" not in json.dumps(_json(capsys))


def test_a_refused_write_is_a_clean_error(tmp_path, capsys):
    assert main(["call", _app(tmp_path, COUNTER), "--set", "N=abc", "--mcp"]) == 1
    assert "not a valid number" in capsys.readouterr().err


def test_strict_over_mcp(tmp_path, capsys):
    src = 'import streamlit as st\nst.text_input("Name")\nraise ValueError("boom")\n'
    app = _app(tmp_path, src)
    assert main(["call", app, "--mcp"]) == 0
    assert "boom" in capsys.readouterr().out
    assert main(["call", app, "--strict", "--mcp"]) == 1


def test_user_over_mcp(tmp_path, capsys):
    src = ('import streamlit as st\n'
           'st.write("in" if st.user.get("is_logged_in") else "out")\n')
    assert main(["call", _app(tmp_path, src), "--user", "is_logged_in=true", "--mcp"]) == 0
    assert "[markdown] in" in capsys.readouterr().out


def test_a_server_that_cannot_be_built_fails_cleanly(tmp_path, capsys):
    src = ('import streamlit as st\nfrom streamlit_mcp import mcp_tool\n'
           '@mcp_tool\ndef tally(*names: str) -> int:\n    """Count."""\n    return len(names)\n')
    assert main(["call", _app(tmp_path, src), "--mcp"]) == 1
    assert "couldn't build the MCP server" in capsys.readouterr().err
