"""`call --read --state` prints both, instead of --state silently winning (#270)."""

from __future__ import annotations

import json

import pytest

from streamlit_mcp.cli import main

APP = '''
import streamlit as st
st.text_input("Name", key="name")
if st.button("Save"):
    st.error("Name is required")
'''


@pytest.fixture
def app(tmp_path):
    p = tmp_path / "app.py"
    p.write_text(APP, encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("flags", [["--read", "--state"], ["--state", "--read"]])
def test_text_prints_outputs_and_state(app, capsys, flags):
    assert main(["call", app, "--click", "Save", *flags]) == 0
    out = capsys.readouterr().out
    assert "[error] Name is required" in out
    assert "session_state:" in out and "name = ''" in out


def test_json_carries_outputs_state_and_exception(app, capsys):
    assert main(["call", app, "--click", "Save", "--read", "--state", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert any(o["text"] == "Name is required" for o in data["outputs"])
    assert data["session_state"]["name"] == ""
    assert "exception" in data


def test_state_alone_and_read_alone(app, capsys):
    assert main(["call", app, "--click", "Save", "--state", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"name": ""}
    assert main(["call", app, "--click", "Save", "--read"]) == 0
    out = capsys.readouterr().out
    assert "[error] Name is required" in out and "session_state:" in out  # as --json has it (#149)
