"""Option widgets with a format_func: the advertised label is what's reported and what sets the
widget (#107). AppTest formats whatever it is given, so labels used to be formatted twice."""

from __future__ import annotations

import pytest

from streamlit_mcp.cli import main
from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime

WEEK = "format_func=lambda x: f'Week {x}'"  # doesn't raise on its own label, unlike names[x]


def _engine(body: str) -> Engine:
    rt = AppTestRuntime(script="import streamlit as st\n" + body)
    rt.run()
    return Engine(rt)


def _value(eng: Engine, i: int = 0):
    return eng.list_widgets()["widgets"][i]["value"]


@pytest.mark.parametrize("call, start, label, raw", [
    ("st.selectbox('W', [1, 2, 3], {f}, key='w')", "Week 1", "Week 2", 2),
    ("st.selectbox('W', [1, 2, 3], index=None, {f}, key='w')", None, "Week 2", 2),
    ("st.radio('W', [1, 2, 3], {f}, key='w')", "Week 1", "Week 3", 3),
    ("st.select_slider('W', [1, 2, 3], {f}, key='w')", "Week 1", "Week 2", 2),
    ("st.select_slider('W', [1, 2, 3], value=(1, 2), {f}, key='w')",
     ["Week 1", "Week 2"], ["Week 2", "Week 3"], [2, 3]),
    ("st.multiselect('W', [1, 2, 3], default=[1], {f}, key='w')",
     ["Week 1"], ["Week 3", "Week 2"], [3, 2]),
    ("st.pills('W', [1, 2, 3], {f}, key='w')", None, "Week 2", 2),
    ("st.segmented_control('W', [1, 2, 3], selection_mode='multi', {f}, key='w')",
     [], ["Week 2"], [2]),
])
def test_a_label_sets_the_option_it_names_and_reads_back(call, start, label, raw):
    eng = _engine(call.format(f=WEEK))
    assert _value(eng) == start
    eng.set_widget("w", label)
    assert eng.get_state() == {"w": raw}  # the app still gets its own option
    assert _value(eng) == label
    eng.set_widget("w", _value(eng))  # what an agent reads, it can send back
    assert eng.get_state() == {"w": raw}


def test_a_label_equal_to_another_raw_option_selects_what_it_labels():
    eng = _engine("names = {'a': 'b', 'b': 'c', 'c': 'd'}\n"
                  "st.selectbox('W', ['a', 'b', 'c'], format_func=names.get, key='w', index=2)\n")
    eng.set_widget("w", "b")
    assert eng.get_state() == {"w": "a"}  # was "b", reported as a success


def test_another_widgets_rerun_keeps_the_choice():
    eng = _engine(f"st.selectbox('W', [1, 2, 3], {WEEK}, key='w')\nst.text_input('T', key='t')\n")
    eng.set_widget("w", "Week 3")
    eng.set_widget("t", "x")
    assert eng.get_state() == {"w": 3, "t": "x"}


def test_a_form_holds_submits_and_clears_labels():
    eng = _engine("with st.form('f', clear_on_submit=True):\n"
                  f"    st.selectbox('W', [1, 2, 3], {WEEK}, key='w')\n"
                  "    st.selectbox('P', [1, 2], key='p')\n"
                  "    st.form_submit_button('Go')\n")
    eng.set_widget("w", "Week 2")
    eng.set_widget("p", 2)
    assert [_value(eng, 0), _value(eng, 1)] == ["Week 2", 2]
    eng.click("Go")
    assert eng.get_state() == {"w": 2, "p": 2}
    assert [_value(eng, 0), _value(eng, 1)] == ["Week 1", 1]
    eng.click("Go")  # the cleared defaults are raw options, not labels
    assert eng.get_state() == {"w": 1, "p": 1}


def test_an_added_option_is_not_reformatted_by_later_reruns():
    eng = _engine(f"st.multiselect('W', ['1', '2'], {WEEK}, accept_new_options=True, key='w')\n"
                  "st.text_input('T', key='t')\n")
    eng.set_widget("w", ["Week 1", "new"])
    for text in ("x", "y"):
        eng.set_widget("t", text)
        assert eng.get_state() == {"w": ["1", "new"], "t": text}  # was "Week new"
    assert _value(eng) == ["Week 1", "new"]


def test_without_format_func_typed_values_are_unchanged():
    eng = _engine("st.selectbox('W', [1, 2], key='w')\n")
    assert _value(eng) == 1
    eng.set_widget("w", "2")
    assert _value(eng) == 2


def test_the_cli_sets_a_label(tmp_path, capsys):
    app = tmp_path / "week.py"
    app.write_text("import streamlit as st\n"
                   f"w = st.selectbox('Week', [1, 2, 3], {WEEK})\nst.write('picked', w)\n",
                   encoding="utf-8")
    assert main(["call", str(app), "--set", "Week=Week 2", "--read"]) == 0
    assert "picked 2" in capsys.readouterr().out.replace("`", "")
