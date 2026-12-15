"""`@mcp_tool(read_only=True)` survives --read-only; unmarked tools stay blocked (#268)."""

from __future__ import annotations

import asyncio
import json

import pytest

from streamlit_mcp.cli import main
from streamlit_mcp.decorator import clear_registry, mcp_tool, registered_semantic_tools

APP = '''
import streamlit as st
from streamlit_mcp import mcp_tool

@mcp_tool(read_only=True)
def list_reports():
    """Names of the available reports."""
    return {"reports": ["q1", "q2"]}

@mcp_tool
def wipe_everything():
    """A mutating action."""
    return {"wiped": True}

st.text_input("Name", key="n")
'''


@pytest.fixture(autouse=True)
def _clean():
    clear_registry()
    yield
    clear_registry()


@pytest.fixture
def app(tmp_path):
    p = tmp_path / "app.py"
    p.write_text(APP, encoding="utf-8")
    return str(p)


def test_the_flag_defaults_to_a_write():
    @mcp_tool
    def a():
        """a"""

    @mcp_tool(read_only=True)
    def b():
        """b"""

    assert {s.name: s.read_only for s in registered_semantic_tools()} == {"a": False, "b": True}


def test_the_flag_must_be_a_bool():
    with pytest.raises(TypeError, match="read_only"):
        mcp_tool(read_only="yes")


def test_cli_read_only_allows_only_the_declared_tool(app, capsys):
    assert main(["call", app, "--read-only", "--tool", "list_reports", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"reports": ["q1", "q2"]}
    assert main(["call", app, "--read-only", "--tool", "wipe_everything"]) == 1
    assert "read-only" in capsys.readouterr().err


def test_allow_list_still_gates_a_read_only_tool(app, capsys):
    assert main(["call", app, "--allow", "Name", "--tool", "list_reports"]) == 1
    assert "allow-list" in capsys.readouterr().err
    assert main(["call", app, "--read-only", "--allow", "list_reports",
                 "--tool", "list_reports"]) == 0


def test_inspect_shows_the_classification(app, capsys):
    assert main(["inspect", app, "--json"]) == 0
    tools = {t["name"]: t["read_only"] for t in json.loads(capsys.readouterr().out)["tools"]}
    assert tools == {"list_reports": True, "wipe_everything": False}
    assert main(["inspect", app]) == 0
    out = capsys.readouterr().out
    assert "list_reports" in next(ln for ln in out.splitlines() if "[read-only]" in ln)
    assert "[read-only]" not in next(ln for ln in out.splitlines() if "wipe_everything" in ln)


def test_mcp_read_only_server(app):
    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from streamlit_mcp.guardrails import Guardrails
    from streamlit_mcp.server import _load_app_semantic_tools, build_server

    async def run():
        _load_app_semantic_tools(app)
        async with Client(build_server(app, guard=Guardrails(read_only=True))) as c:
            hints = {t.name: (t.annotations.readOnlyHint if t.annotations else None)
                     for t in await c.list_tools()}
            assert hints["list_reports"] is True
            assert not hints["wipe_everything"]
            r = await c.call_tool("list_reports", {})
            assert json.loads(r.content[0].text) == {"reports": ["q1", "q2"]}
            with pytest.raises(ToolError, match="read-only"):
                await c.call_tool("wipe_everything", {})
            with pytest.raises(ToolError, match="read-only"):
                await c.call_tool("set_widget", {"identifier": "n", "value": "x"})

    asyncio.run(run())
