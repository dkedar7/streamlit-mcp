"""What streamlit-mcp can't read, drive or check is reported, not dropped: outputs (#87, #92),
state (#77), schemas (#105), `check`'s blind spots (#292), and the CLI's `--set` (#93, #127)."""

from __future__ import annotations

import asyncio
import json

import pytest

from streamlit_mcp.cli import main
from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime

OUTPUTS = """
import streamlit as st, pandas as pd
st.title('Report')
st.latex('E=mc^2')
st.divider()
st.progress(50, text='Half')
st.map(pd.DataFrame({'lat': [37.7], 'lon': [-122.4]}))
st.image('https://example.com/a.png', caption='A chart')
st.file_uploader('CSV')
st.pills('Size', ['S', 'M'])
with st.expander('More'):
    st.audio(b'xx')
try:
    1 / 0
except Exception as e:
    st.exception(e)
st.write('end')
"""

GAPS = """
import streamlit as st
mode = st.radio('Mode', ['basic', 'advanced'])
if mode == 'advanced':
    st.write(10 / st.slider('Depth', 0, 5, 2))
st.file_uploader('CSV')
st.chat_input('Ask')
st.button('Save')
with st.chat_message('user'):
    st.write('hi')
"""


@pytest.fixture
def app(tmp_path):
    def write(source, name="app.py"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return str(path)
    return write


def _engine(script):
    rt = AppTestRuntime(script=script)
    rt.run()
    return Engine(rt)


def _outputs(out):
    return [(o["kind"], o["text"]) for o in out["outputs"]]


def test_every_rendered_element_is_read_or_named_in_place():
    out = _engine(OUTPUTS).read_output()
    got = _outputs(out)
    assert [k for k, _ in got] == ["title", "latex", "progress", "not_captured", "not_captured",
                                   "not_captured", "exception", "markdown"]
    assert "E=mc^2" in got[1][1] and got[2][1] == "50% Half"
    assert [t for k, t in got if k == "not_captured"] == ["map", "image: A chart", "audio"]
    assert got[6][1] == "ZeroDivisionError: division by zero"
    assert out["exception"] is None  # shown on purpose, so not a crash (#69)


def test_a_crash_is_reported_once_beside_an_error_the_app_handled():
    out = _engine("import streamlit as st\nst.exception(ValueError('shown'))\nst.write('x')\n"
                  "raise KeyError('boom')\n").read_output()
    assert _outputs(out) == [("exception", "ValueError: shown"), ("markdown", "x")]
    assert "boom" in out["exception"]


def test_live_bookkeeping_is_not_app_state(app, tmp_path):
    path = app("import pathlib\nimport streamlit as st\n"
               "from streamlit_mcp.live import FileStore, live\n"
               f"store = FileStore(pathlib.Path({str(tmp_path / 'live.json')!r}))\n"
               "with live('t77', defaults={'name': 'Ada'}, store=store):\n"
               "    st.text_input('Name', key='name')\n")
    rt = AppTestRuntime(path)
    rt.run()
    eng = Engine(rt)
    assert eng.set_widget("name", "Bob")["session_state"] == {"name": "Bob"}
    assert eng.get_state() == {"name": "Bob"} == eng.get_layout()["session_state"]


def test_get_layout_widgets_carry_the_schema_list_widgets_does():
    eng = _engine("import streamlit as st\nst.number_input('Qty', 1, 10)\nst.checkbox('Ok')\n")
    assert eng.get_layout()["widgets"] == eng.list_widgets()["widgets"]


# ------------------------------------------------------------------ check
def _not_checked(capsys):
    return {(r["name"], r["reason"]) for r in json.loads(capsys.readouterr().out)["not_checked"]}


@pytest.mark.parametrize("mcp", [[], ["--mcp"]])
def test_check_names_what_it_did_not_check(app, capsys, mcp):
    path = app(GAPS)
    assert main(["check", path, "--json", *mcp]) == 0
    rows = _not_checked(capsys)
    assert {n for n, _ in rows} == {"Save", "st.file_uploader", "st.chat_input"}
    assert main(["check", path, "--probe", "--click", "--json", *mcp]) == 0
    rows = _not_checked(capsys)
    assert ("Depth", "appears when Mode='advanced'") in rows
    assert "Save" not in {n for n, _ in rows}


def test_check_prints_the_gaps_grouped_and_nothing_when_there_are_none(app, capsys):
    main(["check", app(GAPS)])
    out = capsys.readouterr().out
    assert "Not checked:\n" in out
    assert "  st.chat_input, st.file_uploader: not supported\n" in out
    main(["check", app("import streamlit as st\nst.text_input('Name')\n")])
    assert "Not checked" not in capsys.readouterr().out


def test_check_says_only_the_landing_page_is_opened(app, capsys):
    path = app("import streamlit as st\ndef one(): st.text_input('First')\n"
               "def two(): st.text_input('Second')\n"
               "st.navigation([st.Page(one), st.Page(two)]).run()\n")
    main(["check", path, "--json"])
    assert ("other pages", "only the landing page is opened") in _not_checked(capsys)
    path = app("import streamlit as st\nst.text_input('Name')\n")
    app("import streamlit as st\n", "pages/two.py")
    main(["check", path, "--json"])
    assert ("other pages", "only the landing page is opened") in _not_checked(capsys)


# ------------------------------------------------------------------ --set
LISTS = """
import datetime as d
import streamlit as st
st.date_input('Dates', (d.date(2026, 1, 1), d.date(2026, 1, 31)), key='dates')
st.multiselect('Tags', ['a', 'b', '1'], key='tags')
st.multiselect('Nums', [1, 2, 3], key='nums')
st.select_slider('Span', ['xs', 's', 'm', 'l'], ('xs', 's'), key='span')
st.text_input('Note', key='note')
"""


@pytest.mark.parametrize("item, key, stored", [
    ("dates=[2026-02-01, 2026-02-05]", "dates", ["2026-02-01", "2026-02-05"]),
    ("tags=[a, 1]", "tags", ["a", "1"]),
    ("tags=[a]", "tags", ["a"]),
    ('tags=["a","b"]', "tags", ["a", "b"]),
    ("nums=[1,3]", "nums", [1, 3]),
    ("span=[s, l]", "span", ["s", "l"]),
    ("note=[a, b]", "note", "[a, b]"),
])
def test_a_list_needs_no_quotes(app, capsys, item, key, stored):
    assert main(["call", app(LISTS), "--set", item, "--state", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[key] == stored


@pytest.mark.parametrize("item, name, value", [
    ("Ratio a=b=0.5", "Ratio a=b", "0.5"),
    ("Name=a=b=c", "Name", "a=b=c"),
    ("Name = x", "Name", " x"),
])
def test_an_identifier_may_contain_an_equals_sign(app, capsys, item, name, value):
    path = app("import streamlit as st\nr = st.text_input('Ratio a=b')\nn = st.text_input('Name')\n"
               "st.json({'Ratio a=b': r, 'Name': n})\n")
    assert main(["call", path, "--set", item, "--json"]) == 0
    text = json.loads(capsys.readouterr().out)["outputs"][0]["text"]
    assert json.loads(text)[name] == value


def test_the_same_outputs_arrive_over_mcp(app):
    from fastmcp import Client
    from streamlit_mcp.server import build_server

    async def read():
        async with Client(build_server(app(OUTPUTS))) as client:
            return (await client.call_tool("read_output", {})).structured_content

    assert _outputs(asyncio.run(read())) == _outputs(_engine(OUTPUTS).read_output())
