"""`call --expect-*`: a wrong answer fails the command (#143), and the docs/find-bugs.md demo."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest

from streamlit_mcp.cli import main

DEMO = Path(__file__).parent.parent / "examples" / "shipping_quote"

APP = '''
import streamlit as st
name = st.text_input("Name")
st.session_state.setdefault("saved", False)
st.session_state["zip"] = "97062"
st.session_state["count"] = 2
st.session_state["a=b"] = [1, "x"]
if st.button("Save"):
    st.session_state["saved"] = True
    st.success(f"Saved {name}")
if st.button("Crash"):
    st.write("Saved anyway")
    raise ValueError("boom")
if st.button("Long"):
    st.write("x" * 5000 + "secret ending")
'''


@pytest.fixture
def app(tmp_path):
    path = tmp_path / "app.py"
    path.write_text(APP, encoding="utf-8")
    return str(path)


SAVE = ["--set", "Name=Ada", "--click", "Save"]


@pytest.mark.parametrize("mcp", [[], ["--mcp"]])
@pytest.mark.parametrize("expect,code", [
    (["--expect-output", "Saved Ada"], 0),
    (["--expect-output", "Saved Bob"], 1),
    (["--expect-output", "saved ada"], 1),
    (["--expect-no-output", "Error"], 0),
    (["--expect-no-output", "Saved"], 1),
    (["--expect-state", "saved=true"], 0),
    (["--expect-state", "saved=false"], 1),
    (["--expect-output", "Saved", "--expect-state", "saved=false"], 1),
])
def test_exit_code_follows_the_expectations(app, mcp, expect, code):
    assert main(["call", app, *SAVE, *expect, *mcp]) == code


@pytest.mark.parametrize("item,code", [
    ("zip=97062", 0),       # text that parses as a number
    ("count=2", 0),
    ("count=2.0", 0),
    ("count=3", 1),
    ("saved=0", 1),         # False == 0 in Python, not here
    ("a=b=[1, \"x\"]", 0),  # a key containing "="
    ("missing=1", 1),
])
def test_state_values_compare_by_type(app, item, code):
    assert main(["call", app, "--expect-state", item]) == code


def test_a_failure_says_what_the_app_showed(app, capsys):
    assert main(["call", app, *SAVE, "--expect-output", "Saved Bob",
                 "--expect-state", "nope=1"]) == 1
    err = capsys.readouterr().err
    assert "FAIL  --expect-output 'Saved Bob': the app shows: Saved Ada" in err
    assert "no 'nope'" in err and "saved" in err


def test_a_crash_fails_even_if_the_text_is_there(app, capsys):
    assert main(["call", app, "--click", "Crash"]) == 0  # unchanged without an expectation
    assert main(["call", app, "--click", "Crash", "--expect-output", "Saved anyway"]) == 1
    assert "the app raised: boom" in capsys.readouterr().err


def test_absence_is_not_promised_for_truncated_text(app, capsys):
    assert main(["call", app, "--click", "Long", "--expect-no-output", "secret ending"]) == 1
    assert "truncated" in capsys.readouterr().err


def test_json_reports_each_expectation(app, capsys):
    assert main(["call", app, *SAVE, "--json", "--expect-output", "Saved Ada",
                 "--expect-state", "saved=false"]) == 1
    rows = json.loads(capsys.readouterr().out)["expectations"]
    assert [(r["option"], r["passed"]) for r in rows] == [("--expect-output", True),
                                                         ("--expect-state", False)]
    assert main(["call", app, "--json"]) == 0
    assert "expectations" not in json.loads(capsys.readouterr().out)


def test_a_redacted_key_is_not_revealed(app, capsys):
    assert main(["call", app, "--redact", "zip", "--expect-state", "zip=97062"]) == 1
    assert "no 'zip'" in capsys.readouterr().err


@pytest.mark.parametrize("argv,msg", [
    (["--expect-output", " "], "needs some text"),
    (["--expect-state", "saved"], "key=value"),
    (["--tool", "x", "--expect-output", "y"], "--tool"),
])
def test_unusable_expectations_are_refused(app, argv, msg, capsys):
    assert main(["call", app, *argv]) == 1
    assert msg in capsys.readouterr().err


# --- the demo's claims, run as its CI workflow runs them
def _workflow_commands(app):
    """The streamlit-mcp commands in github-actions.yml, with app.py swapped for `app`."""
    text = re.sub(r"\s+", " ", (DEMO / "github-actions.yml").read_text(encoding="utf-8"))
    commands = re.findall(r"\$SMCP (.+?)(?= - name:|$)", text)
    return [[str(DEMO / app) if a == "app.py" else a for a in shlex.split(c)] for c in commands]


@pytest.mark.parametrize("app,codes", [("before.py", [1, 1]), ("app.py", [0, 0])])
def test_the_demo_workflow_fails_before_the_fix_and_passes_after(app, codes):
    assert [main(c) for c in _workflow_commands(app)] == codes


def test_the_demo_finds_the_bugs_the_page_says(capsys):
    main(["check", str(DEMO / "before.py"), "--probe", "--click"])
    out = capsys.readouterr().out
    page = (DEMO.parent.parent / "docs" / "find-bugs.md").read_text(encoding="utf-8")
    for line in ("FAIL  'Overnight' made the app raise: 'Overnight'",
                 "FAIL  0 made the app raise: division by zero"):
        assert line in out and line in page
