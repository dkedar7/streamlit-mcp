---
title: Connect a Streamlit app to Claude or Cursor
description: Add a Streamlit app to Claude Desktop, Claude Code or Cursor over MCP, see the tools an agent gets, add your own, and drive the app from a terminal.
---

# Usage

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

`uvx` runs the published package with no prior install. stdio (the default) is the right
transport for local clients.

### Which folder the app runs in

An app finds `open("data.csv")`, `.streamlit/secrets.toml` and `.streamlit/config.toml` through the
working directory, and an MCP client starts the server from its own. So `serve`, `inspect`, `call`
and `check` choose it from the app path:

- **An absolute path** runs the app in its own folder.
- **A relative path** keeps the current folder, as `streamlit run src/app.py` does.
- **`--cwd DIR`** overrides both, for example `serve /repo/src/app.py --cwd /repo` for an app that
  reads files from the repo root.

`config` writes an absolute app path, and adds `--cwd` when you gave it a relative path from
another folder, so the app finds the same files either way. `serve` prints the folder when it starts.

## Tools exposed to agents

| Tool | What it does |
|---|---|
| `list_widgets` / `get_layout` | introspect widgets (kind, label, value, constraints) |
| `set_widget(identifier, value)` | set a widget and rerun |
| `click(identifier)` | click a button and rerun |
| `read_output()` | the rendered element tree, agent-readable |
| `get_state()` | the app's `session_state` |
| `get_server_config()` | this server's limits: read-only, allow-list, redacted keys |

MCP `set_widget` and `click` include an `introduced_exception` boolean. It is true
only when the app had no reported exception before the action and reports one
after it. The response still includes the rendered output and exception, so the
client can inspect the app after the failure.

Widgets and outputs are returned in **document/render order** (the order the app renders them,
recursing through the sidebar and columns), so the layout an agent reads back matches the app.

A chart that carries its own data (`st.line_chart`, `bar_chart`, `area_chart`, `scatter_chart`,
`altair_chart`, `vega_lite_chart`) is an output of kind `chart`. Its `text` is a one-line summary
(`line chart: revenue, cost over Jan, Feb, Mar (6 points)`) and its `data` holds the plotted
records, up to 200 of them (a chart of several series is cut along the x-axis, so every
series stays in `data`). A native chart of several series reads
`{"x": "Jan", "series": "revenue", "value": 10}`; a single series, or a chart given explicit
columns, keeps the app's column names. So every chart also carries `fields`, which names the
record key for its x-axis, series and plotted value, or `null` where it has none:
`{"x": "x", "series": null, "value": "revenue"}` for one series. `--read` prints the summary;
`--json` and MCP include `data` and `fields`. Images, pyplot figures and maps
appear in their place on the page as kind `not_captured`, with the element's name as the text.

An `st.plotly_chart` is a `chart` output too, read from the figure itself (plotly isn't needed by
streamlit-mcp). Each scatter, line, area or bar trace is a series, and its records read
`{"x": "Jan", "series": "revenue", "value": 100}`. The series is the trace's name, or for a single
unnamed trace (as Plotly Express draws one) the y-axis title, which is the app's column name. A
horizontal bar's categories are its `x`. Other trace types, such as a histogram (whose bars Plotly
computes from raw samples), a pie or a map, aren't read; the text names them as not captured, so
the chart is never silently missing: `plotly pie chart (pie data not captured)`.

Supported widgets: `text_input`, `number_input`, `text_area`, `slider`, `select_slider`,
`selectbox`, `multiselect`, `checkbox`, `toggle`, `radio`, `button`, `date_input`,
`time_input`, `color_picker`, `pills`, `segmented_control`, `feedback`, `data_editor`. Input widgets
streamlit-mcp can't drive (`file_uploader`, `camera_input`, `audio_input`, `chat_input`, …) appear in
the `unsupported` section from `streamlit-mcp inspect app.py --layout`, or in the `unsupported`
field from `streamlit-mcp inspect app.py --layout --json` and MCP `get_layout`.
Plain `inspect`, `inspect --json`, MCP `list_widgets`, and MCP `read_output` do not list these
widgets. The layout views find them in the sidebar as well as inside columns, tabs and containers.

An `st.data_editor` is driven with edits in Streamlit's own protocol:

```bash
streamlit-mcp call app.py --set 'cart={"edit": {"0": {"qty": 5}}, "add": [{"qty": 9, "price": 3}], "delete": [1]}' --read
```

Row numbers are positions in the app's original data, and row `n + i` is the i-th added row.
Edits accumulate, and `null` resets the table. Adding or deleting rows needs
`num_rows="dynamic"` (advertised as `constraints.dynamic`), and an unknown column or row is
rejected without changing anything. So is a cell value that doesn't fit its column, as in a
browser's cell editor: integer, number, boolean and all-string columns are listed in
`constraints.column_types` (and in the schema), and `null` clears a cell. Date, datetime and time
columns are listed as `date`, `datetime` and `time` and take an ISO string (`"2026-01-15"`,
`"2026-01-15T09:30:00"`, `"09:30:00"`), advertised with the schema's `format`. A date cell takes
only `YYYY-MM-DD`, a time cell only `HH:MM[:SS[.ffffff]]`, and a datetime cell both, joined by `T`,
the shapes their pickers send. A datetime cell carries a UTC offset (`Z` or `+02:00`) exactly
when its column is timezone-aware. Other columns, such
as categories or mixed types, are passed through unchecked. The app's `column_config` value rules are enforced too: a
`SelectboxColumn` cell must be one of its `options`, and a `NumberColumn` cell must be within its
`min_value`/`max_value`. They're listed in `constraints.column_rules` (and in the schema as
`enum`/`minimum`/`maximum`). A disabled column, set with `disabled=[...]` or
`column_config` `disabled=True`, is read-only as in a browser. It's listed in
`constraints.disabled_columns` and left out of the write schema; in an added row it stays empty.
A whole editor built with `disabled=True` rejects every edit, like any disabled widget, though
`null` (a reset) is allowed. Other `column_config` settings, such as `step` and `required`,
aren't checked. Its `value` is `{"rows": <the app's data>, "edits": ..., "table": ...}`, where
`table` is the grid as a browser shows it: `rows` with the edits applied, deleted rows dropped and
added rows appended (every column, an unset cell `null`). It's the editor's own state, not the frame
the app gets back (no index or dtype conversion), so read what the app does with it from what the
app renders. That value is a valid write too, like any widget's: sending it back replaces the edits
with the ones it holds, so a table read earlier can be restored. `rows` and `table` may be left
out; if they're sent they must match, since only `edits` change the table. Inside an `st.form`,
edits are held until the submit, like any other field, and `table` shows them as the grid does.

!!! note "Range widgets"
    A `slider`, `select_slider` or `date_input` built with a tuple `value=` is a **two-handle
    range** widget: its value is a 2-element list, and it advertises a matching array schema
    (`{"type": "array", "items": …, "minItems": 2, "maxItems": 2}`), so send both handles —
    `--set "Price=[20, 80]"`, `set_widget("Dates", ["2026-01-01", "2026-01-31"])`. Sending a single
    value to one (or a list to a single-handle widget) is rejected rather than silently dropped.

    Date, time, and datetime `st.slider` values use ISO strings, not epoch numbers. The same
    strings are accepted on write, including both endpoints for a range slider. For example,
    `set_widget("Meeting", "2026-04-15T09:30:00")` uses the widget's local time. Temporal sliders
    list ISO `min` and `max` values in `constraints`, with the step in `step_microseconds`.

!!! note "Forms"
    An `st.form` is driven the way a human drives it: set the fields, then click the form's submit
    button (by its label, e.g. `--click "Submit"`). The submit button is reported as a regular
    clickable `button`; clicking it commits the form and runs its body. As in a browser, a form
    field you set is held until Submit: the widget shows the new value, but `session_state` and the
    app's output don't change until the submit click sends every field in one rerun. Each field
    and submit button reports the `form` it belongs to (`null` outside a form), so with several
    forms, click the submit whose `form` matches the fields you set.

    A form built with `clear_on_submit=True` clears the way a browser clears it. The submit runs
    with the values you set, and then its fields read as their defaults. Like any unsubmitted form
    value, the cleared fields don't reach `session_state` until the next submit, so `session_state`
    keeps the submitted values until then. To confirm a submit, read the app's output.

!!! note "Atomic writes"
    Setting a `selectbox`/`radio`/`select_slider`/`multiselect` to an option that isn't offered
    (including every handle of a two-handle `select_slider` range), a
    `number_input`/`slider`/`date_input` outside its `min`/`max` (including either end of a
    two-date range), a value of the wrong **arity** (a single value for a two-handle range widget,
    or a list for a single-handle one), a **fractional** value for an integer `number_input`, or a
    `color_picker` to anything but a `#RGB`/`#RRGGBB` hex string, is rejected **before** any state
    changes — with a clear error listing the valid choices/range/format. An unparseable number,
    date, or time value is likewise rejected with a clear message. A failed `set_widget` leaves the
    session usable and never silently mutates state.

!!! note "Option types"
    A widget built from non-string options (`st.selectbox("Pick", [1, 2, 3])`) reports its value in
    the real type (`1`) while `constraints.options` lists the string form Streamlit displays
    (`["1", "2", "3"]`) — that's what Streamlit's own testing API exposes. Both forms are accepted:
    `set_widget("Pick", 2)` and `set_widget("Pick", "2")` both select the real option `2`, and the
    advertised `schema` says so — its `enum` carries **both** (`[1, 2, 3, "1", "2", "3"]`), so the
    reported value is always a member of its own schema and any option can be set in either form.

    The value's type is the only evidence of the real option type available at runtime (Streamlit
    hands over options already stringified), so a widget with **nothing selected** — an untouched
    `st.multiselect("Nums", [1, 2, 3])` — advertises the string form alone. That form is always
    settable, so the round-trip still works.

!!! note "Selection widgets (`pills`, `segmented_control`) and `feedback`"
    The `selection_mode` of a `pills` or `segmented_control` determines the shape of its value.
    A single-select holds a bare option or `null` when empty. Use
    `set_widget(id, null)` to clear it. If the app sets `required=True`, you can change the
    selection but cannot clear it once an option is selected.

    A multi-select holds a list and advertises an array. Sending a bare option means "select
    just this one", as with `multiselect`. Send `[]` to clear a multi-select.

    An `st.feedback` rating is an **index into its scale** — `thumbs` is `0-1`, `faces` and
    `stars` are `0-4` — and it advertises those bounds. Out-of-range ratings are rejected up front
    because the testing API neither raises nor reverts them; it stores them.

!!! note "Placeholder (null) widgets"
    A widget built with `value=None` / `index=None` — a `text_input`/`text_area`/`number_input`/
    `date_input`/`time_input` empty-field placeholder, or a "please select…" `selectbox`/`radio` —
    starts with no value: it reports `value: null` and advertises a nullable schema (e.g.
    `{"type": ["string","null"]}`). Setting it to `null` (`set_widget(id, null)`) **returns it to
    that no-value state**, so the value round-trips and a "reset this field/filter" flow works.
    A *regular* widget of the same kind (with a real default) has no no-value state and rejects
    `null` — atomically, leaving its value intact. (Over the CLI, JSON-typed values go through
    `--set`'s JSON parse, so `null` reaches an option/number widget; a text field takes `--set`
    verbatim per #43, so send its `null` over MCP or clear it another way.)

!!! note "App exceptions"
    If the served app raises an uncaught exception, it's captured in the `exception` field and
    surfaced on every read surface — `--json`, MCP `read_output`/`get_layout`, **and** the text CLI
    (`call`/`inspect` print an `exception:` line). By default this is a reported field, not a
    failure (exit `0`, mirroring MCP's `isError=False`); pass `--strict` to `call`/`inspect` to
    **exit non-zero** when the app raised, for CI and scripts. (A guardrail or load error is a real
    failure and exits non-zero regardless.)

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
widget tools. Its type hints, `Field` bounds included, become the tool's input schema, which
FastMCP enforces over MCP. The decorated function is called directly (it isn't a widget), so keep it self-contained.

The CLI reaches it too (human ↔ agent parity): `inspect` lists registered tools, and `call --tool`
invokes one:

```bash
streamlit-mcp inspect app.py   # ...lists charging_cost under "tools:"
streamlit-mcp call app.py --tool charging_cost --arg kwh=150         # call the function
streamlit-mcp call app.py --mcp --tool charging_cost --arg kwh=150   # as an agent: bounds enforced
```

An `--arg` value is JSON, like a `--set` value, falling back to a plain string when it isn't valid
JSON. So `--arg n=5` passes the number `5`, exactly what an agent sends as `{"n": 5}`, and
`--arg 'n="5"'` passes the string. For a parameter with no type annotation, that JSON value is what
the function receives on both surfaces. For annotated parameters, both the CLI and MCP validate
and convert arguments before calling the tool. For example, with `n: int`, `--arg 'n="5"'` gives the
function the integer `5`. Both `--arg n=abc` and `--arg n=5.9` fail without running the function.

A semantic tool counts as a write, so `--read-only` blocks it. Declare one that only reads with
`@mcp_tool(read_only=True)`: it stays callable on a `--read-only` server, MCP clients see its
`readOnlyHint`, and `inspect` marks it `[read-only]`. `--allow` still gates it by name. The flag is
your word that the function changes nothing; streamlit-mcp doesn't check it. Because of that
promise, `check` calls every read-only tool that takes no required argument.

```python
@mcp_tool(read_only=True)
def list_reports():
    """Names of the available reports."""
    return {"reports": ["q1", "q2"]}
```

## Drive it from the terminal

The CLI calls the same engine an agent uses over MCP, so behavior matches exactly:

```bash
streamlit-mcp inspect app.py                 # print the widgets
streamlit-mcp inspect app.py --layout --json # full layout (widgets, outputs, state, unsupported)
streamlit-mcp call app.py --set "Name=agent" --click "Save" --read
streamlit-mcp call app.py --click "Save" --state        # session_state only
streamlit-mcp call app.py --read-only --set "Name=x"   # guardrail: blocked, exit 1
streamlit-mcp call app.py --allow "Name" --set "Age=5"  # allow-list: 'Age' blocked, exit 1
streamlit-mcp call app.py --redact access_token --state # that key is dropped from state
streamlit-mcp inspect app.py --user is_logged_in=true --user email=alice@example.com
streamlit-mcp inspect app.py --context locale=fr-FR --context timezone=Europe/Paris
streamlit-mcp check app.py                   # can each widget take back the value it reports?
streamlit-mcp call app.py --tool summary --json --mcp  # the result exactly as an agent gets it
streamlit-mcp config app.py                  # MCP client config, app path made absolute
streamlit-mcp --version
```

`call` normally drives the engine directly. `--mcp` runs the same sequence (`--set`, `--click`,
`--tool`, `--read`, `--state`) over the MCP protocol instead, through FastMCP's in-memory client
connected to the server `serve` builds with the same guardrail, `--user` and `--context` flags.
What it prints is what an agent receives: an `@mcp_tool` result as FastMCP serializes it (a set
becomes a list, a datetime an ISO 8601 string), tool arguments validated against the tool's
schema, and refusals worded as the server words them. No subprocess, no port.

### Assert a result

`call` can fail when the app gives the wrong answer, which makes it a test you can run in CI:

```bash
streamlit-mcp call app.py --set "Name=Ada" --set "Plan=Pro" --click "Save" \
    --expect-output "Saved Ada" --expect-no-output "Enter a name"
```

| Option (each repeatable) | Passes when |
|---|---|
| `--expect-output TEXT` | an output contains `TEXT` |
| `--expect-no-output TEXT` | no output contains `TEXT` |
| `--expect-state KEY=VALUE` | `session_state[KEY]` equals `VALUE`, parsed as `--set` parses it |

They are judged once, after the last `--set` or `--click`, on what an agent would read. If one
doesn't hold, or the app raised, the exit code is 1 and stderr says what the app showed instead.
`--json` adds an `expectations` list. `TEXT` is case-sensitive and matches part of an output, so
`Total: $36` also matches `Total: $360`. In a shell, put text containing `$` in single quotes.

### Check an app before you hand it to an agent

`check` writes each widget's reported `value` back to it with `set_widget`, the round trip an
agent depends on, and reports PASS or FAIL per widget:

```text
$ streamlit-mcp check app.py
  text_input    Name           PASS
  slider        DTSlider       FAIL  rejected the value it reports: ...
1 of 2 settable widgets can't be written back with the value they report.
```

A widget fails when the write is refused, when it makes the app raise, or when the value read
back differs. Writing a widget's own value changes nothing, so the check is safe on any app;
buttons and disabled widgets are skipped (`--all` gives them a row). It exits 1 if a widget fails or
the app raises, so it works as a CI step. `--json` prints `{results: [{identifier, kind, status,
detail}], checked, failed, exception}`, and `--user`/`--context` work as for `inspect`.

A pass covers only what was checked, so `check` ends by naming the rest: inputs streamlit-mcp can't
drive, buttons without `--click`, and pages other than the landing one. With `--probe` it also names
widgets that appeared only after a change. Without it, `check` can't know about those. `--json` has
the same list as `not_checked`, and the exit code doesn't depend on it.

```text
$ streamlit-mcp check app.py --probe
All 1 settable widgets accept the value they report.
Advertised values (--probe):
  radio         Mode           PASS  accepted 2 advertised values
All 1 probed widgets take the values they advertise.
Not checked:
  st.chat_input, st.file_uploader: not supported
  Depth: appears when Mode='advanced'
```

`--probe` also sends each widget the values it advertises: every option (20 spread over a longer
list, and it says so), both ends of a number, date or range, on and off for a checkbox, and `null`
where that's allowed. A widget fails when a value is refused, reads back as something else, or makes the app
raise, so it finds the one region or month your app can't handle. It's opt-in because each value
fires the widget's `on_change`, side effects included. Each widget starts in a fresh session.
A callback that deliberately changes the value back is reported too. `st.data_editor` isn't
probed. `--json` adds a `probe` list of `{identifier, kind, status, detail, probes}`, and it combines
with `--mcp`.

```text
$ streamlit-mcp check app.py --probe
  selectbox     Region         PASS
All 1 settable widgets accept the value they report.
Advertised values (--probe):
  selectbox     Region         FAIL  'west' made the app raise: 'no west data'
1 of 1 probed widgets fail on a value they advertise.
```

`--click` also clicks each enabled button and form submit button, each in a fresh session, so a
form submits its fields' reported values. A click fails when it's refused or makes the app raise.
It's opt-in because a click runs the app's handler, side effects included: an email sent, a row
written. Buttons that only appear after another action aren't reached.

```bash
streamlit-mcp check app.py --click   # set round trip + every button and form submit
```

`check` also calls each `@mcp_tool` in the app with no arguments and fails one that raises
(#287). A `read_only=True` tool is always called, since its author declared it changes nothing; a
write tool is called only with `--click`, which already opts in to running the app's handlers. A
tool with a required parameter is skipped, because check would have to invent its value. With
`--mcp` the call goes through the server, so a result that doesn't match the tool's output schema
(a `-> int` tool returning a string) fails too; without it, only a raise is caught. `--json` adds a `tools` list of `{name, read_only, status, detail}`, and `--all`
lists the skipped ones.

`check`, `inspect` and `call` drive the app through the engine directly. `--mcp` runs the same
check over the MCP protocol instead: FastMCP's in-memory client connects to the server `serve`
builds, so every call goes through JSON-RPC, FastMCP's argument validation and its result
serialization, as an agent's calls do. No subprocess, no port. It first checks the handshake:
`initialize` reports this streamlit-mcp version, and `list_tools` advertises the core tools
and every `@mcp_tool` in the app, with `readOnlyHint` on the read-only ones. A server that
can't be built (an `@mcp_tool` FastMCP can't register, say) fails here the way `serve` would.
`--json` adds a `protocol` list of `{check, status, detail}`. It combines with `--click`, each
click on its own connection, and with `--user`/`--context`.

```bash
streamlit-mcp check app.py --mcp     # the same check, through a real MCP client
```

The round trip only ever sends valid values, so it can't see a widget that quietly accepts an
impossible one. `--adversarial` also sends each widget values outside what it advertises and
fails it if one is accepted: a value below `min` or above `max`, off a slider's step grid, a fraction
for an integer, the wrong type, an option that isn't listed, a duplicate member, an inverted
range, a non-boolean for a checkbox, a date outside its bounds, a time off its step. The values
come from the widget's advertised `schema` and `constraints` only, so what it flags is a gap
between what the agent is told and what a write enforces. An inverted range the widget puts back
in order isn't a failure, and a `number_input` isn't probed off its step: a human can type any
value into it, since `step` only drives its +/- buttons. A widget that advertises nothing to violate (a plain `text_input`) is
skipped; `--all` lists it. Each widget starts in a fresh session, and so does the value after an
accepted one. It's opt-in: an accepted value fires the widget's `on_change`, side effects
included. `--json` adds an `adversarial` list of `{identifier, kind, status, detail, probes}`,
and it combines with `--mcp`.

```text
$ streamlit-mcp check app.py --adversarial
  slider        vol            PASS
  multiselect   tags           PASS
All 2 settable widgets accept the value they report.
Out-of-domain values (--adversarial):
  slider        vol            FAIL  accepted 1 (off the step grid), stored 1
  multiselect   tags           FAIL  accepted ['a', 'a'] (a duplicate member), stored ['a', 'a']
2 of 2 probed widgets accepted a value outside what they advertise.
```

### Apps behind a login

An app gated on `st.user` (`if st.user.is_logged_in:`) shows an agent only its logged-out branch,
or crashes, because nobody logged in. `--user key=value` on `serve`, `inspect`, `call` and `config`
sets what the app reads as `st.user`, for every session:

```bash
streamlit-mcp serve app.py --user is_logged_in=true --user email=alice@example.com
streamlit-mcp call app.py --user is_logged_in=false --read   # the logged-out branch
```

The flags replace AppTest's default test user (`{"email": "test@example.com"}`) rather than adding
to it, as a real login shows only what the identity provider sends. A value is the string as
written, except `true`, `false`, `null` and JSON objects or arrays, so `sub=1234` stays a string
and `tokens={"access": "..."}` fills `st.user.tokens`. `is_logged_in` must be
`true` or `false`. Without `--user` nothing changes: as in a browser with no `[auth]` configured,
`st.user` has no `is_logged_in`. `serve`'s status line names the keys it set, not their values.

To switch users within one MCP session (an admin's UI, then a regular user's), start the server
with `--allow-set-user`. That adds a `set_user` tool taking the same keys as an object, e.g.
`{"user": {"is_logged_in": true, "email": "bob@x.com", "role": "user"}}`, or `null` to go back to
the server's `--user`. It restarts the session and returns its layout, as a browser login does:
`st.login` redirects away and back, so the app starts a new session with fresh `session_state`. The
tool is off by default because it lets any caller act as any user. `--read-only` blocks it, and an
`--allow` list must name `set_user`.

### Locale, timezone and theme

An app that reads `st.context` (a French UI for `fr-*` locales, times in the viewer's timezone)
shows an agent only its default branch, because AppTest sends no browser context. `--context
key=value` on `serve`, `inspect`, `call` and `config` sets it for every session:

```bash
streamlit-mcp serve app.py --context locale=fr-FR --context timezone=Europe/Paris
```

The keys are the ones a browser sends with each rerun: `locale`, `timezone`, `url` (strings),
`timezone_offset` (an integer, in minutes), `is_embedded` (`true`/`false`) and `theme` (`light` or
`dark`). Each value is read as its key's type, so `locale=123` stays a string; `null` leaves a key
unset. Headers, cookies and `ip_address` can't be set: they aren't part of what AppTest can send,
so `--context headers=...` is refused. Without `--context` nothing changes and every key reads
`None`. On Streamlit before 1.67, a key you leave out reads as its empty value (`""`, `0`,
`false`) rather than `None` once any key is set; a real browser always sends them all.

`config` prints an `mcpServers` JSON block for Claude Desktop, Cursor and similar clients, or with
`--client claude-code` a `claude mcp add` command, or with `--client vscode` a `.vscode/mcp.json`
`servers` block (VS Code ignores `mcpServers`). It carries `--read-only`/`--allow`/`--redact`/`--user`/`--context`
into the server command. With `--transport http` (or `sse`) it prints the URL wiring instead,
including the `Authorization` header when you pass `--bearer-token`, and prints the `serve` command
to start the server on stderr.

`serve` prints its effective posture to stderr when it starts:

```
streamlit-mcp 0.31.0 (streamlit 1.69.0)  serving /abs/path/app.py
  runs in:    /abs/path
  transport:  http  http://127.0.0.1:8000/mcp   health: http://127.0.0.1:8000/health
  auth:       bearer token required
  guardrails: read-only; redacting: access_token
```

One run of the app, the first load or any rerun, may take 120 seconds. For an app that needs longer,
pass `--timeout SECONDS` to `serve`, `config`, `inspect`, `call` or `check`.

An agent gets the same limits from the `get_server_config` tool: `read_only`, `allow_list` (`null` when
there's none), `redacted_keys`, the *names* of the `--user` and `--context` keys, and whether
`set_user` is available. It never returns their values or the bearer token.

A `--set` value is JSON-parsed for typed widgets (so `Age=5` is a number, `Tags=["a","b"]` a
list, `Agree=true` a boolean; `Tags=[a, b]` works too unless an item contains a comma), but for a `text_input`/`text_area` it's stored **literally** — so
`Comment=true` is the string `"true"`, not the boolean — matching what the same value stores over
MCP.
