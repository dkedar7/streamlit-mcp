---
title: streamlit-mcp or Streamlit's own agent API?
description: Streamlit has its own experimental MCP server. What each one can do with the same app, and which to pick.
---

# Which one do I need?

Streamlit 1.67 added its own experimental
[agent API and MCP server](https://docs.streamlit.io/develop/concepts/configuration/agent-api-mcp).
It's good, and for many apps it's all you need.

**Use Streamlit's own** if the app is already running or deployed, has several pages, is a chat app,
or shows large tables an agent must read in full. There's nothing to install:
`streamlit run app.py --server.enableAgentApi true`.

**Use streamlit-mcp** if you want to:

- **check or test an app** from a terminal or CI (`streamlit-mcp check app.py`, `call --strict`);
- **offer an agent named tools** of your own with `@mcp_tool`, not only widgets;
- **limit an agent** to reading (`--read-only`) or to some widgets (`--allow`), or hide values
  (`--redact`);
- **let the MCP client start the app** over stdio, with no server to run;
- **edit `st.data_editor` tables**.

You can use both on one app.

## The same app through both

We ran one app through each server with a real MCP client on December 30, 2026, using Streamlit
1.69 and the streamlit-mcp version after 0.30.0. Streamlit calls its API experimental, so this may
change.

| | Streamlit's agent API | streamlit-mcp |
|---|---|---|
| Starts from | a running app, over HTTP | the app file, over stdio or HTTP |
| Set widgets, submit forms, click buttons | yes | yes |
| Set several widgets in one call | yes | one per call over MCP; several with the CLI's `call` |
| Pages (`st.navigation`) | lists and opens them | first page only ([#115](https://github.com/dkedar7/streamlit-mcp/issues/115)) |
| `st.chat_input` | yes | no ([#81](https://github.com/dkedar7/streamlit-mcp/issues/81)) |
| `st.data_editor` | read only | read and edit |
| `st.file_uploader` | no | no ([#120](https://github.com/dkedar7/streamlit-mcp/issues/120)) |
| A 300-row table | all rows, in pages | first and last rows, as text ([#132](https://github.com/dkedar7/streamlit-mcp/issues/132)) |
| An app error | type, message and stack trace | message |
| A slider value between steps | stored | refused |
| The same option twice in a multiselect | stored | refused |
| Text longer than `max_chars` | cut to fit | refused |
| Your own functions as tools | no | `@mcp_tool` |
| Read-only mode, widget allow-list | no | yes |
| Checking that agents can use the app | no | `streamlit-mcp check` |
| Use from a terminal | HTTP requests | CLI with the same actions |
