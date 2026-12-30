"""`--timeout` bounds one app run (#142), and `serve` stays quiet and offline (#139)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest

from streamlit_mcp.cli import main

SLOW = "import streamlit as st, time\ntime.sleep(3)\nst.text_input('Name')\n"
SLOW_RERUN = ("import streamlit as st, time\nif st.button('Go'):\n    time.sleep(4)\n"
              "    st.write('done')\n")
FAST = "import streamlit as st\nst.text_input('Name')\n"


@pytest.fixture
def app(tmp_path):
    def write(source):
        path = tmp_path / "app.py"
        path.write_text(source, encoding="utf-8")
        return str(path)
    return write


@pytest.mark.parametrize("argv", [["inspect"], ["call", "--read"], ["check"]])
def test_a_run_past_the_limit_fails_and_names_the_flag(app, capsys, argv):
    assert main([argv[0], app(SLOW), *argv[1:], "--timeout", "1"]) == 1
    err = capsys.readouterr().err
    assert "1s limit" in err and "--timeout" in err and "AppTest" not in err


def test_the_default_leaves_room_for_a_cold_start(app, monkeypatch):
    from streamlit_mcp.runtime import AppTestRuntime
    rt = AppTestRuntime(app(FAST))
    seen = []
    real = rt.at.run
    monkeypatch.setattr(rt.at, "run", lambda *, timeout: (seen.append(timeout), real(timeout=timeout)))
    rt.run()
    assert seen == [120.0]


def test_the_limit_reaches_a_rerun_over_mcp(app):
    from fastmcp import Client
    from streamlit_mcp.server import build_server

    async def click(timeout):
        async with Client(build_server(app(SLOW_RERUN), timeout=timeout)) as client:
            await client.call_tool("list_widgets", {})
            return await client.call_tool("click", {"identifier": "Go"}, raise_on_error=False)

    slow = asyncio.run(click(2))
    assert slow.is_error and "--timeout" in slow.content[0].text
    assert not asyncio.run(click(60)).is_error


@pytest.mark.parametrize("bad", ["0", "-5", "nan", "inf"])
@pytest.mark.parametrize("command", ["serve", "config", "inspect", "call", "check"])
def test_a_limit_that_cannot_work_is_refused(app, capsys, command, bad):
    assert main([command, app(FAST), f"--timeout={bad}"]) == 1
    assert "positive number of seconds" in capsys.readouterr().err


def test_config_carries_a_changed_limit_only(app, capsys):
    path = app(FAST)
    assert main(["config", path, "--timeout", "300"]) == 0
    out = capsys.readouterr().out
    assert '"--timeout"' in out and '"300"' in out
    assert main(["config", path]) == 0
    assert "--timeout" not in capsys.readouterr().out


def test_serve_prints_its_own_status_and_not_the_fastmcp_banner(app):
    done = subprocess.run([sys.executable, "-m", "streamlit_mcp.cli", "serve", app(FAST)],
                          input="", capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONUTF8": "1"}, timeout=120)
    assert "guardrails:" in done.stderr
    assert "prefect" not in done.stderr and "Update available" not in done.stderr
    assert done.stdout == ""
