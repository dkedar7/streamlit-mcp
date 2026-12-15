"""An open Streamlit dialog is visible to the same engine that drives it."""

from streamlit_mcp.engine import Engine
from streamlit_mcp.guardrails import Guardrails
from streamlit_mcp.runtime import AppTestRuntime


_DIALOG_APP = """
import streamlit as st

@st.dialog("Preferences")
def preferences():
    st.markdown("Dialog details")
    st.text_input("Display name", key="dialog_name")
    st.text_input("Internal note", key="dialog_note", value="fixture-only")

st.sidebar.button("Sidebar action", key="sidebar_action")
st.markdown("Main page")
if st.button("Open preferences", key="open_dialog"):
    st.session_state.show_dialog = True
    st.toast("Preferences opened")
if st.session_state.get("show_dialog"):
    preferences()
"""


def _widget_ids(payload):
    return [widget["identifier"] for widget in payload["widgets"]]


def _output_texts(payload):
    return [output["text"] for output in payload["outputs"]]


def test_open_dialog_widgets_and_outputs_follow_main_content():
    engine = Engine(AppTestRuntime(script=_DIALOG_APP))
    assert _widget_ids(engine.list_widgets()) == ["sidebar_action", "open_dialog"]
    assert _output_texts(engine.read_output()) == ["Main page"]

    result = engine.click("open_dialog")
    identifiers = ["sidebar_action", "open_dialog", "dialog_name", "dialog_note"]
    assert _widget_ids(engine.list_widgets()) == identifiers
    assert _widget_ids(engine.get_layout()) == identifiers
    assert _output_texts(result) == ["Main page", "Dialog details", "Preferences opened"]
    assert _output_texts(engine.read_output()) == _output_texts(result)
    assert engine.set_widget("dialog_name", "Guest")["session_state"]["dialog_name"] == "Guest"


def test_dialog_widget_allow_list_and_redaction_are_preserved():
    engine = Engine(
        AppTestRuntime(script=_DIALOG_APP),
        guard=Guardrails(allow_list={"open_dialog", "dialog_name"}, redact_keys={"dialog_note"}),
    )
    engine.click("open_dialog")

    assert _widget_ids(engine.list_widgets()) == ["open_dialog", "dialog_name"]
    assert "dialog_note" not in engine.read_output()["session_state"]
