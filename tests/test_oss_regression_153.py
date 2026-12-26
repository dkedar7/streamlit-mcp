import json

import pytest

from streamlit_mcp.cli import NOT_AN_OPTION, adversarial_values, main
from streamlit_mcp.engine import Engine
from streamlit_mcp.runtime import AppTestRuntime, RuntimeError_


def test_accept_new_options_on_cli_and_engine(tmp_path, capsys):
    app = tmp_path / "choices.py"
    app.write_text(
        "import streamlit as st\n"
        "colors = ['red', 'green']\n"
        "st.multiselect('Tags', colors, accept_new_options=True, key='tags')\n"
        "st.multiselect('Colors', colors, key='colors')\n"
        "st.selectbox('City', ['NYC', 'LA'], accept_new_options=True, key='city')\n"
    )
    selection = ["red", "purple"]
    args = ["call", str(app), "--state", "--json", "--set"]
    assert main([*args, f"tags={json.dumps(selection)}"]) == 0
    assert json.loads(capsys.readouterr().out)["tags"] == selection
    assert main([*args, f"colors={json.dumps(selection)}"]) == 1

    runtime = AppTestRuntime(str(app))
    runtime.run()
    engine = Engine(runtime)
    widgets = {w["identifier"]: w for w in engine.list_widgets()["widgets"]}
    tags = widgets["tags"]
    assert tags["constraints"]["accept_new_options"] is True
    assert tags["constraints"]["options"] == ["red", "green"]
    assert tags["schema"]["properties"]["value"]["items"] == {"type": "string"}
    assert all(NOT_AN_OPTION not in value for value, _ in adversarial_values(tags))
    assert engine.set_widget("tags", selection)["session_state"]["tags"] == selection
    with pytest.raises(RuntimeError_, match="strings"):
        engine.set_widget("tags", ["green", 42])
    with pytest.raises(RuntimeError_, match="not valid options"):
        engine.set_widget("colors", selection)
    assert widgets["city"]["constraints"]["accept_new_options"] is True
    with pytest.raises(RuntimeError_, match="AppTest"):
        engine.set_widget("city", "Boston")
    assert engine.get_state() == {"tags": selection, "colors": [], "city": "NYC"}
    assert engine.set_widget("city", "LA")["session_state"]["city"] == "LA"
