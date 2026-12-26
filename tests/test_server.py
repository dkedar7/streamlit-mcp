"""U4 tests — server tool handlers, session-id derivation, transport validation, build."""

from __future__ import annotations

from pathlib import Path

import pytest

from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime
from streamlit_mcp.server import (
    TOOL_NAMES,
    _derive_session_id,
    _validate_transport,
    build_server,
    core_tool_handlers,
)

APP = str(Path(__file__).parent / "apps" / "sample_app.py")
SEMANTIC_APP = str(Path(__file__).parent / "apps" / "semantic_app.py")


# --- 0.3.3 #26: read-only blocks a @mcp_tool over MCP; the tool is still exposed with its schema ---
def test_semantic_tool_blocked_read_only_over_mcp():
    import asyncio

    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from streamlit_mcp.decorator import clear_registry
    from streamlit_mcp.guardrails import Guardrails
    from streamlit_mcp.server import _load_app_semantic_tools

    async def run():
        clear_registry()
        _load_app_semantic_tools(SEMANTIC_APP)
        async with Client(build_server(SEMANTIC_APP)) as c:  # no guard -> exposed + runs
            names = {t.name for t in await c.list_tools()}
            assert "reset_all" in names
            ok = await c.call_tool("reset_all", {})
            assert "ok" in ok.content[0].text
        clear_registry()
        _load_app_semantic_tools(SEMANTIC_APP)
        async with Client(build_server(SEMANTIC_APP, guard=Guardrails(read_only=True))) as c:
            with pytest.raises(ToolError, match="read-only"):
                await c.call_tool("reset_all", {})

    try:
        asyncio.run(run())
    finally:
        from streamlit_mcp.decorator import clear_registry as _cr
        _cr()


def test_widget_write_reports_only_a_new_app_exception(tmp_path):
    import asyncio

    from fastmcp import Client

    app = tmp_path / "crash_on_write.py"
    app.write_text(
        'import streamlit as st\n'
        'crash = st.button("Crash", key="crash")\n'
        'value = st.number_input("Number", value=1, key="number")\n'
        'if crash or value == 0:\n'
        '    raise ValueError("synthetic app failure")\n',
        encoding="utf-8",
    )

    async def run():
        async with Client(build_server(str(app))) as client:
            async def call(tool, args):
                result = await client.call_tool(tool, args)
                assert not result.is_error
                return result.structured_content

            broken = await call("set_widget", {"identifier": "number", "value": 0})
            assert broken["exception"] == "synthetic app failure"
            assert broken["introduced_exception"] is True

            read = await call("read_output", {})
            assert read["exception"] == broken["exception"]
            assert "introduced_exception" not in read

            still_broken = await call("click", {"identifier": "crash"})
            assert still_broken["exception"] == broken["exception"]
            assert still_broken["introduced_exception"] is False

            recovered = await call("set_widget", {"identifier": "number", "value": 1})
            assert recovered["exception"] is None
            assert recovered["introduced_exception"] is False

            clicked = await call("click", {"identifier": "crash"})
            assert clicked["exception"] == broken["exception"]
            assert clicked["introduced_exception"] is True

    asyncio.run(run())


def _engine():
    rt = AppTestRuntime(APP)
    rt.run()
    return Engine(rt, app_path=APP)


def test_handlers_cover_all_tool_names():
    handlers = core_tool_handlers(_engine())
    assert set(handlers) == set(TOOL_NAMES)


def test_compile_error_is_reported_until_the_app_is_fixed(tmp_path):
    app = tmp_path / "broken.py"
    app.write_text("if True:\npass\n", encoding="utf-8")
    rt = AppTestRuntime(str(app))
    rt.run()
    handlers = core_tool_handlers(Engine(rt, app_path=str(app)))
    error = handlers["read_output"]()["exception"]
    assert error and "IndentationError" in error and "line 2" in error
    assert handlers["get_layout"]()["exception"] == error

    # A healthy app that renders nothing has the same empty element tree.
    app.write_text("pass\n", encoding="utf-8")
    rt.run()
    assert handlers["read_output"]()["exception"] is None
    assert "exception" not in handlers["get_layout"]()


def test_handlers_drive_app():
    """AE1 via the registered tool handlers."""
    handlers = core_tool_handlers(_engine())
    out = handlers["set_widget"]("Name", "agent")
    assert any("Hello, agent!" == o["text"] for o in out["outputs"])
    handlers["click"]("Save")
    assert handlers["get_state"]()["saves"] == 1
    assert len(handlers["list_widgets"]()["widgets"]) == 10


def test_derive_session_id():
    class Ctx:
        session_id = "abc"
    assert _derive_session_id(Ctx()) == "abc"
    assert _derive_session_id(None) == "default"
    assert _derive_session_id(object()) == "default"


def test_validate_transport():
    for t in ("stdio", "http", "sse"):
        assert _validate_transport(t) == t
    with pytest.raises(ValueError):
        _validate_transport("carrier-pigeon")


def test_build_server_smoke():
    from fastmcp import FastMCP
    mcp = build_server(APP)
    assert isinstance(mcp, FastMCP)
