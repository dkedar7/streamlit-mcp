"""Temporal sliders describe and accept the same values in the real AppTest runtime (#83)."""

import asyncio
import json
import sys

import pytest

from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime, RuntimeError_


@pytest.fixture
def app_path(tmp_path):
    app = tmp_path / "sliders.py"
    app.write_text("""
import datetime as dt
import streamlit as st
st.slider("day", dt.date(2026, 1, 1), dt.date(2026, 12, 31), dt.date(2026, 6, 1))
st.slider("clock", dt.time(8), dt.time(18), dt.time(12))
st.slider("meeting", dt.datetime(2026, 1, 1), dt.datetime(2026, 12, 31),
          (dt.datetime(2026, 6, 1, 9), dt.datetime(2026, 6, 1, 10)))
st.slider("amount", 0, 100, 50)
""", encoding="utf-8")
    return app


@pytest.fixture
def engine(app_path):
    runtime = AppTestRuntime(str(app_path))
    runtime.run()
    return Engine(runtime)


def widget(engine, ident):
    return next(w for w in engine.list_widgets()["widgets"] if w["identifier"] == ident)


@pytest.mark.parametrize("ident, initial, new", [
    ("day", "2026-06-01", "2026-06-15"),
    ("clock", "12:00:00", "13:00:00"),
    ("meeting", ["2026-06-01T09:00:00", "2026-06-01T10:00:00"],
     ["2026-07-01T00:00:00", "2026-07-02T00:00:00"]),  # its step is one day
])
def test_temporal_slider_round_trip(engine, ident, initial, new):
    entry = widget(engine, ident)
    assert entry["value"] == initial
    schema = entry["schema"]["properties"]["value"]
    if isinstance(initial, list):
        assert schema["type"] == "array"
        assert schema["minItems"] == schema["maxItems"] == 2
        schema = schema["items"]
    assert schema["type"] == "string"
    assert "minimum" not in schema and "maximum" not in schema
    engine.set_widget(ident, entry["value"])
    engine.set_widget(ident, new)
    assert widget(engine, ident)["value"] == new


@pytest.mark.parametrize("ident, invalid, error", [
    ("day", "2026-02-30", "ISO"),
    ("day", "2027-01-01", "out of range"),
    ("clock", "07:00:00", "out of range"),
    ("clock", 43_200_000_000, "ISO"),
    ("meeting", ["2026-07-01T11:00:00"], "expected 2"),
])
def test_temporal_slider_rejects_invalid_input_without_mutation(engine, ident, invalid, error):
    previous = widget(engine, ident)["value"]
    with pytest.raises(RuntimeError_, match=error):
        engine.set_widget(ident, invalid)
    assert widget(engine, ident)["value"] == previous


def test_numeric_slider_retains_its_contract(engine):
    schema = widget(engine, "amount")["schema"]["properties"]["value"]
    assert schema == {"type": "integer", "minimum": 0, "maximum": 100}
    engine.set_widget("amount", "75")
    assert widget(engine, "amount")["value"] == 75


def test_real_stdio_round_trip(app_path):
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    async def drive():
        async with Client(StdioTransport(
            sys.executable,
            ["-c", "import sys; from streamlit_mcp.cli import main; sys.exit(main())",
             "serve", str(app_path)],
        )) as client:
            result = await client.call_tool("list_widgets", {})
            widgets = json.loads(result.content[0].text)["widgets"]
            clock = next(w for w in widgets if w["identifier"] == "clock")
            assert clock["constraints"]["min"] == "08:00:00"
            assert clock["constraints"]["max"] == "18:00:00"
            assert clock["schema"]["properties"]["value"]["type"] == "string"
            result = await client.call_tool("set_widget", {"identifier": "clock", "value": "14:00:00"})
            assert not result.is_error
            result = await client.call_tool("list_widgets", {})
            widgets = json.loads(result.content[0].text)["widgets"]
            assert next(w for w in widgets if w["identifier"] == "clock")["value"] == "14:00:00"

    asyncio.run(drive())
