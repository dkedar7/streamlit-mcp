"""Sessions served at the same time don't break each other's app runs (#292)."""

from __future__ import annotations

import asyncio
import threading

import pytest

from streamlit_mcp.runtime import AppTestRuntime, RuntimeError_

HELLO = '''
import time
import streamlit as st
name = st.text_input("Name")
time.sleep(0.01)
st.write(f"Hello {name}")
'''


def _texts(rt):
    return [o.text for o in rt.snapshot().outputs]


def test_two_sessions_at_once_lose_no_writes():
    wrong: list = []
    start = threading.Barrier(3)

    def agent(who):
        rt = AppTestRuntime(script=HELLO, timeout=10)
        start.wait()
        for i in range(15):
            try:
                rt.set_widget("Name", f"{who}{i}")
                if _texts(rt) != [f"Hello {who}{i}"]:
                    wrong.append((f"{who}{i}", _texts(rt)))
            except Exception as e:  # noqa: BLE001 - any failure here is the bug
                wrong.append((f"{who}{i}", repr(e)))
                return

    threads = [threading.Thread(target=agent, args=(w,)) for w in "abc"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wrong == []


def test_two_mcp_clients_at_once_lose_no_writes(tmp_path):
    from fastmcp import Client

    from streamlit_mcp.server import build_server

    app = tmp_path / "app.py"
    app.write_text(HELLO, encoding="utf-8")
    server = build_server(str(app), timeout=10)

    async def agent(who):
        lost = []
        async with Client(server) as client:
            for i in range(10):
                r = await client.call_tool("set_widget", {"identifier": "Name",
                                                          "value": f"{who}{i}"})
                if f'Hello {who}{i}"' not in r.content[0].text:
                    lost.append(f"{who}{i}")
        return lost

    async def main():
        return await asyncio.gather(agent("a"), agent("b"))

    assert asyncio.run(main()) == [[], []]


def test_a_run_whose_thread_dies_is_a_failure_and_rolls_back(monkeypatch):
    from streamlit.testing.v1.local_script_runner import LocalScriptRunner

    rt = AppTestRuntime(script=HELLO, timeout=5)
    rt.run()

    real = LocalScriptRunner._on_script_finished
    dying = [True]

    def die_once(self, *args, **kwargs):
        if dying:
            dying.pop()
            raise RuntimeError("Runtime hasn't been created!")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(LocalScriptRunner, "_on_script_finished", die_once)
    with pytest.raises(RuntimeError_, match="stopped before it finished.*hasn't been created"):
        rt.set_widget("Name", "Ada")
    rt.set_widget("Name", "Grace")  # the session is still usable
    assert _texts(rt) == ["Hello Grace"]


def test_an_app_that_calls_sys_exit_ends_its_run():
    rt = AppTestRuntime(script='''
import sys
import streamlit as st
quit = st.checkbox("Quit")
st.write("before")
if quit:
    sys.exit(3)
st.write("after")
''', timeout=5)
    rt.run()
    rt.set_widget("Quit", True)
    assert _texts(rt) == ["before"]
    rt.set_widget("Quit", False)
    assert _texts(rt) == ["before", "after"]


def test_a_failed_run_does_not_block_the_next_one():
    slow = AppTestRuntime(script="import time\nfor _ in range(40):\n    time.sleep(0.05)\n"
                                 "    import streamlit as st\n    st.write('x')", timeout=0.2)
    with pytest.raises(RuntimeError, match="limit"):
        slow.run()
    rt = AppTestRuntime(script=HELLO, timeout=5)
    rt.set_widget("Name", "Ada")
    assert _texts(rt) == ["Hello Ada"]


@pytest.mark.parametrize("value", [{"a": 1}, ["a", "b"]])
@pytest.mark.parametrize("widget", ["text_input", "text_area"])
def test_a_text_widget_refuses_a_list_or_object(widget, value):
    rt = AppTestRuntime(script=f"import streamlit as st\nst.write(st.{widget}('T', 'old'))")
    with pytest.raises(RuntimeError_, match="takes text"):
        rt.set_widget("T", value)
    assert _texts(rt) == ["old"]
    rt.set_widget("T", 41)
    assert _texts(rt) == ["41"]
