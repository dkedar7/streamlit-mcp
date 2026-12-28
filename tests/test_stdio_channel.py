"""Today's #292 note: a subprocess the app starts must not write into our stdout (the stdio
JSON-RPC channel, or the CLI's --json); an empty --bearer-token must not mean "no auth"; and
the missing-file error must describe how a relative path actually resolves."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ENTRY = "from streamlit_mcp.cli import _cli; _cli()"
APP = str(Path(__file__).parent / "apps" / "sample_app.py")
# The child writes with no trailing newline, so it would be glued to our next line.
NOISY = (
    "import streamlit as st, subprocess, sys\n"
    "subprocess.run([sys.executable, '-c', \"import sys; sys.stdout.write('done')\"])\n"
    "st.text_input('Name')\n"
)


@pytest.fixture
def noisy_app(tmp_path):
    p = tmp_path / "noisy.py"
    p.write_text(NOISY, encoding="utf-8")
    return str(p)


def _env():
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def test_cli_json_stays_parseable_when_the_app_runs_a_subprocess(noisy_app):
    r = subprocess.run([sys.executable, "-c", ENTRY, "inspect", noisy_app, "--json"],
                       capture_output=True, text=True, encoding="utf-8", env=_env(),
                       timeout=180)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)  # old code: "done{..." -> JSONDecodeError
    assert [w["label"] for w in out["widgets"]] == ["Name"]
    assert "done" in r.stderr


def test_stdio_serve_keeps_the_channel_clean_for_a_real_client(noisy_app, tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    errlog = tmp_path / "server.err"

    async def session():
        params = StdioServerParameters(command=sys.executable,
                                       args=["-c", ENTRY, "serve", noisy_app], env=_env())
        with open(errlog, "w", encoding="utf-8") as err:
            async with stdio_client(params, errlog=err) as (r, w):
                async with ClientSession(r, w) as s:
                    await asyncio.wait_for(s.initialize(), 120)
                    for attempt in range(3):  # a cold AppTest run can time out (#142)
                        res = await asyncio.wait_for(s.call_tool("get_layout", {}), 120)
                        if not res.isError:
                            return json.loads(res.content[0].text)
                    raise AssertionError(res.content[0].text)

    layout = asyncio.run(session())
    assert [w["label"] for w in layout["widgets"]] == ["Name"]
    assert "done" in errlog.read_text(encoding="utf-8")


@pytest.mark.parametrize("cmd", [["serve", APP, "--transport", "http", "--port", "0"],
                                 ["config", APP, "--transport", "http"]])
@pytest.mark.parametrize("token", ["", "  "])
def test_an_empty_literal_bearer_token_refuses(cmd, token, capsys, monkeypatch):
    """`--bearer-token "$TOKEN"` with TOKEN unset must not start (or configure) an
    unauthenticated server; --bearer-token-env already refuses an empty variable."""
    import streamlit_mcp.server as server
    from streamlit_mcp.cli import main
    started = []
    monkeypatch.setattr(server, "serve", lambda *a, **k: started.append(k))
    assert main([*cmd, "--bearer-token", token]) == 1
    captured = capsys.readouterr()
    assert not started and captured.out == ""
    assert "--bearer-token is empty" in captured.err


def test_the_missing_file_error_describes_cwd_resolution(capsys, tmp_path, monkeypatch):
    from streamlit_mcp.cli import main
    monkeypatch.chdir(tmp_path)
    assert main(["inspect", "missing.py"]) == 1
    err = capsys.readouterr().err
    assert str(tmp_path / "missing.py") in err
    assert "resolved against the current directory" in err
    assert "calls AppTest.from_file" not in err
