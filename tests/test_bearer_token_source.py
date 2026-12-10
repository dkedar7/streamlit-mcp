"""serve reads the bearer token from an env var or a file, keeping it out of argv (#253)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

APP = str(Path(__file__).parent / "apps" / "sample_app.py")


@pytest.fixture
def served(monkeypatch):
    """Run `streamlit-mcp serve` with the server stubbed out; returns the guard it would use."""
    import streamlit_mcp.server as server
    seen: dict = {}
    monkeypatch.setattr(server, "serve", lambda app, **kw: seen.update(kw))

    def run(*argv):
        from streamlit_mcp.cli import main
        seen.clear()
        code = main(["serve", APP, "--transport", "http", *argv])
        return code, seen.get("guard")
    return run


def test_the_token_comes_from_the_named_env_var(served, monkeypatch):
    monkeypatch.setenv("MY_MCP_TOKEN", "  SEKRET \n")
    code, guard = served("--bearer-token-env", "MY_MCP_TOKEN")
    assert code == 0 and guard.bearer_token == "SEKRET"


def test_the_token_comes_from_the_first_line_of_a_file(served, tmp_path):
    f = tmp_path / "token"
    f.write_text("SEKRET\nignored\n", encoding="utf-8")
    code, guard = served("--bearer-token-file", str(f))
    assert code == 0 and guard.bearer_token == "SEKRET"


def test_the_literal_flag_still_works(served):
    code, guard = served("--bearer-token", "SEKRET")
    assert code == 0 and guard.bearer_token == "SEKRET"


@pytest.mark.parametrize("setup, argv, msg", [
    (None, ["--bearer-token-env", "UNSET_MCP_TOKEN"], "UNSET_MCP_TOKEN: that environment variable"),
    ("", ["--bearer-token-env", "EMPTY_MCP_TOKEN"], "EMPTY_MCP_TOKEN: that environment variable"),
    (None, ["--bearer-token-file", "no/such/token"], "can't read it"),
    (None, ["--bearer-token", "A", "--bearer-token-env", "X"], "pass only one of"),
])
def test_a_missing_or_ambiguous_source_refuses_to_start(served, monkeypatch, capsys,
                                                         setup, argv, msg):
    """A named source that yields no token must not start an unauthenticated server."""
    monkeypatch.delenv("UNSET_MCP_TOKEN", raising=False)
    monkeypatch.setenv("EMPTY_MCP_TOKEN", "  ")
    code, guard = served(*argv)
    assert code == 1 and guard is None
    assert msg in capsys.readouterr().err


def test_an_empty_token_file_refuses_to_start(served, tmp_path, capsys):
    f = tmp_path / "token"
    f.write_text("\n", encoding="utf-8")
    code, guard = served("--bearer-token-file", str(f))
    assert code == 1 and guard is None
    assert "first line is empty" in capsys.readouterr().err


def test_an_env_token_allows_a_non_loopback_host_and_401s_without_it(monkeypatch):
    """The env token feeds the same guard: fail-closed bind check and real 401 enforcement."""
    from starlette.testclient import TestClient

    import streamlit_mcp.server as server
    from streamlit_mcp.cli import main
    monkeypatch.setenv("MY_MCP_TOKEN", "SEKRET")
    built: dict = {}
    real_build = server.build_server

    def fake_build(app, **kw):
        built["mcp"] = real_build(app, **kw)

        class Stub:
            def run(self, **_):
                pass
        return Stub()
    monkeypatch.setattr(server, "build_server", fake_build)
    assert main(["serve", APP, "--transport", "http", "--host", "0.0.0.0",
                 "--bearer-token-env", "MY_MCP_TOKEN"]) == 0
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}}}
    hdr = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    with TestClient(built["mcp"].http_app(path="/mcp", json_response=True)) as c:
        assert c.post("/mcp", json=body, headers=hdr).status_code == 401
        ok = c.post("/mcp", json=body, headers={**hdr, "Authorization": "Bearer SEKRET"})
        assert ok.status_code != 401


def test_the_token_is_not_in_the_process_args_or_the_banner(tmp_path):
    """The point of #253: the secret never reaches argv, and serve's banner doesn't print it."""
    import os
    env = {**os.environ, "MY_MCP_TOKEN": "SEKRET-253", "PYTHONIOENCODING": "utf-8"}
    argv = [sys.executable, "-c", "import sys; from streamlit_mcp.cli import main; "
            "sys.exit(main(sys.argv[1:]))", "serve", APP, "--transport", "http",
            "--port", "0", "--bearer-token-env", "MY_MCP_TOKEN"]
    p = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8")
    try:
        banner = ""
        for _ in range(40):
            line = p.stderr.readline()
            banner += line
            if "auth:" in line or not line:
                break
    finally:
        p.kill()
        p.communicate(timeout=30)
    assert "SEKRET-253" not in " ".join(argv)
    assert "bearer token required" in banner
    assert "SEKRET-253" not in banner
