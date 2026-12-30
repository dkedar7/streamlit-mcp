"""`check --probe` (#263): send each widget the values it advertises."""
import json

import pytest

from streamlit_mcp.cli import MAX_PROBED_OPTIONS, _same_value, advertised_values, main

GOOD = '''import datetime, streamlit as st
st.selectbox("Pick", ["a", "b"], index=None)
st.selectbox("Num", [1, 2, 3])
st.selectbox("Week", [1, 2], format_func=lambda x: f"Week {x}")
st.multiselect("Tags", ["x", "y"], max_selections=1)
st.radio("Radio", ["m", "n"])
st.select_slider("Size", ["S", "M", "L"], value=("S", "M"))
st.slider("Vol", 0, 10, 5)
st.slider("Span", 0.0, 1.0, (0.2, 0.4))
st.number_input("Age", 0, 120, 30)
st.number_input("Free")
st.checkbox("Agree")
st.text_input("Short", max_chars=3)
st.color_picker("Color")
st.date_input("Day", datetime.date(2026, 1, 5), min_value=datetime.date(2026, 1, 1),
              max_value=datetime.date(2026, 1, 31))
st.time_input("At", datetime.time(9, 30))
st.pills("Pill", ["p", "q"])
st.feedback("stars")
st.selectbox("Off", ["a"], disabled=True)
st.button("Go")
'''


def _run(tmp_path, capsys, source, *flags):
    app = tmp_path / "app.py"
    app.write_text(source)
    code = main(["check", str(app), "--json", "--probe", *flags])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("flags", [(), ("--mcp",)])
def test_a_good_app_passes(tmp_path, capsys, flags):
    code, out = _run(tmp_path, capsys, GOOD, *flags)
    assert [r for r in out["probe"] if r["status"] == "fail"] == []
    assert code == 0
    rows = {r["identifier"]: r for r in out["probe"]}
    assert [p["value"] for p in rows["Pick"]["probes"]] == ["a", "b", None]
    assert [p["value"] for p in rows["Vol"]["probes"]] == [0, 10]
    assert rows["Off"]["status"] == "skip"
    assert "Go" not in rows
    assert {i for i, r in rows.items() if r["status"] == "skip"} == {"Off"}


def test_an_option_that_breaks_the_app_fails(tmp_path, capsys):
    src = '''import streamlit as st
if st.selectbox("Region", ["east", "west"]) == "west":
    raise KeyError("no west data")
'''
    code, out = _run(tmp_path, capsys, src)
    assert code == 1
    assert out["failed"] == 0  # the round trip alone doesn't see it
    [row] = out["probe"]
    assert "'west' made the app raise" in row["detail"]
    assert [p["outcome"] for p in row["probes"]] == ["accepted", "failed"]


def test_a_value_the_app_changes_back_fails(tmp_path, capsys):
    src = '''import streamlit as st
def undo():
    st.session_state.s = "a"
st.selectbox("S", ["a", "b"], key="s", on_change=undo)
'''
    code, out = _run(tmp_path, capsys, src)
    assert code == 1
    assert "'b' read back 'a'" in out["probe"][0]["detail"]


def test_without_the_flag_nothing_is_probed(tmp_path, capsys):
    app = tmp_path / "app.py"
    app.write_text("import streamlit as st\nif st.toggle('T'):\n    raise ValueError('boom')\n")
    assert main(["check", str(app), "--json"]) == 0
    assert "probe" not in json.loads(capsys.readouterr().out)
    assert main(["check", str(app), "--probe"]) == 1
    assert "1 of 1 probed widgets fail on a value they advertise." in capsys.readouterr().out


def test_a_long_option_list_is_sampled_and_says_so():
    opts = [str(i) for i in range(1000)]
    values, note = advertised_values({"kind": "selectbox", "value": "0",
                                      "constraints": {"options": opts}})
    assert len(values) == len(set(values)) == MAX_PROBED_OPTIONS
    assert (values[0], values[-1]) == ("0", "999")
    assert note == "20 of 1000 options"


def test_same_value():
    assert _same_value("2", 2) and _same_value(0, 0.0) and _same_value("09:30", "09:30:00")
    assert _same_value(["1", "2"], [1, 2])
    assert not _same_value("a", "b") and not _same_value(None, "None")
    assert not _same_value(["a"], ["a", "b"])
