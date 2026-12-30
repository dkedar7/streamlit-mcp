"""A write a browser user couldn't make is refused, not stored and reported as a success.

One guard (AppTestRuntime._validate_reachable) covers the family: #80, #89, #90, #97, #101, #104,
#113, #119, #122."""

from __future__ import annotations

import pytest

from streamlit_mcp.cli import main
from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime, RuntimeError_

T, D, DT = "datetime.time", "datetime.date", "datetime.datetime"


def _engine(body: str) -> Engine:
    rt = AppTestRuntime(script="import datetime\nimport streamlit as st\n" + body)
    rt.run()
    return Engine(rt)


@pytest.mark.parametrize("widget, bad, why, good", [
    ("st.multiselect('M', ['a', 'b'], key='w')", ["a", "a"], "picked once", ["b", "a"]),
    ("st.multiselect('M', ['a', 'b', 'c'], max_selections=2, key='w')",
     ["a", "b", "c"], "at most 2", ["a", "c"]),
    ("st.pills('M', ['a', 'b'], selection_mode='multi', key='w')",
     ["a", "a"], "picked once", ["a", "b"]),
    ("st.slider('S', 0, 10, 4, step=2, key='w')", 5, "steps of 2", 6),
    ("st.slider('S', 0.0, 1.0, 0.5, step=0.1, key='w')", 0.35, "steps of 0.1", 0.7),
    ("st.slider('S', 0, 10, 3, step=3, key='w')", 8, "steps of 3", 10),  # the max is a stop too
    ("st.slider('S', 0, 10, (2, 4), key='w')", [8, 3], "[low, high]", [3, 8]),
    ("st.select_slider('S', ['lo', 'mid', 'hi'], value=('lo', 'mid'), key='w')",
     ["hi", "lo"], "[low, high]", ["mid", "hi"]),
    (f"st.date_input('D', ({D}(2026, 1, 1), {D}(2026, 1, 3)), key='w')",
     ["2026-01-09", "2026-01-02"], "[low, high]", ["2026-01-02", "2026-01-09"]),
    (f"st.slider('S', {T}(8), {T}(18), {T}(9), key='w')", "09:07", "steps of 0:15:00", "09:15"),
    (f"st.slider('S', {D}(2026, 1, 1), {D}(2026, 1, 31), {D}(2026, 1, 1), "
     f"step=datetime.timedelta(days=7), key='w')", "2026-01-03", "steps of 7 days", "2026-01-08"),
    ("st.text_input('T', max_chars=5, key='w')", "abcdef", "at most 5", "abcde"),
    ("st.text_area('T', max_chars=5, key='w')", "abcdef", "at most 5", "abcde"),
    (f"st.time_input('T', {T}(9), key='w')", "09:30:15", "no seconds", "09:07"),
    ("st.checkbox('C', key='w')", 2, "not a valid boolean", 1),
])
@pytest.mark.parametrize("in_form", [False, True])
def test_an_impossible_value_is_refused_and_a_possible_one_lands(widget, bad, why, good, in_form):
    if in_form:
        widget = f"with st.form('f'):\n    {widget}\n    st.form_submit_button('Go')"
    eng = _engine(widget)
    before = eng.list_widgets()["widgets"][0]["value"]
    with pytest.raises(RuntimeError_) as e:
        eng.set_widget("w", bad)
    assert why in str(e.value)
    assert eng.list_widgets()["widgets"][0]["value"] == before
    eng.set_widget("w", good)
    assert eng.list_widgets()["widgets"][0]["value"] != before


def test_every_stop_of_a_float_slider_is_accepted():
    eng = _engine("st.slider('S', 0.0, 1.0, 0.0, step=0.01, key='w')")
    model = eng.list_widgets()["widgets"][0]
    assert model["constraints"]["step"] == 0.01
    el = eng.rt._find("w")[1]
    for n in range(101):
        AppTestRuntime._validate_reachable("slider", "w", el, round(n * 0.01, 2))


@pytest.mark.parametrize("body, wid", [
    ("st.slider('S', 0, 10, 5, step=2, key='w')", "w"),
    ("st.session_state.setdefault('w', ['a', 'a'])\nst.multiselect('M', ['a', 'b'], key='w')", "w"),
])
def test_a_value_the_app_chose_can_be_sent_back(body, wid):
    eng = _engine(body)
    eng.set_widget(wid, eng.list_widgets()["widgets"][0]["value"])


def test_values_a_user_can_type_are_still_accepted():
    eng = _engine("st.number_input('N', 0, 100, 10, step=5, key='n')\n"
                  f"st.time_input('T', {T}(9), key='t')\n")
    eng.set_widget("n", 7)  # off its step, but typed (#281)
    eng.set_widget("t", "09:07")  # the time picker takes typed times too


def test_a_disabled_widget_cannot_be_set_or_clicked():
    eng = _engine("st.text_input('T', value='o', disabled=True, key='t')\n"
                  "st.write(st.button('B', disabled=True, key='b'))\n")
    for act in (lambda: eng.set_widget("t", "x"), lambda: eng.click("b")):
        with pytest.raises(RuntimeError_, match="disabled"):
            act()
    assert eng.get_state()["t"] == "o"


def test_the_limits_are_advertised():
    eng = _engine("st.multiselect('M', ['a', 'b', 'c'], max_selections=2, key='m')\n"
                  "st.text_input('T', max_chars=5, key='t')\nst.text_input('U', key='u')\n"
                  f"st.date_input('D', ({D}(2026, 1, 1),), key='d')\n")
    m, t, u, d = eng.list_widgets()["widgets"]
    schemas = [w["schema"]["properties"]["value"] for w in (m, t, u, d)]
    assert m["constraints"]["max_selections"] == schemas[0]["maxItems"] == 2
    assert schemas[0]["uniqueItems"] is True
    assert t["constraints"]["max_chars"] == schemas[1]["maxLength"] == 5
    assert "maxLength" not in schemas[2]
    assert schemas[3]["minItems"] <= len(d["value"]) == 1  # half-picked date range (#78)


def test_adversarial_passes_on_the_whole_family(tmp_path):
    app = tmp_path / "app.py"
    app.write_text("import datetime\nimport streamlit as st\n"
                   "st.multiselect('M', ['a', 'b', 'c'], max_selections=2)\n"
                   "st.slider('S', 0, 10, 4, step=2)\nst.slider('R', 0, 10, (2, 4))\n"
                   "st.text_input('T', max_chars=5)\nst.time_input('C', datetime.time(9))\n"
                   "st.checkbox('B')\n", encoding="utf-8")
    assert main(["check", str(app), "--adversarial"]) == 0


def test_tool_refuses_widget_actions_instead_of_dropping_them(capsys, tmp_path):
    app = tmp_path / "app.py"
    app.write_text("import streamlit as st\nfrom streamlit_mcp import mcp_tool\n"
                   "st.text_input('N')\n@mcp_tool\ndef ping_99():\n    return 1\n", encoding="utf-8")
    assert main(["call", str(app), "--tool", "ping_99", "--set", "N=x"]) == 1
    out = capsys.readouterr()
    assert out.out == "" and "can't be combined" in out.err


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_serve_refuses_a_missing_app(transport, tmp_path, capsys):
    assert main(["serve", str(tmp_path / "nope.py"), "--transport", transport]) == 1
    assert "App file not found" in capsys.readouterr().err
