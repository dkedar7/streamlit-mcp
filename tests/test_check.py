"""`streamlit-mcp check` writes each widget's reported value back to it (#260)."""

from __future__ import annotations

import json

import pytest

from streamlit_mcp.cli import check_app, main

DRIVABLE = """
import streamlit as st
from datetime import date
st.text_input("Name", "Ann")
st.number_input("Age", value=30)
st.date_input("Day", date(2026, 1, 5))
st.multiselect("Tags", ["a", "b"], ["a"])
st.text_input("Locked", "x", disabled=True)
st.button("Go")
"""

# #83: datetime sliders round trip their reported ISO values.
DT_SLIDER = """
import streamlit as st
from datetime import datetime
st.text_input("Name", "Ann")
st.slider("DTSlider", min_value=datetime(2026, 1, 1), max_value=datetime(2026, 12, 31),
          value=datetime(2026, 6, 1))
"""

CRASH_ON_RERUN = """
import streamlit as st
st.session_state.runs = st.session_state.get("runs", 0) + 1
st.text_input("Name", "Ann")
if st.session_state.runs > 1:
    raise ValueError("second run")
"""


def _app(tmp_path, src):
    p = tmp_path / "app.py"
    p.write_text(src, encoding="utf-8")
    return str(p)


def test_an_app_whose_widgets_all_round_trip_passes(tmp_path, capsys):
    assert main(["check", _app(tmp_path, DRIVABLE)]) == 0
    out = capsys.readouterr().out
    for name in ("Name", "Age", "Day", "Tags"):
        assert f"{name}" in out
    listed, _, gaps = out.partition("Not checked:")
    assert "FAIL" not in out and "Go" not in listed  # a skipped widget has no row by default,
    assert "Go" in gaps and "Locked" in gaps  # but the report says it was skipped (#292)
    assert "All 4 settable widgets accept the value they report." in out


def test_all_lists_skipped_buttons_and_disabled_widgets(tmp_path, capsys):
    assert main(["check", _app(tmp_path, DRIVABLE), "--all"]) == 0
    out = capsys.readouterr().out
    assert "Go" in out and "action" in out
    assert "Locked" in out and "disabled" in out


def test_a_datetime_slider_round_trips_in_check(tmp_path, capsys):
    assert main(["check", _app(tmp_path, DT_SLIDER)]) == 0
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if "DTSlider" in ln)
    assert "PASS" in line
    assert "All 2 settable widgets accept the value they report." in out


def test_json_report(tmp_path, capsys):
    assert main(["check", _app(tmp_path, DT_SLIDER), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    by_id = {r["identifier"]: r for r in report["results"]}
    assert by_id["Name"] == {"identifier": "Name", "kind": "text_input", "status": "pass",
                             "detail": None}
    assert by_id["DTSlider"]["status"] == "pass" and by_id["DTSlider"]["kind"] == "slider"
    assert report["checked"] == 2 and report["failed"] == 0 and report["exception"] is None


def test_a_write_that_makes_the_app_raise_fails(tmp_path, capsys):
    assert main(["check", _app(tmp_path, CRASH_ON_RERUN), "--json"]) == 1
    (r,) = json.loads(capsys.readouterr().out)["results"]
    assert r["status"] == "fail" and "second run" in r["detail"]


def test_an_app_that_raises_on_load_fails(tmp_path, capsys):
    src = 'import streamlit as st\nst.text_input("Name", "Ann")\nraise RuntimeError("boom")\n'
    assert main(["check", _app(tmp_path, src)]) == 1
    assert "exception: boom" in capsys.readouterr().out


def test_a_missing_app_file_is_a_clean_error(tmp_path, capsys):
    assert main(["check", str(tmp_path / "nope.py")]) == 1
    assert capsys.readouterr().err.strip()


def test_check_honors_user(tmp_path, capsys):
    src = ('import streamlit as st\n'
           'if st.user.get("is_logged_in"):\n    st.text_input("Secret", "s")\n')
    app = _app(tmp_path, src)
    assert main(["check", app, "--user", "is_logged_in=true", "--json"]) == 0
    assert [r["identifier"] for r in json.loads(capsys.readouterr().out)["results"]] == ["Secret"]


class _FakeEngine:
    """An engine whose read-back is scripted, for the outcomes a real widget rarely shows."""

    def __init__(self, after):
        self.widgets = [{"identifier": "W", "kind": "text_input", "value": "a",
                         "supported": True, "action": False, "disabled": False}]
        self.after = after

    def list_widgets(self):
        return {"widgets": [dict(w) for w in self.widgets]}

    def read_output(self):
        return {"exception": None}

    def set_widget(self, identifier, value):
        self.widgets = self.after


@pytest.mark.parametrize("after,detail", [
    ([{"identifier": "W", "kind": "text_input", "value": "A"}], "wrote 'a', read back 'A'"),
    ([], "disappeared"),
])
def test_a_value_that_does_not_read_back_fails(after, detail):
    (r,) = check_app(_FakeEngine(after))
    assert r["status"] == "fail" and detail in r["detail"]


# --- check --click (#273): clicks each button / form submit in a fresh session ---
CLICKS = """
import streamlit as st
st.text_input("Name", key="name")
if st.button("Submit"):
    raise ValueError("handler blew up on click")
if st.button("Fine"):
    st.session_state.fine = st.session_state.get("fine", 0) + 1
    st.success("ok")
st.button("Off", disabled=True)
with st.form("f"):
    v = st.text_input("Inner", "z")
    if st.form_submit_button("Send") and v == "z":
        raise RuntimeError("form handler crashed")
"""


def test_buttons_are_skipped_without_click(tmp_path, capsys):
    assert main(["check", _app(tmp_path, CLICKS), "--json"]) == 0
    rows = {r["identifier"]: r for r in json.loads(capsys.readouterr().out)["results"]}
    assert rows["Submit"]["status"] == "skip" and "--click" in rows["Submit"]["detail"]


def test_click_fails_a_crashing_button_and_form_submit(tmp_path, capsys):
    assert main(["check", _app(tmp_path, CLICKS), "--click", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    rows = {r["identifier"]: r for r in report["results"]}
    assert rows["Submit"]["status"] == "fail" and "handler blew up" in rows["Submit"]["detail"]
    submit = next(r for i, r in rows.items() if i.startswith("FormSubmitter:f"))
    assert submit["status"] == "fail" and "form handler crashed" in submit["detail"]
    assert rows["Fine"] == {"identifier": "Fine", "kind": "button", "status": "pass",
                            "detail": None}
    assert rows["Off"]["status"] == "skip" and rows["Off"]["detail"] == "disabled"
    assert rows["name"]["status"] == "pass" and rows["Inner"]["status"] == "pass"
    assert report["failed"] == 2 and report["checked"] == 5


def test_click_passes_an_app_whose_buttons_work(tmp_path, capsys):
    src = 'import streamlit as st\nif st.button("Go"):\n    st.write("went")\n'
    assert main(["check", _app(tmp_path, src), "--click"]) == 0
    out = capsys.readouterr().out
    assert "PASS" in next(ln for ln in out.splitlines() if "Go" in ln)
    assert "All 1 checked widgets pass, buttons included." in out


def test_each_click_starts_from_a_fresh_session(tmp_path, capsys):
    # The second button raises only if the first one's click carried over.
    src = ('import streamlit as st\n'
           'if st.button("Arm"):\n    st.session_state.armed = True\n'
           'if st.button("Fire") and st.session_state.get("armed"):\n'
           '    raise RuntimeError("carried over")\n')
    assert main(["check", _app(tmp_path, src), "--click", "--json"]) == 0
    assert {r["status"] for r in json.loads(capsys.readouterr().out)["results"]} == {"pass"}
