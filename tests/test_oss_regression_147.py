from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime


def test_form_state_excludes_implicit_submit_key():
    runtime = AppTestRuntime(script=(
        "import streamlit as st\n"
        "with st.form('signup'):\n"
        "    st.text_input('Name', key='name')\n"
        "    st.form_submit_button('Submit')\n"
    ))
    runtime.run()
    engine = Engine(runtime)
    assert engine.get_state() == {"name": ""}

    engine.set_widget("name", "Ada")
    engine.click("Submit")
    assert engine.get_state() == {"name": "Ada"}
    assert engine.read_output()["session_state"] == {"name": "Ada"}
    assert engine.get_layout()["session_state"] == {"name": "Ada"}
