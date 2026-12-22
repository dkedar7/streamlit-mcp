"""`--context key=value` sets what the served app reads as st.context, so locale-, timezone- and
theme-dependent UI is reachable (#239). AppTest has a `context` dict from Streamlit ~1.67; on the
locked 1.58 it sends no context, which runtime._seeded_run works around. Run these with
``uv run --with streamlit==<latest> pytest tests/test_context.py`` as well as on the locked version.
"""

from __future__ import annotations

import asyncio
import json

import pytest

I18N_APP = (
    "import streamlit as st\n"
    "locale = st.context.locale or 'en-US'\n"
    "if locale.startswith('fr'):\n"
    "    st.title('Bonjour'); st.text_input('Nom'); st.button('Enregistrer')\n"
    "else:\n"
    "    st.title('Hello'); st.text_input('Name'); st.button('Save')\n"
    "st.write(f'tz={st.context.timezone} off={st.context.timezone_offset} '\n"
    "         f'theme={st.context.theme.type} embedded={st.context.is_embedded}')\n"
)
FR = {"locale": "fr-FR", "timezone": "Europe/Paris"}


def _engine(context=None, user=None, script=I18N_APP):
    from streamlit_mcp.engine import Engine
    from streamlit_mcp.runtime import AppTestRuntime
    rt = AppTestRuntime(script=script, context=context, user=user)
    rt.run()
    return Engine(rt)


def _ids(eng):
    return [w["identifier"] for w in eng.list_widgets()["widgets"]]


def _texts(out):
    return [o["text"] for o in out["outputs"]]


def test_a_locale_reaches_the_other_language_branch_and_keeps_it_across_reruns():
    eng = _engine(FR)
    assert _ids(eng) == ["Nom", "Enregistrer"]
    out = eng.click("Enregistrer")  # a rerun must still see the same context
    assert "Bonjour" in _texts(out) and "tz=Europe/Paris" in " ".join(_texts(out))


def test_every_settable_key_reaches_the_app():
    out = _engine({"locale": "fr-FR", "timezone": "Asia/Tokyo", "timezone_offset": -540,
                   "theme": "dark", "is_embedded": True}).read_output()
    assert "tz=Asia/Tokyo off=-540 theme=dark embedded=True" in _texts(out)


def test_url_reaches_the_app():
    app = "import streamlit as st\nst.write('url=' + str(st.context.url))\n"
    out = _engine({"url": "https://example.com/app"}, script=app).read_output()
    assert "url=https://example.com/app" in _texts(out)


def test_without_context_nothing_changes():
    eng = _engine()
    assert _ids(eng) == ["Name", "Save"]
    assert "tz=None off=None theme=None embedded=None" in _texts(eng.read_output())


def test_context_and_user_together():
    app = ("import streamlit as st\n"
           "st.write(f'{st.context.locale} {st.user.get(\"email\")}')\n")
    out = _engine(FR, {"is_logged_in": True, "email": "a@x.com"}, script=app).read_output()
    assert "fr-FR a@x.com" in _texts(out)


def test_the_seeded_context_does_not_leak_into_another_runtime():
    _engine(FR)
    assert _ids(_engine()) == ["Name", "Save"]


@pytest.mark.parametrize("context,match", [
    ({"headers": {"x": "1"}}, "can't be set; supported keys"),
    ({"theme": "blue"}, "'light' or 'dark'"),
    ({"timezone_offset": "60"}, "an integer"),
    ({"timezone_offset": True}, "an integer"),
    ({"is_embedded": "yes"}, "true or false"),
    ({"locale": 5}, "a string"),
    ({"timezone_offset": 2**31}, "out of range"),
    ("fr-FR", "must be an object"),
])
def test_a_bad_context_is_refused_up_front(context, match):
    from streamlit_mcp.runtime import AppTestRuntime
    with pytest.raises(ValueError, match=match):
        AppTestRuntime(script=I18N_APP, context=context)


@pytest.mark.parametrize("items,expected", [
    (["locale=fr-FR", "timezone=Europe/Paris"], FR),
    (["timezone_offset=-60"], {"timezone_offset": -60}),
    (["is_embedded=false"], {"is_embedded": False}),
    (["theme=dark"], {"theme": "dark"}),
    (["url=https://x.com/a?b=c"], {"url": "https://x.com/a?b=c"}),
    (["locale=null"], {"locale": None}),
    (["locale=123"], {"locale": "123"}),  # typed by key, not by how the text looks
])
def test_parse_context(items, expected):
    from streamlit_mcp.cli import parse_context
    assert parse_context(items) == expected


@pytest.mark.parametrize("items,match", [
    (["locale"], "key=value"),
    (["cookies=a"], "supported keys"),
    (["timezone_offset=1.5"], "an integer"),
    (["is_embedded=1"], "true or false"),
    (["theme=Dark"], "'light' or 'dark'"),
])
def test_parse_context_rejects(items, match):
    from streamlit_mcp.cli import parse_context
    with pytest.raises(ValueError, match=match):
        parse_context(items)


def test_cli_inspect_and_call_take_context(tmp_path, capsys):
    from streamlit_mcp.cli import main
    app = tmp_path / "i18n.py"
    app.write_text(I18N_APP)
    assert main(["inspect", str(app), "--json", "--context", "locale=fr-FR"]) == 0
    assert [w["identifier"] for w in json.loads(capsys.readouterr().out)["widgets"]] == [
        "Nom", "Enregistrer"]
    assert main(["call", str(app), "--context", "locale=fr-FR", "--context",
                 "timezone_offset=-60", "--read"]) == 0
    assert "off=-60" in capsys.readouterr().out
    assert main(["inspect", str(app), "--context", "headers=x"]) == 1
    assert "supported keys" in capsys.readouterr().err


def test_config_carries_context_and_refuses_a_bad_one(tmp_path, capsys):
    from streamlit_mcp.cli import main
    app = tmp_path / "i18n.py"
    app.write_text(I18N_APP)
    assert main(["config", str(app), "--context", "locale=fr-FR"]) == 0
    args = json.loads(capsys.readouterr().out)["mcpServers"]["streamlit-mcp"]["args"]
    assert args[-2:] == ["--context", "locale=fr-FR"]
    assert main(["config", str(app), "--context", "theme=blue"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "'light' or 'dark'" in captured.err


def test_startup_status_names_the_context_keys_not_their_values():
    from streamlit_mcp.server import startup_status
    status = startup_status("app.py", "stdio", "127.0.0.1", 8000, None, None,
                            {"url": "https://internal.example/secret", "locale": "fr-FR"})
    assert "st.context: set by --context (locale, url)" in status
    assert "internal.example" not in status
    assert "st.context" not in startup_status("app.py", "stdio", "127.0.0.1", 8000, None)


def test_mcp_sessions_see_the_context(tmp_path):
    from fastmcp import Client

    from streamlit_mcp.server import build_server
    app = tmp_path / "i18n.py"
    app.write_text(I18N_APP)

    async def drive():
        async with Client(build_server(str(app), context=FR)) as c:
            return json.loads((await c.call_tool("list_widgets", {})).content[0].text)

    assert [w["identifier"] for w in asyncio.run(drive())["widgets"]] == ["Nom", "Enregistrer"]
