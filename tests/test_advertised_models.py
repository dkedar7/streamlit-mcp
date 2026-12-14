"""A widget's advertised schema/constraints describe what set_widget accepts (#102, #125, #263)."""

from __future__ import annotations

import pytest

jsonschema = pytest.importorskip("jsonschema")

from streamlit_mcp.engine import Engine  # noqa: E402
from streamlit_mcp.runtime import AppTestRuntime  # noqa: E402

APP = """
import streamlit as st
st.color_picker("Shade", value="#ff0000")
st.select_slider("Size", options=["S", "M", "L"], value="M")
st.select_slider("Span", options=["XS", "S", "M", "L"], value=("S", "M"))
"""


@pytest.fixture
def eng(tmp_path):
    p = tmp_path / "app.py"
    p.write_text(APP, encoding="utf-8")
    rt = AppTestRuntime(str(p))
    rt.run()
    return Engine(rt)


def _widget(eng, ident):
    return next(w for w in eng.list_widgets()["widgets"] if w["identifier"] == ident)


def _fits(w, value) -> bool:
    return jsonschema.Draft202012Validator(w["schema"]["properties"]["value"]).is_valid(value)


def _writes(eng, ident, value) -> bool:
    try:
        eng.set_widget(ident, value)
        return True
    except Exception:
        return False


@pytest.mark.parametrize("value,ok", [
    ("#00ff00", True), ("#0F0", True), ("#ABCDEF", True),
    ("red", False), ("#12345", False), ("#gggggg", False), ("00ff00", False),
])
def test_color_picker_schema_matches_what_the_write_takes(eng, value, ok):
    w = _widget(eng, "Shade")
    assert _fits(w, value) is ok  # the schema says it
    assert _writes(eng, "Shade", value) is ok  # and the write agrees


def test_color_picker_write_refuses_a_trailing_newline(eng):
    # The schema's "$" is ECMA-262's end anchor; Python's re (and so Python-based validators)
    # would let "$" match before a final newline, so the write uses fullmatch.
    assert not _writes(eng, "Shade", "#fff\n")


def test_select_slider_advertises_no_index_bounds(eng):
    for ident in ("Size", "Span"):
        c = _widget(eng, ident)["constraints"]
        assert not {"min", "max", "step", "integer"} & set(c), c


def test_every_option_the_select_slider_advertises_is_writable(eng):
    w = _widget(eng, "Size")
    for opt in w["constraints"]["options"]:
        assert _fits(w, opt) and _writes(eng, "Size", opt), opt
    assert not _fits(w, 0) and not _writes(eng, "Size", 0)  # the old advertised min (#125)
