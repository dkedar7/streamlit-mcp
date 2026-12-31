"""`streamlit-mcp check --adversarial` sends values outside each widget's domain (#279)."""

from __future__ import annotations

import json

import pytest

from streamlit_mcp.runtime import AppTestRuntime
from streamlit_mcp.cli import NOT_AN_OPTION, adversarial_check, adversarial_values, main


def _w(kind, value, constraints=None, schema=None, **extra):
    return {"identifier": "W", "kind": kind, "value": value, "constraints": constraints or {},
            "schema": {"type": "object", "properties": {"value": schema or {}}},
            "supported": True, "action": False, "disabled": False, **extra}


def _values(w):
    return {why: v for v, why in adversarial_values(w)}


# --- the generator: derived from the advertised model only ---

def test_stepped_integer_slider():
    got = _values(_w("slider", 4, {"min": 0, "max": 10, "step": 2, "integer": True}))
    assert got == {"below the minimum": -2, "above the maximum": 12, "not an integer": 0.5,
                   "off the step grid": 1, "not a number": "x"}


def test_float_slider_off_grid_is_half_a_step():
    got = _values(_w("slider", 0.5, {"min": 0.0, "max": 1.0, "step": 0.25}))
    assert got["off the step grid"] == 0.125 and "not an integer" not in got


def test_a_stepped_number_input_is_not_probed_off_its_grid():
    # A human can type any value into a number_input; step only drives the +/- buttons (#281).
    got = _values(_w("number_input", 5.0, {"min": 0.0, "max": 10.0, "step": 0.5}))
    assert got == {"below the minimum": -0.5, "above the maximum": 10.5, "not a number": "x"}
    got = _values(_w("number_input", 10, {"min": 0, "max": 100, "step": 5, "integer": True}))
    assert got == {"below the minimum": -5, "above the maximum": 105, "not an integer": 0.5,
                   "not a number": "x"}


def test_unbounded_number_input_only_gets_the_wrong_type():
    big = 1.7976931348623157e308
    assert _values(_w("number_input", 1.5, {"min": -big, "max": big, "step": 0.01})) == {
        "not a number": "x"}


def test_option_widgets():
    multi = _values(_w("multiselect", [], {"options": ["a", "b"]},
                       {"type": "array", "items": {"enum": ["a", "b"]}}))
    assert multi == {"a duplicate member": ["a", "a"],
                     "not one of the advertised options": [NOT_AN_OPTION]}
    assert _values(_w("selectbox", "a", {"options": ["a", "b"]}, {"enum": ["a", "b"]})) == {
        "not one of the advertised options": NOT_AN_OPTION}
    pair = _values(_w("select_slider", ["lo", "hi"], {"options": ["lo", "mid", "hi"]},
                      {"type": "array", "minItems": 2, "maxItems": 2}))
    assert pair == {"an inverted range": ["hi", "lo"],
                    "not one of the advertised options": ["lo", NOT_AN_OPTION]}


def test_booleans_colors_ranges():
    assert adversarial_values(_w("checkbox", False)) == [(2, "not a boolean"),
                                                         ("maybe", "not a boolean")]
    assert _values(_w("color_picker", "#000000")) == {"not a #RGB/#RRGGBB color": "red"}
    got = _values(_w("slider", [2, 5], {"min": 0, "max": 10, "step": 1, "integer": True}))
    assert got == {"an inverted range": [5, 2], "below the minimum": [-1, 5]}
    assert _values(_w("slider", [3, 3], {"min": 0, "max": 10, "step": 1})) == {
        "below the minimum": [-1, 3]}  # equal handles: nothing to invert


def test_dates_and_times():
    got = _values(_w("date_input", "2024-01-05", {"min": "2024-01-01", "max": "2024-12-31"}))
    assert got == {"before the minimum": "2023-12-31", "after the maximum": "2025-01-01",
                   "not a date": "not a date"}
    assert _values(_w("date_input", ["2024-01-05", "2024-01-09"])) == {
        "an inverted range": ["2024-01-09", "2024-01-05"]}
    assert _values(_w("time_input", "09:00:00", {"step": 900})) == {
        "has seconds": "09:00:30", "not a time": "25:61"}  # 09:07 can be typed into the picker


def test_text_is_probed_only_when_a_limit_is_advertised():
    assert adversarial_values(_w("text_input", "")) == []  # no max_chars
    assert _values(_w("text_area", "", schema={"type": "string", "maxLength": 3})) == {
        "longer than maxLength": "xxxx"}


# --- the pass: what counts as accepted, and session handling ---

class _Fake:
    """One session whose writes are scripted: accept(value) -> stored value, or raise."""

    def __init__(self, widget, accept):
        self.widget, self.accept = dict(widget), accept

    def list_widgets(self):
        return {"widgets": [dict(self.widget)]}

    def read_output(self):
        return {"exception": None}

    def set_widget(self, identifier, value):
        self.widget["value"] = self.accept(value)


def _run(widget, accept):
    sessions = []

    def fresh():
        sessions.append(_Fake(widget, accept))
        return sessions[-1]

    (row,) = adversarial_check(_Fake(widget, accept), fresh)
    return row, len(sessions)


def _reject(value):
    raise ValueError("no")


def test_every_rejection_passes():
    row, sessions = _run(_w("checkbox", False), _reject)
    assert row["status"] == "pass" and row["detail"] == "rejected 2 out-of-domain values"
    assert sessions == 1  # rejected writes roll back, so one fresh session serves the widget


def test_an_accepted_value_fails_and_the_next_probe_gets_a_fresh_session():
    row, sessions = _run(_w("checkbox", False), lambda v: True)
    assert row["status"] == "fail"
    assert row["detail"] == ("accepted 2 (not a boolean), stored True; "
                             "accepted 'maybe' (not a boolean), stored True")
    assert [p["outcome"] for p in row["probes"]] == ["accepted", "accepted"]
    assert sessions == 2


def test_an_inverted_range_put_back_in_order_is_not_a_failure():
    w = _w("select_slider", ["lo", "hi"], {"options": ["lo", "hi"]},
           {"type": "array", "minItems": 2, "maxItems": 2})

    def accept(v):
        if NOT_AN_OPTION in v:
            raise ValueError("unknown")
        return sorted(v, key=["lo", "hi"].index)

    row, _ = _run(w, accept)
    assert row["status"] == "pass"
    assert row["detail"] == "rejected 1 out-of-domain value, put the inverted range back in order"
    row, _ = _run(_w("slider", [2, 5], {"min": 0, "max": 10, "step": 1}), lambda v: v)
    assert row["status"] == "fail" and "accepted [5, 2] (an inverted range)" in row["detail"]


def test_buttons_are_not_probed_and_unconstrained_widgets_are_skipped():
    eng = _Fake(_w("button", None, action=True), _reject)
    assert adversarial_check(eng, lambda: eng) == []
    row, _ = _run(_w("text_input", "a"), _reject)
    assert row == {"identifier": "W", "kind": "text_input", "status": "skip",
                   "detail": "advertises no constraint to violate", "probes": []}


# --- the command ---

def _app(tmp_path, src):
    p = tmp_path / "app.py"
    p.write_text(src, encoding="utf-8")
    return str(p)


STRICT = '''
import streamlit as st
from datetime import date
st.selectbox("S", ["x", "y"])
st.number_input("Age", 0, 120, 30)
st.color_picker("C", "#00ff00")
st.date_input("D", date(2024, 1, 5), min_value=date(2024, 1, 1), max_value=date(2024, 12, 31))
st.text_input("Name")
st.button("Go")
'''

# The issue's app. #90 (off-grid) and #89 (duplicates) are open bugs, so today both widgets
# accept their probe; when either is fixed, flip its expectation here to "pass".
BUGGY = '''
import streamlit as st
st.slider("Vol", 0, 10, 4, step=2, key="vol")
st.multiselect("Tags", ["a", "b", "c"], key="tags")
'''


def test_an_app_that_rejects_every_probe_passes(tmp_path, capsys):
    assert main(["check", _app(tmp_path, STRICT), "--adversarial"]) == 0
    out = capsys.readouterr().out
    assert "Out-of-domain values (--adversarial):" in out
    assert "All 4 probed widgets reject every out-of-domain value." in out
    assert "Name" not in out.split("Out-of-domain")[1]  # skipped rows hidden without --all


def test_all_lists_the_widgets_with_nothing_to_probe(tmp_path, capsys):
    assert main(["check", _app(tmp_path, STRICT), "--adversarial", "--all"]) == 0
    section = capsys.readouterr().out.split("Out-of-domain")[1].split("Not checked:")[0]
    assert "Name" in section and "advertises no constraint to violate" in section
    assert "Go" not in section


def test_the_issues_app_passes_now(tmp_path, capsys):
    assert main(["check", _app(tmp_path, BUGGY), "--adversarial"]) == 0  # #89 and #90 are fixed


@pytest.fixture
def unguarded(monkeypatch):
    """The write path without the guard, to show --adversarial still finds such holes."""
    monkeypatch.setattr(AppTestRuntime, "_validate_reachable", lambda *a: None)


def test_the_issues_app_fails(tmp_path, capsys, unguarded):
    app = _app(tmp_path, BUGGY)
    assert main(["check", app]) == 0  # the round trip alone is green
    capsys.readouterr()
    assert main(["check", app, "--adversarial", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    rows = {r["identifier"]: r for r in report["adversarial"]}
    assert rows["vol"]["status"] == "fail" and "accepted 1 (off the step grid)" in rows["vol"]["detail"]
    assert rows["tags"]["status"] == "fail" and "a duplicate member" in rows["tags"]["detail"]
    assert report["failed"] == 0  # the round-trip count is separate


def test_over_mcp_gives_the_same_verdicts(tmp_path, capsys, unguarded):
    app = _app(tmp_path, BUGGY + STRICT.replace("import streamlit as st\n", ""))
    assert main(["check", app, "--adversarial", "--json"]) == 1
    engine = {r["identifier"]: r["status"] for r in json.loads(capsys.readouterr().out)["adversarial"]}
    assert main(["check", app, "--adversarial", "--json", "--mcp"]) == 1
    over_mcp = {r["identifier"]: r["status"]
                for r in json.loads(capsys.readouterr().out)["adversarial"]}
    assert over_mcp == engine


def test_stepped_number_inputs_pass(tmp_path, capsys):
    # The app from #281: typed off-step values are legitimate, so nothing here should fail.
    src = ('import streamlit as st\n'
           'st.number_input("F", 0.0, 10.0, 5.0, step=0.5)\n'
           'st.number_input("I", 0, 100, 10, step=5)\n')
    assert main(["check", _app(tmp_path, src), "--adversarial", "--json"]) == 0
    rows = {r["identifier"]: r for r in json.loads(capsys.readouterr().out)["adversarial"]}
    assert {i: r["status"] for i, r in rows.items()} == {"F": "pass", "I": "pass"}
    assert "off the step grid" not in {p["why"] for r in rows.values() for p in r["probes"]}


def test_default_check_is_unchanged(tmp_path, capsys):
    assert main(["check", _app(tmp_path, BUGGY), "--json"]) == 0
    assert "adversarial" not in json.loads(capsys.readouterr().out)
