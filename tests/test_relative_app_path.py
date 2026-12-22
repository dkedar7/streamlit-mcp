"""A relative app path names a file relative to the working directory, as the README quickstart
(`streamlit-mcp serve app.py`, run from the app's directory) assumes. AppTest.from_file resolves a
relative path against its caller's file (inside site-packages), so every surface used to look for
the app there: `inspect`/`call` failed (#91), and `serve` printed a banner naming the right file
and then failed every tool call (#244).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from streamlit_mcp.decorator import clear_registry


@pytest.fixture(autouse=True)
def _fresh_registry():
    clear_registry()
    yield
    clear_registry()

APP = (
    "import streamlit as st\n"
    "from streamlit_mcp import mcp_tool\n"
    "@mcp_tool\n"
    "def ping():\n"
    "    return {'ok': True}\n"
    "st.title('Hi')\n"
    "st.text_input('Name')\n"
)


def _app_dir(tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text(APP)
    monkeypatch.chdir(tmp_path)


def test_inspect_and_call_take_a_relative_path(tmp_path, monkeypatch, capsys):
    from streamlit_mcp.cli import main
    _app_dir(tmp_path, monkeypatch)
    assert main(["inspect", "app.py", "--json"]) == 0
    assert [w["identifier"] for w in json.loads(capsys.readouterr().out)["widgets"]] == ["Name"]
    assert main(["call", "app.py", "--set", "Name=agent", "--read"]) == 0
    assert "Hi" in capsys.readouterr().out


def test_a_dot_relative_path_works_too(tmp_path, monkeypatch, capsys):
    from streamlit_mcp.cli import main
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "app.py").write_text(APP)
    monkeypatch.chdir(tmp_path)
    assert main(["inspect", "./sub/app.py", "--json"]) == 0
    assert [w["identifier"] for w in json.loads(capsys.readouterr().out)["widgets"]] == ["Name"]


def test_served_relative_path_loads_the_file_the_banner_names(tmp_path, monkeypatch):
    from fastmcp import Client

    from streamlit_mcp.server import _load_app_semantic_tools, build_server, startup_status
    _app_dir(tmp_path, monkeypatch)
    assert str(tmp_path / "app.py") in startup_status("app.py", "stdio", "127.0.0.1", 8000, None)
    _load_app_semantic_tools("app.py")  # what serve() does first, so @mcp_tool registers

    async def drive():
        async with Client(build_server("app.py")) as c:
            tools = {t.name for t in await c.list_tools()}
            res = await c.call_tool("list_widgets", {})
            return tools, res.is_error, json.loads(res.content[0].text)

    tools, is_error, widgets = asyncio.run(drive())
    assert not is_error
    assert [w["identifier"] for w in widgets["widgets"]] == ["Name"]
    assert "ping" in tools


def test_a_missing_relative_path_names_the_working_directory_path(tmp_path, monkeypatch):
    from streamlit_mcp.runtime import AppTestRuntime
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError) as err:
        AppTestRuntime("nope.py").run()
    assert str(tmp_path / "nope.py") in str(err.value)
