"""get_server_config: the agent's view of the limits the serve banner shows (#241)."""
import asyncio
import json

import pytest
from fastmcp import Client

from streamlit_mcp.cli import main
from streamlit_mcp.decorator import clear_registry, mcp_tool
from streamlit_mcp.guardrails import Guardrails
from streamlit_mcp.server import build_server


@pytest.fixture
def app(tmp_path):
    p = tmp_path / "app.py"
    p.write_text("import streamlit as st\nst.text_input('Name', key='name')\nst.write('hi')\n")
    return str(p)


def _config(server):
    async def go():
        async with Client(server) as c:
            tools = {t.name: t for t in await c.list_tools()}
            return ((await c.call_tool("get_server_config", {})).structured_content, tools,
                    c.initialize_result.instructions)
    return asyncio.run(go())


def test_no_limits(app):
    conf, tools, instructions = _config(build_server(app))
    assert conf == {"read_only": False, "allow_list": None, "redacted_keys": [],
                    "user_keys": None, "context_keys": None, "set_user": False}
    assert tools["get_server_config"].annotations.readOnlyHint is True
    assert "get_server_config" in instructions


def test_limits_are_named_and_secrets_are_not(app):
    guard = Guardrails(allow_list={"Name"}, redact_keys={"tok"}, bearer_token="BEARER-S3CRET")
    conf, _, instructions = _config(build_server(
        app, guard=guard, user={"email": "a@x.com", "tokens": {"access": "USER-S3CRET"}},
        context={"locale": "fr-FR"}))
    assert conf == {"read_only": False, "allow_list": ["Name"], "redacted_keys": ["tok"],
                    "user_keys": ["email", "tokens"], "context_keys": ["locale"],
                    "set_user": False}
    assert "S3CRET" not in json.dumps(conf) + instructions


@pytest.mark.parametrize("guard, on", [
    (None, True), (Guardrails(read_only=True), False), (Guardrails(allow_list={"Name"}), False),
    (Guardrails(allow_list={"set_user"}), True)])
def test_set_user_is_reported_as_the_guard_leaves_it(app, guard, on):
    assert _config(build_server(app, guard=guard, allow_set_user=True))[0]["set_user"] is on


def test_the_apps_own_set_user_tool_is_not_replaced(app):
    clear_registry()
    try:
        @mcp_tool
        def set_user():
            """The app's."""
        build_server(app)  # fine without the flag
        with pytest.raises(ValueError, match="already defines"):
            build_server(app, allow_set_user=True)
    finally:
        clear_registry()


def test_read_prints_session_state(app, capsys):
    """#149: --read's text form dropped a field that its --json form and MCP both carry."""
    assert main(["call", app, "--set", "name=Ann", "--read"]) == 0
    out = capsys.readouterr().out
    assert "[markdown] hi" in out and "session_state:" in out and "name = 'Ann'" in out
