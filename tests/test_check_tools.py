"""`streamlit-mcp check` calls the app's `@mcp_tool` tools (#287).

A crashing read-only tool used to pass check at exit 0 while `call --tool` crashed on it.
"""

from __future__ import annotations

import json

import pytest

from streamlit_mcp.cli import check_tools, main
from streamlit_mcp.decorator import clear_registry, mcp_tool

CRASH = """
import streamlit as st
from streamlit_mcp import mcp_tool

@mcp_tool(read_only=True)
def summary():
    \"\"\"Return a summary (but it crashes).\"\"\"
    raise RuntimeError("semantic tool is broken")

st.text_input("Name", key="name")
"""

MIXED = """
import streamlit as st
from streamlit_mcp import mcp_tool

@mcp_tool(read_only=True)
def ok() -> dict:
    return {"n": 1}

@mcp_tool(read_only=True)
def wrong_type() -> int:
    return "not an int"

@mcp_tool(read_only=True)
def needs(x: int) -> int:
    return x

@mcp_tool(read_only=True)
def defaulted(x: int = 3) -> int:
    return x

@mcp_tool
def write_crash():
    raise ValueError("write broke")

@mcp_tool(read_only=True)
async def aboom():
    raise KeyError("async broke")

st.text_input("Name", key="name")
"""

HEALTHY = """
import streamlit as st
from streamlit_mcp import mcp_tool

@mcp_tool(read_only=True)
def summary() -> dict:
    return {"rows": 3}

@mcp_tool
def reset():
    return "done"

st.text_input("Name", key="name")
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


def _tools(capsys):
    return {r["name"]: r for r in json.loads(capsys.readouterr().out)["tools"]}


@pytest.mark.parametrize("flags", [[], ["--mcp"]])
def test_a_crashing_read_only_tool_fails_check(tmp_path, capsys, flags):
    assert main(["check", _app(tmp_path, CRASH), *flags]) == 1
    out = capsys.readouterr().out
    assert "mcp_tool      summary        FAIL" in out
    assert "semantic tool is broken" in out
    assert "1 of 1 called @mcp_tool tools raised" in out


@pytest.mark.parametrize("flags", [[], ["--mcp"]])
def test_json_carries_a_tools_list(tmp_path, capsys, flags):
    assert main(["check", _app(tmp_path, CRASH), "--json", *flags]) == 1
    row = _tools(capsys)["summary"]
    assert row["read_only"] is True and row["status"] == "fail"
    assert row["detail"].startswith("raised ") and "semantic tool is broken" in row["detail"]


def test_write_tools_need_click_and_required_args_are_skipped(tmp_path, capsys):
    app = _app(tmp_path, MIXED)
    assert main(["check", app, "--json"]) == 1
    rows = _tools(capsys)
    assert rows["ok"]["status"] == "pass"
    assert rows["defaulted"]["status"] == "pass"  # a parameter with a default is fine
    assert rows["needs"]["status"] == "skip" and "x" in rows["needs"]["detail"]
    assert rows["write_crash"]["status"] == "skip" and "--click" in rows["write_crash"]["detail"]
    assert rows["aboom"]["status"] == "fail" and "async broke" in rows["aboom"]["detail"]
    # Without --mcp nothing checks the return against the annotation.
    assert rows["wrong_type"]["status"] == "pass"

    assert main(["check", app, "--json", "--click"]) == 1
    rows = _tools(capsys)
    assert rows["write_crash"]["status"] == "fail" and "write broke" in rows["write_crash"]["detail"]
    assert rows["needs"]["status"] == "skip"


def test_over_mcp_a_result_that_breaks_the_output_schema_fails(tmp_path, capsys):
    assert main(["check", _app(tmp_path, MIXED), "--json", "--mcp"]) == 1
    rows = _tools(capsys)
    assert rows["wrong_type"]["status"] == "fail"
    assert "\n" not in rows["wrong_type"]["detail"]  # the multi-line schema error is cut to one
    assert rows["ok"]["status"] == "pass"
    assert rows["aboom"]["status"] == "fail"


def test_skipped_tools_are_listed_only_with_all(tmp_path, capsys):
    app = _app(tmp_path, MIXED)
    main(["check", app])
    listed, _, gaps = capsys.readouterr().out.partition("Not checked:")
    assert "needs" not in listed and "needs" in gaps
    main(["check", app, "--all"])
    out = capsys.readouterr().out
    assert "mcp_tool      needs          SKIP" in out
    assert "mcp_tool      write_crash    SKIP" in out


@pytest.mark.parametrize("flags", [[], ["--mcp"], ["--click", "--mcp"]])
def test_healthy_tools_pass(tmp_path, capsys, flags):
    assert main(["check", _app(tmp_path, HEALTHY), *flags]) == 0
    out = capsys.readouterr().out
    n = 2 if "--click" in flags else 1
    assert f"All {n} called @mcp_tool tools return without error" in out


def test_an_app_without_tools_prints_no_tools_line(tmp_path, capsys):
    assert main(["check", _app(tmp_path, 'import streamlit as st\nst.text_input("A")\n')]) == 0
    out = capsys.readouterr().out
    assert "@mcp_tool" not in out


def test_check_tools_on_registered_functions():
    @mcp_tool(read_only=True)
    def fine():
        return 1

    @mcp_tool(read_only=True)
    def bad():
        raise ZeroDivisionError("nope")

    rows = {r["name"]: r for r in check_tools(object(), writes=False)}
    assert rows["fine"] == {"name": "fine", "read_only": True, "status": "pass", "detail": None}
    assert rows["bad"]["status"] == "fail"
    assert rows["bad"]["detail"] == "raised ZeroDivisionError: nope"
