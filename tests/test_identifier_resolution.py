"""Widget identifiers round-trip (#186) and failed lookups advertise valid handles (#152)."""

from __future__ import annotations

import pytest

SEARCH_APP = (
    "import streamlit as st\n"
    "st.text_input('Search', key='q')\n"
    "if st.button('Search'):\n"
    "    st.success(f\"Searched for: {st.session_state.get('q')!r}\")\n"
    "else:\n"
    "    st.info('no search yet')\n"
)


@pytest.fixture
def eng():
    from streamlit_mcp.engine import Engine
    from streamlit_mcp.runtime import AppTestRuntime
    rt = AppTestRuntime(script=SEARCH_APP)
    rt.run()
    return Engine(rt)


def test_every_advertised_identifier_resolves_to_its_own_widget(eng):
    widgets = eng.list_widgets()["widgets"]
    assert [(w["kind"], w["identifier"]) for w in widgets] == [("text_input", "q"), ("button", "Search")]
    for w in widgets:
        assert eng.rt._find(w["identifier"])[0] == w["kind"]


def test_clicking_the_advertised_button_clicks_it(eng):
    """It raised "'Search' is not a button": the keyed text_input's label shadowed it."""
    eng.set_widget("q", "hello")
    out = eng.click("Search")
    assert [o["text"] for o in out["outputs"] if o["kind"] == "success"] == ["Searched for: 'hello'"]


def test_setting_the_button_handle_does_not_silently_write_the_text_input(eng):
    from streamlit_mcp.runtime import RuntimeError_
    with pytest.raises(RuntimeError_):
        eng.set_widget("Search", "hello")
    assert eng.get_state()["q"] == ""


def test_a_keyed_widget_is_still_reachable_by_its_label_when_nothing_else_claims_it():
    from streamlit_mcp.engine import Engine
    from streamlit_mcp.runtime import AppTestRuntime
    rt = AppTestRuntime(script="import streamlit as st\nst.text_input('Name', key='n')\n")
    rt.run()
    eng = Engine(rt)
    eng.set_widget("Name", "Kedar")
    assert eng.get_state()["n"] == "Kedar"


def test_cli_clicks_the_advertised_button(tmp_path, capsys):
    from streamlit_mcp.cli import main
    app = tmp_path / "search.py"
    app.write_text(SEARCH_APP)
    assert main(["call", str(app), "--set", "q=hello", "--click", "Search", "--read"]) == 0
    assert "[success] Searched for: 'hello'" in capsys.readouterr().out


HINT_APP = (
    "import streamlit as st\n"
    "st.text_input('Name')\n"
    "st.checkbox('Send updates', key='notify')\n"
    "st.feedback('stars')\n"
)


def test_not_found_lists_only_the_advertised_identifiers():
    from streamlit_mcp.engine import Engine
    from streamlit_mcp.runtime import AppTestRuntime, WidgetNotFound
    rt = AppTestRuntime(script=HINT_APP)
    rt.run()
    eng = Engine(rt)
    identifiers = [w["identifier"] for w in eng.list_widgets()["widgets"]]
    assert identifiers == ["Name", "notify", "feedback[0]"]
    with pytest.raises(WidgetNotFound) as exc:
        eng.set_widget("Naem", "x")
    assert "no widget matching 'Naem'. Did you mean 'Name'?" in str(exc.value)
    assert f"Available identifiers: {identifiers!r}" in str(exc.value)


@pytest.mark.parametrize("identifier", [None, 42, "xyz"])
def test_not_found_without_a_close_match(eng, identifier):
    from streamlit_mcp.runtime import WidgetNotFound
    with pytest.raises(WidgetNotFound) as exc:
        eng.click(identifier)
    assert f"no widget matching {identifier!r}" in str(exc.value)
    assert "Available identifiers: ['q', 'Search']" in str(exc.value)
    assert "Did you mean" not in str(exc.value)


def test_not_found_limits_the_list_but_searches_all_identifiers():
    from streamlit_mcp.runtime import AppTestRuntime, WidgetNotFound
    rt = AppTestRuntime(script=(
        "import streamlit as st\n"
        "for i in range(20): st.text_input(f'Field {i}')\n"
        "st.button('Submit')\n"
    ))
    rt.run()
    with pytest.raises(WidgetNotFound) as exc:
        rt.click("Sumbit")
    hint, _, available = str(exc.value).partition("Available identifiers: ")
    assert "Did you mean 'Submit'?" in hint
    assert repr([f"Field {i}" for i in range(20)]) in available
    assert "(and 1 more)" in available
    assert "Submit" not in available


def test_not_found_only_suggests_visible_widgets(eng):
    from streamlit_mcp.guardrails import Guardrails
    from streamlit_mcp.runtime import WidgetNotFound
    # An allowed name may be missing on the current page.
    eng.guard = Guardrails(allow_list={"q", "Serach"})
    with pytest.raises(WidgetNotFound) as exc:
        eng.click("Serach")
    assert "Available identifiers: ['q']" in str(exc.value)
    assert "Search" not in str(exc.value)


def test_cli_shows_widget_hint_on_stderr(tmp_path, capsys):
    from streamlit_mcp.cli import main
    app = tmp_path / "name.py"
    app.write_text(HINT_APP)
    assert main(["call", str(app), "--set", "Naem=x"]) != 0
    err = capsys.readouterr().err
    assert "Did you mean 'Name'?" in err
    assert "Available identifiers: ['Name', 'notify', 'feedback[0]']" in err


def test_mcp_shows_widget_hint_in_tool_error(tmp_path):
    import asyncio

    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from streamlit_mcp.server import build_server

    app = tmp_path / "name.py"
    app.write_text(HINT_APP)

    async def run():
        async with Client(build_server(str(app))) as client:
            with pytest.raises(ToolError) as exc:
                await client.call_tool("set_widget", {"identifier": "Naem", "value": "x"})
            assert "Did you mean 'Name'?" in str(exc.value)
            assert "Available identifiers: ['Name', 'notify', 'feedback[0]']" in str(exc.value)

    asyncio.run(run())
