---
title: "streamlit-mcp: let AI agents use your Streamlit app"
description: Serve any Streamlit app as an MCP server, so an AI agent can read its widgets, set them, click buttons and see the result. No browser automation.
---

# streamlit-mcp

**Serve any Streamlit app as an MCP server.** Agents introspect your app's widgets, set
values, click buttons, and read the rendered output and `session_state` — natively, over MCP,
with **no browser automation**.

```bash
pip install streamlit-mcp          # or run with no install via: uvx streamlit-mcp ...
```

```bash
# no app handy? write a small one to app.py
streamlit-mcp example

# use it from the terminal, as an agent would
streamlit-mcp inspect app.py
streamlit-mcp call app.py --set "Name=Ada" --click "Save"

# serve an app over MCP (stdio for local clients)
streamlit-mcp serve app.py
# ...or HTTP/SSE on loopback for local networked agents
streamlit-mcp serve app.py --transport http --port 8000
```

Streamlit has no callback graph — it reruns the whole script per interaction — so streamlit-mcp
drives the app headlessly through Streamlit's own test runtime (`streamlit.testing.v1.AppTest`)
and returns the **semantic element tree**, not pixels. Gradio and Dash ship native app-as-MCP too, and Streamlit 1.67 added its own
[experimental agent API and MCP server](https://docs.streamlit.io/develop/concepts/configuration/agent-api-mcp),
which you turn on in a running app. streamlit-mcp suits what that one doesn't cover: your MCP client starts
the app itself over stdio, agents can edit `st.data_editor` tables, you can add your own tools with
`@mcp_tool`, and `streamlit-mcp check` tells you whether an agent can set every widget. [Which one do I need?](which-one.md)
compares them on the same app.

## See it

A normal Streamlit app — the kind a human opens in a browser:

![A Streamlit signup form running in a browser](assets/demo-app.png)

The same app, driven by an agent over MCP — `inspect` to see the widgets, `call` to set values,
click a button, and read the rendered result. No browser, no pixels:

![The streamlit-mcp CLI introspecting and driving the app](assets/agent-view.png)

…and a human can watch the agent work **live** in their browser — no refresh, no browser automation
([how](live.md)):

![A browser updating live as an agent edits the app over MCP](assets/live-demo.gif)

The agent can even **add components and rearrange the layout** by driving state the app branches on
([how](dynamic-layout.md)).

## Why it's nice

- **No browser, no pixels.** Agents get a structured element tree and `session_state`, not
  screenshots.
- **Human ↔ agent parity.** Everything an agent can do over MCP, a human can do via the CLI —
  both call the same engine, and the guardrails apply identically.
- **Atomic, honest writes.** An invalid option or out-of-range value is rejected up front with a
  clear error; a failed `set_widget` never poisons a long-lived session or silently mutates state.
- **Enforced auth.** A `--bearer-token` is actually required on HTTP/SSE (401 otherwise).

## Next

- [Usage](usage.md) — MCP-client config, the tools, custom semantic tools, and the CLI.
- [Security](security.md) — the trust model, bearer auth, and current limitations.
- [Changelog](changelog.md).
