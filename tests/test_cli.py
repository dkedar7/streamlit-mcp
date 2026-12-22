"""U6 tests — the human-first CLI and parity with the engine/MCP path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from streamlit_mcp.cli import _parse_value, _split_assignment, build_parser, main
from streamlit_mcp.decorator import clear_registry

APP = str(Path(__file__).parent / "apps" / "sample_app.py")
SEMANTIC_APP = str(Path(__file__).parent / "apps" / "semantic_app.py")
RAISES_APP = str(Path(__file__).parent / "apps" / "raises_app.py")


@pytest.fixture(autouse=True)
def _clean_registry():
    # The @mcp_tool registry is process-global; keep CLI tests from leaking into each other.
    clear_registry()
    yield
    clear_registry()


def _run(argv):
    return main(argv)


def test_inspect_json_lists_widgets(capsys):
    assert _run(["inspect", APP, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["widgets"]) == 10


def test_call_set_and_read_parity(capsys):
    """AE4: the CLI runs the same set->read sequence an agent does, same result."""
    assert _run(["call", APP, "--set", "Name=agent", "--read"]) == 0
    assert "Hello, agent!" in capsys.readouterr().out


def test_call_click_and_state(capsys):
    assert _run(["call", APP, "--set", "Name=agent", "--click", "Save", "--state"]) == 0
    out = capsys.readouterr().out
    assert "saves = 1" in out
    assert "'agent'" in out  # name applied


@pytest.mark.parametrize("mode", [[], ["--mcp"]], ids=["direct", "mcp"])
@pytest.mark.parametrize("actions, expected", [
    (["--click", "Clear", "--set", "Name=after"], "after"),
    (["--set", "Name=before", "--click", "Clear"], ""),
    (["--set", "Name=before", "--click", "Clear", "--set", "Name=after"], "after"),
])
def test_call_preserves_widget_action_order(tmp_path, capsys, mode, actions, expected):
    app = tmp_path / "ordered_app.py"
    app.write_text(
        'import streamlit as st\n'
        'if st.button("Clear"):\n'
        '    st.session_state["name"] = ""\n'
        'st.text_input("Name", key="name")\n'
    )
    assert _run(["call", str(app), *mode, *actions, "--state", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == expected


def test_call_typed_values(capsys):
    # JSON-typed values: bool for checkbox, int for number, list for multiselect
    assert _run(["call", APP, "--set", "Agree=true", "--set", "Age=41",
                 "--set", 'Tags=["a","b"]', "--state"]) == 0
    out = capsys.readouterr().out
    assert "'agree': True" in out or "True" in out


def test_read_only_blocks_via_cli(capsys):
    rc = _run(["call", APP, "--read-only", "--set", "Name=x"])
    assert rc == 1
    assert "read-only" in capsys.readouterr().err


def test_allow_list_blocks_via_cli(capsys):
    rc = _run(["call", APP, "--allow", "Name", "--set", "Level=3"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "allow-list" in err


def test_allow_list_permits_listed(capsys):
    assert _run(["call", APP, "--allow", "Name", "--set", "Name=ok", "--read"]) == 0
    assert "Hello, ok!" in capsys.readouterr().out


def test_bad_set_format_errors(capsys):
    assert _run(["call", APP, "--set", "noequals"]) == 1


def test_parse_value_types():
    assert _parse_value("true") is True
    assert _parse_value("41") == 41
    assert _parse_value("green") == "green"
    assert _parse_value('["a","b"]') == ["a", "b"]


def test_split_assignment():
    assert _split_assignment("Name=agent") == ("Name", "agent")
    assert _split_assignment("Age=41") == ("Age", 41)


def test_serve_transport_choices():
    # argparse rejects an invalid transport with SystemExit(2)
    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", APP, "--transport", "pigeon"])


# --- 0.3.1 #21: @mcp_tool semantic tools are reachable from the CLI (human<->agent parity) ---
def test_inspect_lists_semantic_tool(capsys):
    assert _run(["inspect", SEMANTIC_APP]) == 0
    out = capsys.readouterr().out
    assert "tools:" in out and "reset_all" in out


def test_inspect_json_includes_tools(capsys):
    assert _run(["inspect", SEMANTIC_APP, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [t["name"] for t in data.get("tools", [])] == ["reset_all"]


@pytest.mark.parametrize("extra", [[], ["--json"]], ids=["text", "json"])
def test_semantic_tool_return_serialization_matches_mcp(capsys, tmp_path, extra):
    import asyncio

    from fastmcp import Client

    from streamlit_mcp.server import _load_app_semantic_tools, build_server

    app = tmp_path / "semantic_results.py"
    app.write_text(
        "from datetime import datetime, timezone\n"
        "from decimal import Decimal\n"
        "from streamlit_mcp import mcp_tool\n"
        "@mcp_tool\n"
        "def report():\n"
        "    return {'tags': {'x'}, 'when': datetime(2024, 1, 1, 12, tzinfo=timezone.utc),\n"
        "            'price': Decimal('9.99'), 'count': 3, 'title': 'ok'}\n",
        encoding="utf-8",
    )
    _load_app_semantic_tools(str(app))

    async def call_mcp():
        async with Client(build_server(str(app))) as client:
            return (await client.call_tool("report", {})).structured_content

    payload = asyncio.run(call_mcp())
    assert payload["tags"] == ["x"]
    assert "T" in payload["when"]
    assert _run(["call", str(app), "--tool", "report", *extra]) == 0
    assert json.loads(capsys.readouterr().out) == payload


def test_call_invokes_semantic_tool(capsys):
    assert _run(["call", SEMANTIC_APP, "--tool", "reset_all"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True}


@pytest.mark.parametrize("mode", [[], ["--mcp"]], ids=["direct", "mcp"])
def test_call_awaits_async_semantic_tool(capsys, mode):
    app = str(Path(__file__).parent / "apps" / "async_semantic_app.py")
    assert _run(["call", app, *mode, "--tool", "compute_total",
                 "--arg", "label=sample", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"label": "sample", "total": 42}


def test_call_reports_async_semantic_tool_error(capsys):
    app = str(Path(__file__).parent / "apps" / "async_semantic_app.py")
    assert _run(["call", app, "--tool", "compute_total", "--arg", "label=fail"]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "cannot compute total" in out.err


def test_call_unknown_tool_errors(capsys):
    assert _run(["call", SEMANTIC_APP, "--tool", "nope"]) == 1
    assert "no semantic tool" in capsys.readouterr().err


def test_inspect_without_tools_has_no_tools_section(capsys):
    # an app with no @mcp_tool must not show a tools section (registry stays clean)
    assert _run(["inspect", APP]) == 0
    assert "tools:" not in capsys.readouterr().out


# --- 0.3.3 #26: read-only / allow-list gate `call --tool` ---
def test_call_tool_blocked_read_only(capsys):
    assert _run(["call", SEMANTIC_APP, "--read-only", "--tool", "reset_all"]) == 1
    assert "read-only" in capsys.readouterr().err


def test_call_tool_blocked_by_allow_list(capsys):
    assert _run(["call", SEMANTIC_APP, "--allow", "Name", "--tool", "reset_all"]) == 1
    assert "allow-list" in capsys.readouterr().err


def test_call_tool_permitted_when_allow_listed(capsys):
    assert _run(["call", SEMANTIC_APP, "--allow", "reset_all", "--tool", "reset_all"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True}


# --- 0.3.3 #27: an app exception must not corrupt stdout / --json ---
def test_json_stays_clean_when_app_raises(capsys):
    assert _run(["inspect", RAISES_APP, "--json"]) == 0
    json.loads(capsys.readouterr().out)                     # valid JSON, no traceback on stdout


def test_call_read_json_clean_and_surfaces_exception(capsys):
    assert _run(["call", RAISES_APP, "--read", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)              # stdout is valid JSON
    assert data.get("exception") and "kaboom" in data["exception"]


# --- 0.2.3 #15: inspect on a missing/unloadable app prints a clean error, not a traceback ---
def test_inspect_missing_file_clean_error(capsys):
    rc = _run(["inspect", "does_not_exist_xyz.py"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and err.strip()   # a clean one-liner, no traceback


def test_inspect_missing_file_json_clean_error(capsys):
    rc = _run(["inspect", "does_not_exist_xyz.py", "--json"])
    assert rc == 1
    assert "Traceback" not in capsys.readouterr().err
