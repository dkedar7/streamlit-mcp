# streamlit-mcp

<!-- mcp-name: io.github.dkedar7/streamlit-mcp -->

**Let agents use your Streamlit app, and test that they can.** streamlit-mcp serves any app over
MCP, with limits you set and tools you name, and `streamlit-mcp check` tells you in a terminal or CI
whether an agent can work every widget ([see it find three bugs](#demo)). **No browser automation**, and no changes to your app.

📖 **Documentation:** <https://dkedar7.github.io/streamlit-mcp/>

```bash
pip install streamlit-mcp          # or run with no install via: uvx streamlit-mcp ...

# no app handy? write a small one to app.py
streamlit-mcp example

# use it from the terminal, as an agent would
streamlit-mcp inspect app.py
streamlit-mcp call app.py --set "Name=Ada" --click "Save"

# serve an app over MCP (stdio for local clients)
streamlit-mcp serve app.py
# ...or HTTP/SSE on loopback for local networked agents
streamlit-mcp serve app.py --transport http --port 8000

# preflight: can an agent set every widget to the value it reports? (exit 1 if not)
streamlit-mcp check app.py
# also try every option and both ends of every range (fires the app's callbacks)
streamlit-mcp check app.py --probe
# the same check through a real MCP client, handshake included
streamlit-mcp check app.py --mcp
# an app behind st.login: present a logged-in user
streamlit-mcp serve app.py --user is_logged_in=true --user email=alice@example.com
# an app that varies by locale or timezone: present a browser's context
streamlit-mcp serve app.py --context locale=fr-FR --context timezone=Europe/Paris
```

Streamlit has no callback graph — it reruns the whole script per interaction — so
streamlit-mcp drives the app headlessly through Streamlit's own test runtime
(`streamlit.testing.v1.AppTest`) and returns the **semantic element tree**, not pixels.
Gradio and Dash ship native app-as-MCP too, and Streamlit 1.67 added its own
[experimental agent API and MCP server](https://docs.streamlit.io/develop/concepts/configuration/agent-api-mcp),
which you turn on in a running app. streamlit-mcp suits what that one doesn't cover: your MCP client starts
the app itself over stdio, agents can edit `st.data_editor` tables, you can add your own tools with
`@mcp_tool`, and `streamlit-mcp check` tells you whether an agent can set every widget. For multipage
or chat apps, or one that's already running, use Streamlit's. See
[which one do I need?](https://dkedar7.github.io/streamlit-mcp/which-one/) for both on the same app.

## Demo

**[Find the bugs in an app](https://dkedar7.github.io/streamlit-mcp/find-bugs/):** two commands find
three bugs in a small Streamlit app, then keep them out with GitHub Actions. No browser, no test file.

```text
$ streamlit-mcp check before.py --probe --click
...
  selectbox     Speed          FAIL  'Overnight' made the app raise: 'Overnight'
  slider        Boxes          FAIL  0 made the app raise: division by zero
$ streamlit-mcp call before.py --set "Boxes=10" --click "Get quote" --expect-output 'Total: $36.00'
FAIL  --expect-output 'Total: $36.00': the app shows: Shipping quote | 1.0 kg per box | Total: $4.00
```

A normal Streamlit app (what a human opens in a browser) and what an agent does with the same
app over MCP — `inspect` the widgets, `call` to set values / click / read the result. No browser:

<table>
<tr>
<td width="50%"><img src="docs/assets/demo-app.png" alt="A Streamlit signup form in a browser"></td>
<td width="50%"><img src="docs/assets/agent-view.png" alt="The streamlit-mcp CLI introspecting and driving the app"></td>
</tr>
<tr>
<td align="center"><em>The app a human runs</em></td>
<td align="center"><em>What the agent sees over MCP</em></td>
</tr>
</table>

A human can also watch the agent work **live** in their browser — no refresh, no browser automation —
by opting in with one `with` block (`from streamlit_mcp.live import live`). See the
[live / human-in-the-loop guide](https://dkedar7.github.io/streamlit-mcp/live/).

## Use it with an MCP client

**Claude Desktop / Cursor** — add to your MCP config (`claude_desktop_config.json` or
`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "streamlit-mcp": {
      "command": "uvx",
      "args": ["streamlit-mcp", "serve", "/absolute/path/to/your/app.py"]
    }
  }
}
```

**Claude Code:**

```bash
claude mcp add streamlit-mcp -- uvx streamlit-mcp serve /absolute/path/to/your/app.py
```

**VS Code** uses a different schema in `.vscode/mcp.json`: a `servers` key and an explicit `type`.

```json
{
  "servers": {
    "streamlit-mcp": {
      "type": "stdio",
      "command": "uvx",
      "args": ["streamlit-mcp", "serve", "/absolute/path/to/your/app.py"]
    }
  }
}
```

The app path must be absolute, because the client starts the server from its own directory.
`streamlit-mcp config app.py` prints the block above with the path filled in
(`--client claude-code` prints the `claude mcp add` line, `--client vscode` the VS Code block).

With an absolute path the app runs in its own folder, so `pd.read_csv("data.csv")` and
`.streamlit/secrets.toml` beside it are found. If yours reads files from another folder, such as
the repo root for `src/app.py`, add `--cwd /path/to/that/folder`.

`uvx` runs the published package with no prior install, in an environment of its own: it has
Streamlit and its dependencies, but not the other packages your app imports (plotly, say). An app
that imports one loads with zero widgets and `No module named ...`. Either add each package to
uvx's environment, or launch the `streamlit-mcp` installed in your app's own environment:

```bash
streamlit-mcp config app.py --with plotly   # uvx --with plotly streamlit-mcp serve ...
streamlit-mcp config app.py --local         # /path/to/your/venv/bin/streamlit-mcp serve ...
```

`config` prints a note on stderr when the app imports a package uvx's environment won't have,
with its PyPI name (`scikit-learn` for `import sklearn`) when it can tell.
stdio (the default) is the right transport for local clients.

## Tools exposed to agents

| Tool | What it does |
|---|---|
| `list_widgets` / `get_layout` | introspect widgets (kind, label, value, constraints, whether it's `disabled`) |
| `set_widget(identifier, value)` | set a widget and rerun |
| `click(identifier)` | click a button and rerun |
| `read_output()` | the rendered element tree, agent-readable |
| `get_state()` | the app's `session_state` |
| `get_server_config()` | this server's limits: read-only, allow-list, redacted keys |

If a widget lookup fails, the CLI and MCP show the first 20 identifiers from `list_widgets`
and search the full list for a close match. For example, `--set Naem=x` might report
`no widget matching 'Naem'. Did you mean 'Name'? Available identifiers: ['Name', 'Age'].`

MCP `set_widget` and `click` include an `introduced_exception` boolean. It is true
only when the app had no reported exception before the action and reports one
after it. The response still includes the rendered output and exception, so the
client can inspect the app after the failure.

Supported widgets: text_input, number_input, text_area, slider, select_slider, selectbox,
multiselect, checkbox, toggle, radio, button, date_input, time_input, color_picker, pills,
segmented_control, feedback, data_editor — including
their two-handle **range** forms (`st.slider("Price", 0, 100, (20, 80))`,
`st.date_input("Dates", (start, end))`), which advertise a 2-element array schema and take
`[low, high]`. An `st.form` is driven the way a human drives it: set the fields, then click the
form's submit button. As in a browser, the fields are held until Submit sends them together.
Each field and submit button reports the `form` it belongs to, so in an app with several forms
an agent clicks the submit whose `form` matches the fields it set. A form built with
`clear_on_submit=True` reads as cleared after its submit, as in a browser.

An `st.data_editor` reports the app's original `rows`, the `edits` applied so far, and the `table`
as the grid shows it (the rows with the edits applied), and takes
`{"edit": {"0": {"qty": 5}}, "add": [{"qty": 1}], "delete": [1]}` (row numbers are positions in the
app's data; edits accumulate; `null` resets it). A cell value that doesn't fit its column's type
is rejected, as in a browser (a date, datetime or time cell takes an ISO string), and so is one
outside a `SelectboxColumn`'s options or a
`NumberColumn`'s bounds. A disabled editor, or a disabled column, can't be edited. `table` is the
grid's own state; what the app does with the edited frame, read from what the app renders.

Input widgets streamlit-mcp can't drive (file_uploader, camera_input, audio_input, chat_input,
…) appear in the `unsupported` section from `streamlit-mcp inspect app.py --layout`, or in the
`unsupported` field from `streamlit-mcp inspect app.py --layout --json` and MCP `get_layout`.
Plain `inspect`, `inspect --json`, MCP `list_widgets`, and MCP `read_output` do not list these
widgets. The layout views find them in the sidebar as well as inside columns, tabs and containers.

## Custom semantic tools

Widgets are for exploring an app; `@mcp_tool` is for the action an agent repeats. Decorate a
function in your app file and an agent calls it in one step, with typed arguments, instead of
setting each widget and clicking. Share the function with the app's own button so the two can't
drift apart:

```python
from typing import Annotated

import streamlit as st
from pydantic import Field  # installed with streamlit-mcp (FastMCP uses it)
from streamlit_mcp import mcp_tool


@mcp_tool(read_only=True)
def charging_cost(kwh: Annotated[float, Field(gt=0, le=200)],
                  price_per_kwh: Annotated[float, Field(ge=0)] = 0.15) -> float:
    """Dollars to charge `kwh` kilowatt-hours at `price_per_kwh`."""
    return round(kwh * price_per_kwh, 2)


kwh = st.number_input("kWh", min_value=0.1, max_value=200.0, value=50.0)
price = st.number_input("Price per kWh", min_value=0.0, value=0.15)
if st.button("Calculate"):
    st.metric("Cost", f"${charging_cost(kwh, price):.2f}")
```

`streamlit-mcp serve app.py` loads the app and exposes `charging_cost` over MCP alongside the
widget tools: one call, `charging_cost(kwh=150, price_per_kwh=0.2)`, returns `30.0`, where the
widgets take two sets and a click. The type hints become the tool's input schema, and over MCP
FastMCP enforces them, so `kwh=416.7` is refused with a validation error. The decorated function
is called directly (it isn't a widget), so keep it self-contained. It's reachable from the CLI too
(human ↔ agent parity): `streamlit-mcp inspect app.py` lists it and
`streamlit-mcp call app.py --mcp --tool charging_cost --arg kwh=150` invokes it as an agent would,
bounds included. `call --tool` without `--mcp` validates them the same way. `--read-only` blocks
semantic tools unless you declare one `@mcp_tool(read_only=True)`, as here.

## Human ↔ agent parity

Everything an agent can do over MCP, a human can do via the CLI — both call the same
engine. The read-only mode and widget allow-list guardrails apply identically to both
surfaces. If the served app raises, the exception is reported on every surface — `--json`,
MCP `read_output`/`get_layout`, and the text CLI — and `call`/`inspect --strict` exit
non-zero on an app exception (for CI/scripts). `call --expect-output TEXT` also exits non-zero when
the app shows the wrong answer.

## Security / trust model

- **`app_path` is executed as trusted code** in the server process (that's how AppTest
  runs it). Only serve apps you trust.
- **`get_state` / `read_output` expose the app's `session_state`** to the caller. If the app
  keeps something sensitive there (a token stored after login, say), pass `--redact <key>` to
  scrub it from `session_state` on every read. It filters state, not rendered output: if the
  app itself displays the value (`st.write(st.session_state["token"])`), that text is still
  returned in `outputs`. `--allow` works the same way: it hides the other widgets and their state,
  not a value the app displays. See [docs/security.md](docs/security.md).
- **HTTP/SSE bearer auth is enforced.** Pass `--bearer-token <T>` and every HTTP/SSE request
  must send `Authorization: Bearer <T>` — a missing or wrong token gets `401` before any tool
  runs. A non-loopback host is allowed **only** with a token set; without one, `serve` binds
  `127.0.0.1` only and refuses a non-loopback host (fail closed). stdio is local and
  unauthenticated. To keep the token out of the process list and shell history, pass
  `--bearer-token-env VAR` or `--bearer-token-file PATH` instead. `GET /health` (or `/healthz`) answers `200 {"status": "ok", "server":
  "streamlit-mcp"}` without a token, for a liveness probe. It names the server, as `initialize`
  does, but nothing a token guards: no app path, state, outputs or versions.
- **`serve` reports what it's enforcing.** On startup it prints a short block to stderr (stdout
  stays the JSON-RPC channel): the app, the transport with its connect and `/health` URLs, whether
  a bearer token is required, and the active guardrails. A `--bearer-token` passed with stdio is
  called out as having no effect. The token itself is never printed.

## Known limitations

- **Multipage apps.** In an `st.navigation` app only the landing page is visible: its widgets and
  output are reported, but nothing says other pages exist and there is no way to switch to one
  (#115). Streamlit's own [agent API](https://docs.streamlit.io/develop/concepts/configuration/agent-api-mcp)
  (1.67+, `streamlit run app.py --server.enableAgentApi true`) lists the pages and opens any of
  them.
- **Local app file.** streamlit-mcp runs the app's `.py` file itself; it doesn't connect to an app
  that is already running or deployed. Streamlit's agent API does, if the app was started with
  that flag.
- **Slow apps.** One run of the app, the first load or a rerun, may take 120 seconds. Pass
  `--timeout SECONDS` if yours needs longer, to load a model for example.
- **File uploads.** `st.file_uploader` is listed under `unsupported` and can't be set (#120).
  Streamlit's agent API can't set it either, so a browser-driving MCP server is the alternative
  here.
- **Sessions.** Calls on one client session are serialized, so a second call waits for the first
  rather than interleaving its rerun. Sessions are independent, but one server process runs the app
  for one of them at a time, because AppTest can't do more; a slow rerun makes the others wait. For
  more throughput, run more server processes. A long-running HTTP/SSE server keeps every client's session until restarted unless you bound it:
  `serve --session-ttl 600` discards a session idle for 10 minutes, and `--max-sessions 50`
  discards the least recently used beyond 50. A discarded client's next call starts a fresh app
  session (its widget values and `session_state` are gone). stdio is a single session either way.
- **Output capture** covers prose (`st.title`/`header`/`markdown`/`write`/`text`/…), status
  (`st.success`/`error`/`warning`/`info`/`toast`) and data (`st.metric` — with its delta's
  good/bad colour — `code`, `json`, `dataframe`, `table`) and charts that carry their own data
  (`st.line_chart`/`bar_chart`/`area_chart`/`scatter_chart`, `altair_chart`, `vega_lite_chart`)
  as kind `chart`, with a one-line summary and the plotted records in `data` (up to 200 points).
  `st.plotly_chart` is a `chart` too, for its scatter, line and bar traces. Anything else on the
  page, such as an image, a map or media, is listed in its place as `not_captured` with its name.
- **Tables are text.** A `dataframe` or `table` output is pandas' printed form, so a frame over
  60 rows shows its first and last 5 (`..` between), and a wide one drops its middle columns
  (`...`). The `[N rows x M columns]` footer gives the full shape, but no call returns the hidden
  rows; structured table records are tracked in #132. A chart's `data` carries up to 200 points.

## License

MIT
