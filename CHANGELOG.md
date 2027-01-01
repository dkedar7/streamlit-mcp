# Changelog

## Unreleased

- **New:** `call --expect-output TEXT`, `--expect-no-output TEXT` and `--expect-state KEY=VALUE` exit
  1 when the app gives the wrong answer, and say what it showed instead (#143). They also fail if the
  app raised.
- **Docs:** [Find the bugs in an app](https://dkedar7.github.io/streamlit-mcp/find-bugs/), a worked
  example from a broken app to a GitHub Actions check.

## 0.32.0 (2027-01-01)

- **Fix:** with two or more HTTP/SSE clients active at once, a `set_widget` or `click` could be lost
  and reported as a success, fail for no reason, or hang until the timeout (#292). App runs in one
  server process now take turns. stdio, with its single session, was never affected.
- **Fix:** a run that Streamlit ends abnormally is reported as a failure instead of a success or a
  timeout, and an app that calls `sys.exit()` no longer hangs on older Streamlit versions.
- **Fix:** a text widget refuses a list or an object over MCP, rather than storing Python's text for
  it (#292). Numbers and booleans are still accepted as text.
- **New:** `streamlit-mcp example` writes a small app to `app.py` and prints what to run on it, so
  the README's first commands work as written (#162). It never replaces a file.
- **Changed:** an error for a widget that isn't there lists up to 20 available identifiers and
  suggests a close match, on the CLI and over MCP (#152). By @SuNeK9 in #311.
- **New:** `check` ends with what it did *not* check: inputs it can't drive, buttons without
  `--click`, pages other than the landing one, and, with `--probe`, widgets that appear only after a
  change (#292). `--json` has it as `not_checked`. The exit code is unchanged.
- **New:** outputs no longer drop what the app displays. A handled `st.exception` (#87), `st.latex`
  and `st.progress` are read, and anything else, such as an image or a map, is listed in its place
  as `not_captured` with its name (#92).
- **New:** `get_layout` widgets carry the same `schema` as `list_widgets`, so one call is enough to
  write to them (#105).
- **Fix:** `--set "Dates=[2026-01-01, 2026-01-31]"` and `--set "Tags=[a, b]"` work without quotes
  around the items (#93), and `--set` reaches a widget whose label contains `=` (#127).
- **Fix:** `live()`'s own `_smcp_live_v` key no longer shows in the app's `session_state` (#77).
- **New:** `--timeout SECONDS` on `serve`, `config`, `inspect`, `call` and `check` sets how long one
  run of the app may take (#142). The default is now 120 seconds, up from a fixed 30, which a first
  run after installing could pass on imports alone. The error names the flag.
- **Changed:** `serve` no longer prints FastMCP's banner or asks PyPI for a FastMCP update (#139).
  The upgrade it suggested is outside the versions streamlit-mcp supports.
- **Docs:** `--allow` hides widgets and their state, not a value the app displays (#121).
- **Docs:** the roadmap states the project's objectives and the questions already decided.

## 0.31.0 (2026-12-30)

- **New:** `check --probe` sends each widget the values it advertises (every option, both ends of a
  range) and fails one that is refused, reads back differently or makes the app raise (#263).
  Opt-in, because it fires the app's callbacks.
- **Changed:** an app given by an absolute path, as in every MCP client config, runs in its own
  folder, so its relative files and `.streamlit/secrets.toml` are found (#243, #245). A relative path
  still runs in the current folder, as `streamlit run` does. `--cwd DIR` overrides both: use it if
  you serve `/repo/src/app.py` and the app reads files from `/repo`.
- **New:** a `get_server_config` tool tells the agent the server's limits: read-only, allow-list,
  redacted keys (#241). An `@mcp_tool` can no longer use that name.
- **New:** `serve --allow-set-user` adds a `set_user` tool, so one MCP session can test an app as
  several users (#237). Off by default, because it lets the caller act as anyone.
- **New:** a chart output's `fields` names the record keys for its x-axis, series and value (#233).
- **Changed:** `call` prints `session_state` after the outputs, as its `--json` form, MCP and
  `inspect --layout` already did (#149). `--state` alone still prints only the state.
- **New:** releases are listed in the [MCP Registry](https://registry.modelcontextprotocol.io) (#290).
- **Docs:** a page on [which server you need](https://dkedar7.github.io/streamlit-mcp/which-one/),
  this one or Streamlit's own, and a roadmap that puts checking and testing apps first (#307).
- **Fix:** a write that a browser user couldn't make is refused instead of being stored and reported
  as a success. This covers a repeated `multiselect`/`pills`/`segmented_control` member (#89, #122),
  more members than `max_selections`, which also made the widget disappear (#80), a slider between
  its steps (#90), a range with its handles crossed (#101), text over `max_chars` (#97), seconds on
  a `time_input` (#113), a number other than 0 or 1 for a checkbox (#119), and any write or click on
  a disabled widget (#104). Values a user can type, such as 09:07 on a 15-minute `time_input`, are
  still accepted, and so is a value the app itself set.
- **New:** `max_selections` and `max_chars` are in `constraints` and in the write schema.
- **Fix:** `check --adversarial` no longer fails an app because its `time_input` takes a time off
  its step, which a user can type.
- **Fix:** a date range's schema allows the 0 or 1 dates it holds while half-picked (#78).
- **Fix:** `serve` exits with an error when the app file doesn't exist, instead of starting and
  failing every call (#123).
- **Fix:** `call --tool` refuses `--set` and `--click`, which it used to drop silently (#99).

## 0.30.0 (2026-12-30)

- **Fix:** `selectbox`, `radio`, `multiselect`, `select_slider`, `pills` and `segmented_control`
  with a `format_func` can be set by the label they advertise (#107). With a common one like
  `lambda x: f"Week {x}"` no value worked at all, and a label equal to another raw option silently
  selected that other option.
- **Changed:** those widgets report `value` as the label, so it is one of the advertised `options`
  and can be sent back. `session_state` still holds the app's own value. Widgets whose
  `format_func` doesn't change the text, or that have none, are unchanged.
- **Fix:** a `multiselect` with `accept_new_options=True` accepts new values, and both it and
  `selectbox` advertise the flag (#153). AppTest can't add a new value to a `selectbox`; the error
  says so. Thanks to Rainyyyyyyy111 (#295).
- **Fix:** Streamlit's internal `FormSubmitter:` keys no longer appear in `session_state` (#147).
  Thanks to Rainyyyyyyy111 (#296).
- **Fix:** an app that doesn't compile is reported as an `exception` on every surface, and
  `--strict` exits 1 (#86). It used to look like an empty app. Thanks to DX39062 (#298).
- **Fix:** `call --tool` validates and converts arguments as MCP does, before the function runs
  (#76). Thanks to DX39062 (#299).

## 0.29.4 (2026-12-29)

- **Docs:** Known limitations now points multipage apps and already-running apps to Streamlit's
  own agent API, which lists and opens pages and attaches to a running app, instead of to a
  browser MCP server (#292). File uploads still point to a browser server: the agent API can't
  set `st.file_uploader` either. Checked on Streamlit 1.69.
- **Docs:** publishes to PyPI the README comparison with Streamlit's agent API (#301), replacing
  the old "fills the Streamlit gap" line (#292).

## 0.29.3 (2026-12-28)

- **Fix:** a subprocess the app starts can no longer write into the stdio MCP channel (#292).
  Runs already sent `print()` to stderr, but a child process inherited the real stdout: output
  without a trailing newline was glued to the next JSON-RPC message, the client dropped it, and
  the session hung. Under `serve` over stdio the protocol now keeps private copies of stdin and
  stdout, a child's stdout goes to stderr, and its stdin is the null device. That also fixes a
  Windows stall in which any app that started a subprocess hung its call. The CLI's piped output
  (`inspect --json` and the rest) is protected the same way.
- **Fix:** `serve` and `config` refuse an empty `--bearer-token`, as `--bearer-token-env`
  already did, instead of running without auth. `--bearer-token "$TOKEN"` with `TOKEN` unset
  did that (#292).
- **Fix:** a missing app file is reported with how a relative path resolves (against the
  current directory), replacing Streamlit's hint about "the file that calls
  AppTest.from_file()", which hasn't applied since 0.18.1 (#292).

## 0.29.2 (2026-12-27)

- **Docs:** the README's `@mcp_tool` example is now a typed calculator that the app's own button
  shares, with `Field` bounds FastMCP enforces over MCP, in place of a `reset_all` that took no
  arguments and reset nothing (#291). The section opens with when to use it: widgets for
  exploring, `@mcp_tool` for the action an agent repeats.

## 0.29.1 (2026-12-26)

- **Fix:** `config`'s note no longer suggests `--with sklearn` or `--with cv2` when the package
  isn't installed where `config` runs, as under `uvx streamlit-mcp config` (#292). Common import
  names map to their PyPI package (`scikit-learn`, `opencv-python`, `pyyaml`, `beautifulsoup4`,
  ...), and a name that is only the import name is flagged as possibly different on PyPI.
- **Docs:** Known limitations says a `dataframe`/`table` output is pandas' printed form, so a frame
  over 60 rows or a wide one loses its middle, and no call returns the hidden rows (#292, #132).

## 0.29.0 (2026-12-25)

- **New:** `config --with PKG` adds a package to uvx's environment (`uvx --with PKG
  streamlit-mcp serve ...`), and `config --local` launches the `streamlit-mcp` installed in the
  current environment instead of uvx (#292). The default `uvx streamlit-mcp` runs in an isolated
  environment without the app's own packages, so an app importing plotly (say) loaded with zero
  widgets over MCP while `check --mcp` passed locally. `config` now prints a note on stderr
  naming each package the app imports that uvx's environment won't have. The README explains
  both forms beside the client configs.

## 0.28.0 (2026-12-24)

Ten fixes contributed by @feiiiiii5, @Yurii201811, @xianjianlf2 and @rudra337-lgtm. Thank you.

- **New:** MCP `set_widget` and `click` return `introduced_exception`, true when that action is what
  crashed the app (#176, by @feiiiiii5 in #286).
- **Fix:** date, time and datetime sliders take back the ISO values they report. Their bounds are
  advertised in the same form, with the step as `step_microseconds` (#83, by @feiiiiii5 in #266).
- **Fix:** an open `st.dialog` is included in widget lists, layout and output (#155, by @feiiiiii5
  in #267).
- **Fix:** `call` runs `--set` and `--click` in the order they are written (#131, by @feiiiiii5 in
  #283). **Behavior change:** every `--set` used to run before any `--click`.
- **Fix:** `call --tool` awaits an `async def` tool (#156, by @feiiiiii5 in #285) and returns the same
  JSON types as MCP for sets and datetimes (#148, by @feiiiiii5 in #264).
- **Fix:** single-select `pills` and `segmented_control` can be cleared with `null`, unless the app
  sets `required=True` (#137, by @Yurii201811 in #262).
- **Fix:** MCP `list_widgets` and `get_state` report the app's uncaught exception (#108, by
  @xianjianlf2 in #116).
- **Fix:** `inspect` says so when an app has no supported widgets, instead of printing nothing (#150,
  by @rudra337-lgtm in #166).
- **Docs:** which surfaces report unsupported widgets (#141, by @feiiiiii5 in #284).
- **Docs:** Known limitations now names multipage apps (#115), file uploads (#120) and the
  local-file model (#291).

## 0.27.0 (2026-12-22)

- **New:** `check` calls each `@mcp_tool` with no arguments and fails one that raises (#287). A
  crashing read-only tool used to pass `check` at exit 0 while `call --tool` crashed on it.
  Read-only tools are called by default; write tools only with `--click`, since they run the
  app's code; a tool with a required parameter is skipped. Over `--mcp` a result that breaks the
  tool's output schema fails too. `--json` adds a `tools` list of `{name, read_only, status,
  detail}`. **Behavior change:** an app whose read-only tool raises now fails `check`.

## 0.26.1 (2026-12-21)

- **Fix:** `check --adversarial` no longer fails a stepped `number_input` for accepting an
  off-step value (#281). Streamlit's number box commits whatever is typed into it; `step` only
  drives the +/- buttons, so `0.25` in a `step=0.5` box is a value a human can enter, and the
  write path is right to accept it. Only a slider, which a human can only drag between its stops,
  is still probed off its grid (#90). A `number_input`'s bounds and integer type are still probed.

## 0.26.0 (2026-12-20)

- **New:** `check --adversarial` sends each widget values outside what it advertises (below
  `min`/above `max`, off the step grid, a fraction for an integer, the wrong type, an unlisted
  option, a duplicate member, an inverted range, a non-boolean, a date outside its bounds, a time
  off its step) and fails a widget that accepts one (#279). The values come from the widget's
  advertised `schema` and `constraints` only, never from the write path under test. Each widget
  starts in a fresh session. Opt-in, because an accepted value fires `on_change`; `--json` adds an
  `adversarial` list; works with `--mcp`. On Streamlit 1.68 it flags the open #89, #90, #101,
  #113, #119 and #122. Widgets that advertise nothing to violate, such as a `text_input`, whose
  `max_chars` isn't advertised (#97), are skipped.

## 0.25.0 (2026-12-19)

- **New:** `call --mcp` runs the call sequence (`--set`, `--click`, `--tool`/`--arg`, `--read`,
  `--state`) over the MCP protocol (#277), through the same in-memory FastMCP client as
  `check --mcp`, against the server `serve` builds with the same `--read-only`, `--allow`,
  `--redact`, `--user` and `--context`. It is the CLI's only way to call an `@mcp_tool` the way
  an agent does: the result is printed as FastMCP serializes it (a set as a list, a datetime in
  ISO 8601; scalars unwrapped from FastMCP's `{"result": ...}` envelope), and `--arg` values are
  validated against the tool's schema. `--strict` and the exit codes are unchanged. Without
  `--mcp`, `call` is unchanged.

## 0.24.0 (2026-12-18)

- **New:** `check --mcp` runs the check over the MCP protocol (#275). An in-memory FastMCP
  client connects to the server `serve` builds, so each `list_widgets`, `set_widget`, `click`
  and `read_output` goes through JSON-RPC, FastMCP's argument validation and its serialization;
  no subprocess, no port. It also checks the handshake: `initialize` names this version, and
  `list_tools` advertises the core tools and every `@mcp_tool`, with `readOnlyHint` on the
  read-only ones. A server `serve` can't build (an `@mcp_tool` FastMCP rejects) used to pass
  `check`; it now fails `check --mcp`. `--json` adds a `protocol` list. Without `--mcp`,
  `check` is unchanged.

## 0.23.0 (2026-12-17)

- **New:** `check --click` also clicks each enabled button and form submit button, each in a
  fresh session, and fails one when the click is refused or makes the app raise (#273). A
  crashing click handler used to pass `check` because buttons were always skipped. Opt-in,
  because clicks run the app's handlers and their side effects; without it, buttons are still
  skipped and `check` writes nothing new.

## 0.22.1 (2026-12-16)

- **Fix:** `call --read --state` prints both the outputs and session_state (#270). `--state` used
  to win silently, dropping the outputs, including the result of the action just taken, and in
  `--json` the `outputs` and `exception` fields too. With both flags, `--json` prints the full
  `read_output` payload (outputs, session_state, exception), as the agent gets over MCP. Either
  flag alone behaves as before.

## 0.22.0 (2026-12-15)

- **New:** `@mcp_tool(read_only=True)` declares a semantic tool that only reads (#268). It stays
  callable on a `--read-only` server (CLI and MCP), carries the MCP `readOnlyHint` annotation,
  and `inspect` marks it `[read-only]` (`"read_only": true` in `--json`). `--allow` still gates it
  by name. Undeclared tools are still treated as writes and blocked by `--read-only`, so
  existing servers behave as before.

## 0.21.1 (2026-12-14)

- **Fix:** a `color_picker`'s schema now carries the hex rule the write enforces,
  `pattern: ^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$` (#102). It advertised a bare string, so an
  agent following it could send `"red"` and be refused.
- **Fix:** a `select_slider` no longer advertises `min`/`max`/`step`/`integer` in `constraints`
  (#125). They were option indices, so the advertised `min` of `0` was refused while the options
  themselves were accepted. Its `options` (and the schema's `enum`) are the whole domain.
- With these, `check` (#263) no longer passes widgets whose advertised model is wrong in
  these two ways: the model itself is now right.

## 0.21.0 (2026-12-13)

- **New:** `streamlit-mcp check app.py` writes each widget's reported value back to it and
  reports PASS or FAIL per widget (#260). A widget fails when `set_widget` refuses its own
  value, when the write makes the app raise, or when the value read back differs. Buttons
  aren't clicked. Exit 1 on any failure (or an app exception), so it can gate CI; `--json` for
  a machine-readable report. On a datetime `st.slider` it reports the known #83 failure.

## 0.20.2 (2026-12-12)

- **Fix:** an `st.data_editor` datetime cell needs both a date and a time,
  `YYYY-MM-DDTHH:MM[:SS[.f]]`, as its picker sends (#258). A date-only (`"2026-05-20"`) or
  time-only (`"09:30:00"`) string was accepted as success and stored a value that failed the
  cell's own `format: "date-time"`. This completes #256 for datetime columns.
  - **Behavior change:** a date-only string sent to a datetime cell, which 0.19.2-0.20.1
    accepted, is now refused. Send `"2026-05-20T00:00"` instead.
  - A UTC offset must match the column. An offset sent to a naive column, or none to a
    timezone-aware one, crashed the app when Streamlit applied it, while the call reported
    success; both are now refused up front. `column_types` still lists both kinds as `datetime`.

## 0.20.1 (2026-12-11)

- **Fix:** an `st.data_editor` date cell takes only a date (`YYYY-MM-DD`), and a time cell only a
  time (`HH:MM`, `HH:MM:SS`, optionally with a fraction) (#256). The 0.19.2 check accepted any
  string pandas could parse, so a date cell took `"09:30:00"` (read as today at 09:30) or
  `"2026-03-01T09:30:00"`, and a time cell took `"2026-03-01"`, all reported as success. A
  browser's picker can't produce those, and the stored value failed the column's own `format`.
  Datetime cells are unchanged.

## 0.20.0 (2026-12-10)

- **New:** `serve --bearer-token-env VAR` and `--bearer-token-file PATH` read the HTTP/SSE bearer
  token from an environment variable or from the first line of a file (#253). A `--bearer-token`
  value is visible to anyone on the host in the process list and is kept in shell history.
  - All three feed the same guard, so the 401 check, the fail-closed non-loopback rule and the
    startup banner ("bearer token required", never the token) are unchanged.
  - Give only one source. A named source that is unset, empty or unreadable stops `serve` with an
    error; it never falls back to running without auth.
  - Not in this release: `config` still writes the token it's given into the client's header, and
    no environment variable is read unless named. Both are open questions on #253.

## 0.19.3 (2026-12-10)

- **Fix:** an `st.data_editor` date column's cells read as a date, `"2026-01-15"`, in `rows` and
  `table` (#252). pandas wrote them as a midnight datetime, `"2026-01-15T00:00:00.000"`, which
  failed the `format: "date"` the cell schema has advertised since 0.19.2, so the value as read
  wasn't valid against its own schema. Datetime and time columns were already right, and the
  value still round-trips through `set_widget`.

## 0.19.2 (2026-12-08)

- **Fix:** an `st.data_editor` date, datetime or time column now checks its cells (#250). An
  unparseable value such as `"not_a_date"`, `"2026-13-99"` or `12345` was accepted, stored in the
  edits, and reported as success (CLI exit 0 even with `--strict`, MCP `isError` false), while
  Streamlit turned it into an empty cell with only a stderr traceback. A browser's date picker
  can't produce it. It's now rejected up front with the edits so far left intact, as number
  columns have been since 0.15.1 (#218).
  - A cell takes an ISO string (`"2026-01-15"`, `"2026-01-15T09:30:00"`, `"09:30:00"`), or `null`
    to clear it. The check is Streamlit's own parse (`pd.Timestamp`), so any string Streamlit
    stores correctly is accepted; `"now"`/`"today"` are refused because they aren't a fixed date.
  - `constraints.column_types` lists these columns as `datetime`, `date` or `time`, and the
    schema gives each cell `{"type": ["string", "null"], "format": "date-time"|"date"|"time"}`.
    Previously the column was in the schema's column list but had no type.
  - `DateColumn`/`DatetimeColumn` `min_value`/`max_value` in `column_config` aren't checked yet.

## 0.19.1 (2026-12-07)

- **Docs:** the README's trust model showed `GET /health` answering `{"status": "ok"}` and said it
  revealed nothing else, but it answers `{"status": "ok", "server": "streamlit-mcp"}` (#248). The
  `server` field is deliberate (since 0.11.0) and names only the product, as `initialize` does; the
  README now shows the real body and what it leaves out. docs/security.md was already right, and a
  test now checks both against the endpoint.

## 0.19.0 (2026-12-06)

- **New:** an `st.data_editor`'s value includes `table`, the grid as a browser shows it: the
  app's `rows` with the `edits` applied, deleted rows dropped and added rows appended (#242). An
  agent that edited a grid the app never re-renders had only the original rows and a patch, and
  had to apply it itself, where row numbers refer to the original data even after a delete.
  - It's additive: `rows` and `edits` are unchanged. It's on every surface that reports the value
    (`list_widgets`/`get_layout`, `inspect`), and inside a form it shows held edits as the grid does.
  - The value with `table` still round-trips through `set_widget` and is valid against its own
    schema. `table` is read-only like `rows`: a change made only to `table` is refused with a
    pointer to `edits`, rather than silently dropped.
  - It's the editor's own state, not the frame the app gets back (no index, no dtype conversion),
    so what the app computes from the edits is still read from what it renders. This replaces the
    earlier decision not to report an edited table at all.

## 0.18.1 (2026-12-06)

- **Fix:** a relative app path is resolved against the working directory on every surface (#244,
  #91). The README's `streamlit-mcp serve app.py`, run from the app's directory, printed a banner
  naming the right file and then failed every tool call with `AppTest script not found` at a path
  inside site-packages; `inspect app.py` and `call app.py` failed the same way. Streamlit 1.67+
  resolves a relative path against the file that calls `AppTest.from_file` (on the locked 1.58,
  only a missing file was reported at the wrong path). An MCP client config still needs an
  absolute path, since the client starts the server from its own directory.

## 0.18.0 (2026-11-30)

- **New:** `--context key=value` sets what the app reads as `st.context`, on `serve`, `inspect`,
  `call` and `config` (#239). An app that varies by locale or timezone showed only its default
  branch, because AppTest sends no browser context, so e.g. a French UI was unreachable.
  - Keys: `locale`, `timezone`, `url`, `timezone_offset` (integer minutes), `is_embedded`
    (true/false) and `theme` (`light` or `dark`; the issue proposed an object, but Streamlit
    takes the color scheme name). Each value is read as its key's type, not guessed from the
    text as `--user` does, since `timezone_offset` is a number while `locale=123` is a string.
  - Headers, cookies and `ip_address` aren't settable in AppTest, so they're refused up front
    with the supported keys, as are a bad type and an unknown theme.
  - Every MCP session sees the same context. `serve`'s status line names the keys, not the
    values. With no `--context`, nothing changes.
  - Works on the locked Streamlit 1.58 (whose AppTest has no `context`) as well as 1.67+. On
    1.58 a key left out reads as its empty value rather than `None` once any key is set.

## 0.17.0 (2026-11-28)

- **New:** `--user key=value` sets what the app reads as `st.user`, on `serve`, `inspect`, `call`
  and `config` (#235). An app gated on `if st.user.is_logged_in:` crashed with no widgets, and one
  using `st.user.get("is_logged_in", False)` showed only its logged-out branch, so its real UI was
  unreachable over both the CLI and MCP.
  - `--user is_logged_in=true --user email=alice@example.com` renders the logged-in branch;
    `--user is_logged_in=false` the logged-out one. Every MCP session sees the same user.
  - It replaces AppTest's default test user rather than adding to it. Values are strings as
    written, except `true`/`false`/`null` and JSON objects or arrays (so an OIDC `sub` that looks
    numeric stays a string, and `tokens={...}` fills `st.user.tokens`). `is_logged_in` must be a
    boolean.
  - With no `--user`, nothing changes. `serve`'s status line names the keys set, never the values.
  - Works on the locked Streamlit 1.58, whose AppTest has no `user` to set, as well as 1.67+.
  - Not included: an MCP tool to switch users mid-session (the issue's optional `set_user`).

## 0.16.1 (2026-11-26)

- **Fix:** a Plotly area chart read as `plotly line chart`, though `st.area_chart` reads
  `area chart` (#231). A filled scatter trace is now `plotly area chart`. This covers
  `go.Scatter(fill="tozeroy")` and the like, and `px.area`, which sets no `fill` but a
  `stackgroup` that Plotly fills. A stack drawn with `fill="none"`, and a `fill="toself"` shape,
  keep their line or scatter label. The records were already right.

## 0.16.0 (2026-11-25)

- **New:** `st.plotly_chart` is a `chart` output (#229). It was dropped from every read surface,
  though Plotly is the charting library Streamlit apps use most and the figure carries its data.
  - It's read from the figure JSON Streamlit sends, so plotly isn't a dependency. Plotly's
    base64 typed arrays (how it writes numpy and pandas data) are decoded.
  - Scatter, line and bar traces become records of `{x, series, value}`, the shape of a native
    chart of several series, under the same 200-point cap, cut along x. A trace's series is its
    name, or for a single unnamed trace (Plotly Express) the y-axis title. A horizontal bar reads
    its categories from `y`.
  - Other trace types (histogram, box, pie, maps, 3-D) aren't read: a histogram's bars are
    computed from raw samples, so its samples would misstate what's plotted. The text names them
    as not captured, so the chart still shows.

## 0.15.5 (2026-11-24)

- **Fix:** a `data_editor`'s reported `value` failed the `schema` it advertises (#227). The value
  is `{rows, edits}`, but the schema described only the `edit`/`add`/`delete` patch, with
  `additionalProperties: false`. It was the only widget whose value failed its own schema.
  - As for every other widget (#57), the value as read is now a valid write: sending
    `{rows, edits}` back replaces the edit state with the one it holds, so the table read earlier
    is restored. The edits go through every check a patch does (rows, columns, cell types,
    `column_config` rules, disabled columns, a fixed set of rows).
  - `rows` is optional. If it's sent, it must match the app's data, since only `edits` change
    the table.
  - The schema gains `rows` and `edits`. `edit`/`add`/`delete` are unchanged and still
    accumulate, so existing callers aren't affected.
  - An empty disabled cell in an added row is no longer stored, so the state stays within the
    schema.

## 0.15.4 (2026-11-23)

- **Fix:** a form built with `st.form(..., clear_on_submit=True)` never cleared (#225). After the
  submit, its fields kept reporting the submitted values on every later read, while a browser
  shows them reset. AppTest has no frontend, and the frontend is what does the clearing. Now
  the fields read as their defaults right after the submit, which itself still runs with the
  submitted values. This matches the browser exactly: Streamlit's frontend resets each field as
  a new *unsubmitted* form value, so `session_state` keeps the submitted values until the next
  submit, which sends the defaults unless the fields are set again. Defaults come from each
  widget's own Streamlit deserializer, and a `data_editor` in the form clears its edits.

## 0.15.3 (2026-11-22)

- **Fix:** a disabled `data_editor`, or a disabled column, could still be edited (#223). The edit
  landed and the call reported success, though a browser shows both read-only. AppTest's
  disabled-widget guard never ran, because editor edits go through `session_state`.
  - A whole editor built with `disabled=True` now rejects every edit with the standard
    disabled-widget message. `null` (a reset) is still allowed.
  - A column disabled with `disabled=[...]` or `column_config` `disabled=True` rejects edits,
    including clearing a cell. In an added row, its cells must stay empty.
  - Disabled columns are listed in `constraints.disabled_columns` and left out of the write
    schema.
  - `step` and `required` still aren't checked.

## 0.15.2 (2026-11-20)

- **Fix:** a `data_editor` cell ignored the app's `column_config` value rules (#220). A
  `SelectboxColumn` cell took any string, and a `NumberColumn` cell took numbers past its
  `min_value`/`max_value`. A browser's cell editor can't produce either, yet both were stored and
  reported as success. Both are now rejected with the table left as it was, using the same
  messages as a standalone `selectbox` / `number_input`:
  `'BOGUS' is not a valid option for status in edit of row 0; choose one of ['open', 'closed']`.
  The rules are advertised in `constraints.column_rules` and in the widget schema (`enum`,
  `minimum`, `maximum`). Other `column_config` settings, such as `step`, `disabled` and
  `required`, aren't checked.

## 0.15.1 (2026-11-19)

- **Fix:** a `data_editor` cell value wasn't checked against its column's type (#218). A string
  sent into an integer column was accepted, then Streamlit coerced it to `NaN` with only a stderr
  traceback, and the call reported success (even with `--strict`). The bad edit also stayed in
  place for later calls. Integer, number, boolean and all-string columns are now type-checked
  the way a browser's cell editor is: a value that doesn't fit is rejected and the table is left
  as it was (`qty in edit of row 0 must be an integer; got 'not_a_number'`). An integral number
  such as `4.0` is accepted in an integer column as `4`, and `null` still clears a cell.
  The column types are advertised in `constraints.column_types` and the widget schema, so an
  agent can see them before writing. Other columns, such as dates, aren't checked.

## 0.15.0 (2026-11-19)

- **Feature:** `st.data_editor` is now a drivable widget instead of an unsupported element (#204).
  `set_widget` (and `call --set`) takes Streamlit's own edit protocol:
  `{"edit": {"0": {"qty": 5}}, "add": [{"qty": 1}], "delete": [1]}`. Row numbers are positions
  in the app's original data, edits accumulate, and `null` resets the table. Adding or deleting
  rows needs `num_rows="dynamic"` (advertised as `constraints.dynamic`); an unknown row or column
  is rejected without changing anything. Inside an `st.form`, edits are held until submit.
  Its value is `{"rows": <the app's original data>, "edits": ...}`: AppTest never holds the
  edited table, so read the result from what the app renders.

## 0.14.4 (2026-11-18)

- **Fix:** an altair or `vega_lite_chart` chart's summary listed columns the chart doesn't draw
  (#216). What a chart plots was taken as every column but the x-axis and colour, so a frame
  carrying an extra `notes` column read `revenue, notes over Jan, Feb, Mar`. The plotted field
  now comes from the chart's own `y` encoding (`x` for a horizontal chart): `revenue over Jan,
  Feb, Mar`. Fields used only for tooltips or detail aren't counted as plotted. `data` still
  returns every column, unchanged.

## 0.14.3 (2026-11-17)

- **Fix:** a one-column native chart whose column is named `x` came back as
  `chart (data not readable)` with no data (#213). Its generated index was renamed to `x` too,
  and two columns with one name can't be serialized. Generated columns now take a name only if
  the chart's own columns don't use it: here the index becomes `index`, and the chart reads
  `line chart: x over 0, 1, 2 (3 points)`.
- **Fix:** a chart drawn with `horizontal=True` summarized its axes inverted (#215):
  `bar chart: region over 10, 20, 30` instead of `sales over east, west, north`. Streamlit draws
  it by swapping the x and y channels, so when `x` holds the measured values and `y` doesn't, `y`
  is now read as the axis. A horizontal chart summarizes exactly like its vertical twin.

## 0.14.2 (2026-11-15)

- **Fix:** a chart's summary assumed its x-axis column was named `x` (#211). A native chart of a
  DataFrame with a named index (`month`), or one built with an explicit `x=`, keeps that name,
  so the summary listed raw columns (`month, series, value`) and the 0.14.1 x-axis cap fell back
  to a flat cut. The x-axis and colour fields are now read from the chart's own encoding:
  `revenue, cost over 2026-01, 2026-02, 2026-03` either way, `a, b over 1, 2, 3` for
  `x="t", y=["a", "b"]`, and `sales by region (east, west) over Mon, Tue` for an explicit
  `color=`. Charts built with explicit columns (altair, `vega_lite_chart`) now read `y over x`
  too, instead of listing their columns.

## 0.14.1 (2026-11-14)

- **Fix:** a capped multi-series chart returned an incoherent subset (#209). Native charts send
  their points series by series, so cutting the first 200 kept the leading series whole and cut
  the last one short or dropped it, while the summary still listed it. A chart of several series
  is now cut along the x-axis: `data` holds the first x-values for every series, and the summary
  says so (`data has the first 66 of 80 x-values, for all 3 series`).

## 0.14.0 (2026-11-13)

- **New:** charts are read as outputs (#207). `st.line_chart`, `bar_chart`, `area_chart`,
  `scatter_chart`, `altair_chart` and `vega_lite_chart` were dropped from every read surface, so
  an agent driving a dashboard saw its metrics and tables but not its charts. Each is now an
  output of kind `chart` with a one-line summary (`line chart: revenue, cost over Jan, Feb, Mar
  (6 points)`) and a `data` field holding the plotted records, capped at 200 points. Native
  charts' generated column names become `x`, `series` and `value`. Other outputs keep their
  `{"kind", "text"}` shape. Plotly, pyplot, maps and images are still not captured.

## 0.13.0 (2026-11-12)

- **New:** `config --client vscode` prints a `.vscode/mcp.json` block (#203). VS Code reads a
  `servers` key with an explicit `type` (`stdio`, `http` or `sse`) and silently ignores the
  `mcpServers` block the other clients use, so the generic output never loaded there. The server
  command, URL, bearer header, guardrail flags and bind check are the same as for every client.

## 0.12.0 (2026-11-10)

- **New:** `serve` prints a startup status block to stderr (#201): the app path, the transport
  with its connect URL and, for HTTP/SSE, the `/health` URL, whether a bearer token is required,
  and the active guardrails (read-only, allow-list, redacted keys). It is built from the guard
  the engine enforces, so it shows what actually took effect, and it never prints the token.
  stdout is untouched, so stdio's JSON-RPC channel stays clean.
- **Fix:** a `--bearer-token` passed with the stdio transport was silently ignored (#146). The
  status block now says it has no effect there and to use `--transport http` or `sse`.
- `config` and the status block share one URL helper, so they agree on where the server is.

## 0.11.1 (2026-11-09)

- **Docs:** the README and `--redact`'s `--help` no longer overpromise (#199). They said a
  redacted key "never leaves the server" and is withheld "on any read", but `--redact` scrubs
  `session_state` only: if the app renders the value into an output, `read_output`/`get_layout`
  still return that text. `docs/security.md` already stated this limitation; the README (the
  PyPI page) and `--help` now say the same. Behavior is unchanged.

## 0.11.0 (2026-11-08)

- **New:** `GET /health` (and `/healthz`) on `serve --transport http|sse` answers
  `200 {"status": "ok", "server": "streamlit-mcp"}`, with or without `--bearer-token` (#197).
  Until now there was no URL an orchestrator could probe for liveness: with a token set, `/mcp`
  fails closed with 401. The endpoint is reachable without the token, so it deliberately
  returns no app path, state or version numbers. Use `--version` or the MCP handshake for
  versions. The MCP endpoint still requires the token.

## 0.10.2 (2026-11-07)

- **Fix:** `config` no longer prints wiring that `serve` refuses to start (#195). With
  `--transport http|sse` on a non-loopback host and no `--bearer-token`, it printed a `serve`
  command that fails closed. It now applies the same check as `serve`, through one shared
  function, and exits 1 with the same message.
- **Fix:** for a wildcard bind (`--host 0.0.0.0` or `::`), `config` gives the client
  `http://127.0.0.1:…` rather than the unconnectable wildcard, and notes on stderr that a client
  on another machine needs this machine's address. An IPv6 host is bracketed in the URL.

## 0.10.1 (2026-11-06)

- **Fix:** redacting a widget no longer changes its advertised schema (#193). A widget's schema is
  built from its current value: whether it's nullable, a range pair, or a multi-select. 0.10.0
  withheld the value *before* building it, so a redacted text input or selectbox advertised
  `null` as valid (and added it to the enum), which `set_widget` then rejected. The schema is now
  built first and the value withheld afterward, so a redacted widget advertises exactly the
  schema it would without `--redact`.

## 0.10.0 (2026-11-05)

- **New:** every widget reports the **`form`** it belongs to (#189), on `list_widgets`,
  `get_layout` and `inspect` (`[form: login]`); it is `null` outside a form. In an app with two
  forms an agent had no way to tell which submit button sends which fields, and the wrong one
  silently discarded the held fields. It now clicks the submit whose `form` matches.
- **New:** **`--redact <key>`** on `serve`, `call`, `inspect` and `config` (#191). The named
  `session_state` key is dropped from every read: `get_state`, `read_output`, `get_layout`, and the
  state a write returns. It covers keys that aren't widgets, such as a token an app stores after
  login, which `--allow` deliberately keeps. A redacted widget is still listed and settable, but
  its value is withheld (`"redacted": true`).
- **New:** **`streamlit-mcp config <app>`** prints ready-to-paste MCP client wiring with the app
  path made absolute (#190). The default is an `mcpServers` JSON block, and
  `--client claude-code` prints a `claude mcp add` command. Guardrail flags carry into the server
  command, and `--transport http|sse` prints the URL wiring (with the bearer header). It warns if
  the app file doesn't exist.

## 0.9.2 (2026-11-02)

- **Fix:** every identifier `list_widgets` advertises now resolves to the widget it was advertised
  for (#186). A keyed widget is advertised by its key, but `_find` also matched it by its label. A
  keyed `st.text_input("Search", key="q")` therefore took the handle of a button advertised as
  `Search`: `click("Search")` failed with "'Search' is not a button", and
  `set_widget("Search", ...)` wrote the text input while reporting success. `_find` now matches
  each widget against its own advertised handle first, and both sides compute that handle with
  one shared function. Naming a keyed widget by its label still works when no other widget is
  advertised under that label.

## 0.9.1 (2026-11-01)

- **Fix:** an out-of-range rejection states the bound in the same form the schema advertises
  (#182). 0.8.0 taught integer widgets to advertise `"maximum": 120`, but the rejection message
  read the raw AppTest bound and said `maximum is 120.0`. The same message showed a date bound as
  `datetime.date(2026, 6, 30)` rather than the `'2026-06-30'` a caller sends (#145). Both came from
  the bound being read in two places; the check now uses the schema's accessor.

## 0.9.0 (2026-11-01)

Forms work again on current Streamlit, and a long-running HTTP/SSE server is safe to leave
running: calls on one session are serialized and old sessions can be discarded.

- **Fix:** the documented **`st.form` flow works on Streamlit 1.64+** (#151). `set_widget` used to
  write a form field and rerun at once. From ~1.64 that rerun discards the pending value, so Submit
  sent the *defaults* while every set had reported success. Earlier versions failed the other way:
  the field committed to `session_state` with no submit at all (#130).

    A form field is now held until its form's submit button is clicked, and the click sends every
    held field in the same rerun, which is what a browser does. Until then the widget shows the
    value you set, while `session_state` and the app's output are unchanged. A held value survives
    other interactions before Submit, and each form's fields go only with that form's submit.
    Invalid values are still rejected when set.

- **Fix:** **concurrent calls on one session are serialized** (#178). FastMCP runs tools in a
  threadpool, so two in-flight calls on one HTTP/SSE session drove the same AppTest from two
  threads. That was worse than the README's caution suggested: 10 concurrent `click`s on one
  session wedged AppTest until its 30s run timeout. A second call on a session now waits for the
  first, different sessions still run in parallel, and creating a session is atomic (two
  first-touch calls used to build and run the app twice).

- **New:** **`serve --session-ttl SECONDS` and `--max-sessions N`** (#179). Every client session
  used to live for the life of the process. A session idle past the TTL, or the least recently used
  one beyond the cap, is discarded, and that client's next call starts a fresh app session. A
  session with a call in flight is never discarded. Both are off by default, so nothing changes
  unless you set them.

- **CI:** tests now also run against the **newest Streamlit/FastMCP the dependency constraints
  allow**, weekly and before every release, as well as against the lock. CI only ever ran the
  locked Streamlit 1.58 while a fresh install got 1.65+, which is how #151 shipped unnoticed.
  One test that hard-coded 1.58's inability to deselect a `st.pills` (1.66 can) now asserts the
  real invariant instead: a clear either lands or is rejected, never a silent no-op.

- **Docs:** the README and security page describe the new session behaviour in place of the old
  "not disposed" / "no locking" caveats. `docs/security.md` had kept the stale "output capture is
  planned" line that 0.8.0 fixed only in the README (#75). Usage now says `--arg` values are JSON,
  like `--set` (#168).

**Behavior changes:** setting a form field no longer changes `session_state` or reruns the app
until the form is submitted. On Streamlit ≤1.63 a field used to commit immediately; code relying
on that should click Submit.

## 0.8.0 (2026-10-31)

The newest nightly-dogfood findings. Most of them are one bug found five times: a numeric widget
accepted a value it can't hold and reported success. Rather than patch each report, number_input
and slider now go through **one** write guard, and integer-ness comes from the widget's declared
type instead of being guessed from its current value.

- **Fix:** a numeric `number_input` / `slider` (every handle of a range, too) now rejects, up
  front and with the prior value intact:
    - a **boolean** — `bool` is an `int` subclass, so `true` was stored as `1` while `"maybe"` was
      rejected (#164 number_input, #169 slider);
    - **NaN / ±inf** — NaN fails every comparison, so it passed the bounds check and AppTest reset
      the widget to its *default*, wiping a prior valid value at `isError=False` (#158);
    - a **fractional value on an integer widget** — including an empty `value=None` integer
      input, which the old guard skipped because it had no current value to inspect (#161), and
      an integer `slider`, which had no guard at all (#79).

    A slider set from a string (`--set vol=55`) is now converted like a number_input, so
    `vol=maybe` gets a clean message instead of a leaked `could not convert string to float`.

- **Fix:** an integer `number_input`/`slider` advertises `{"type": "integer"}` with integer
  bounds, not `{"type": "number", "minimum": 0.0}` — a schema that invited the very fractional
  value it then rejects (#98). `constraints` carries `"integer": true` for these widgets.

- **New:** every widget model carries **`disabled`** (#160). A disabled widget rejects writes
  just as it does for a browser user; an agent can now see that before spending a call on it.

- **Fix:** a `st.metric` delta now carries its **colour's verdict** — `Error rate: 5% (+2%, bad)`
  vs `Revenue: $4,210 (+8%, good)` (#174). The sign alone doesn't say it: `delta_color="inverse"`
  paints a rising error rate red, and the two used to read byte-identically. A neutral
  (`delta_color="off"`) delta adds nothing.

- **New:** **`st.toast`** text is captured as a `toast` output (#170) — usually the app's answer
  to the action an agent just took ("Saved!"). It is reported after the document-order outputs,
  since a toast floats over the page rather than sitting at a position in it.

- **Fix:** CLI `call` parses each `--set` against the app *as it stands at that point*, so a
  widget revealed by an earlier `--set` (a "show advanced" checkbox) gets the #43/#54 handling:
  `comment=true` stays `"true"` rather than becoming `'True'`, and a revealed `["true","false"]`
  selectbox accepts its own options (#172).

- **Fix:** the MCP `initialize` handshake reports streamlit-mcp's version, not FastMCP's (#84);
  `--version` also names the installed Streamlit, which governs AppTest's behaviour (#167, part).

- **Docs:** the README's "known limitations" no longer calls `st.write`/`st.error` capture
  "planned" — it shipped in 0.7.0 (#75).

**Behavior changes:** integer widgets' schemas say `integer` (a schema-validating client now
rejects `30.5` client-side, which the server already rejected). Widget models gain a `disabled`
key. Metric text gains `, good`/`, bad` when the delta is coloured. `outputs` may contain `toast`
entries. Writes that used to "succeed" with a boolean, NaN or a truncated fraction now fail.

## 0.7.1 (2026-07-19)

Documentation fix. `README.md` is the PyPI long description, so this correction is the point of
the release — the text was wrong on the project page.

- **Fix:** the README listed `st.pills`, `st.segmented_control` and `st.feedback` as supported
  and, six lines further down, among the input widgets streamlit-mcp **"can't drive"** (#72). The
  0.7.0 promotion updated the same sentence in `docs/usage.md` and missed the README's, so a
  reader going top-to-bottom hit a direct contradiction on a headline 0.7.0 capability — and the
  second claim was simply false. The undrivable list now reads `file_uploader`, `camera_input`,
  `audio_input`, `chat_input`, `data_editor`, which matches what the code reports.

- **Internal:** CI now guards the two classes the nightly dogfood routine keeps finding first.
  The routine installs the published package clean-room and follows the docs verbatim, so it is a
  doc-conformance tester by construction and every doc/behaviour gap is a guaranteed find. The
  docs' widget lists are now asserted against `SUPPORTED_KINDS`/`UNSUPPORTED_ELEMENTS` (in *both*
  docs — checking only one is how #72 escaped), and text↔`--json` surface parity is asserted
  across the whole command matrix rather than one surface at a time, which is what let #1 → #58 →
  #64 keep re-opening.

## 0.7.0 (2026-07-19)

Widens what an agent can **see** and **drive**, plus one crash-reporting false positive. The
supported list turned out to be stale rather than accurate — three widgets it called undrivable
are drivable, and the read surface had a larger gap than any of them.

- **New:** an agent can now see the **status and data outputs** an app renders, not just its prose.
  Previously only `title`/`header`/`subheader`/`markdown`/`caption`/`text` were reported, so an
  agent that filled a form and clicked submit **could not tell whether the app answered
  `st.success("Saved")` or `st.error("Name is required")`** — the outcome of its own action was
  invisible, leaving it to re-read widget values and guess. Adds the status kinds (`success`,
  `error`, `warning`, `info`) and the data kinds (`metric`, `code`, `json`, `dataframe`, `table`).

    A `metric` is assembled rather than stringified — its `value` is the bare number, so a
    dashboard of four metrics read as four anonymous numbers; it now reports as
    `Total: $4,210 (+8%)`. Output text is capped, because `st.json` serializes a whole structure
    (~11 KB for a 2000-element list) where a DataFrame self-truncates, and one output should not
    crowd out the rest of the app.

- **New:** `st.pills`, `st.segmented_control` and `st.feedback` are **supported widgets**, no
  longer reported as undrivable. `pills` and `segmented_control` share the `button_group` protobuf
  name in the element tree — which is why they were written off — but Streamlit's typed accessors
  tell them apart, so they are driven under the names you write in the app. A `feedback` widget's
  scale (`thumbs` 0-1, `faces`/`stars` 0-4) is read off the widget proto by enum name.

    All three corrupt silently when driven naively, so each is guarded up front, in the tradition
    of #12/#31/#55: a bad option on a single-select **reverts with no exception**; a bad member of
    a multi-select is **silently dropped** (`['y','NOPE']` lands as `['y']` — a partial write
    reported as success, #33); and an out-of-range `feedback` rating is neither rejected nor
    reverted but **stored** — `5` on a 5-star widget, `99`, `-1` all stuck. A `selection_mode` is
    not exposed by Streamlit, so the value's shape is the signal (a list means multi), the same
    signal a range widget gives.

- **Fix:** a deliberate **`st.exception(e)` is no longer reported as an app crash** (#69). It is
  the documented way to *show* a handled error, but every exception element was read as the app's
  uncaught exception — so an app that handles errors correctly looked broken on every surface, and
  `--strict` failed CI for it. Streamlit offers nothing that separates the two directly (there is
  no `SCRIPT_STOPPED_WITH_EXCEPTION` event, and a caught exception displayed on purpose carries a
  real stack trace just like a crash), but an uncaught exception **halts the script** — so anything
  rendered after an exception element proves it was deliberate. Deliberately partial: a lone
  `st.exception(e)` as an app's final statement is indistinguishable from a crash and keeps
  reporting, because missing a real crash would break the guarantee #27/#58/#64 exist to give.

**Behavior changes:** `read_output`/`get_layout` now report more output kinds, so an agent reading
`outputs` sees entries it did not before (additive; existing kinds are unchanged, and `exception`
is deliberately excluded so a crash is not duplicated into `outputs`). `pills`,
`segmented_control` and `feedback` move out of `unsupported` and into `widgets`, and are settable.
An app that only ever displayed a handled exception no longer reports an `exception` field and no
longer exits non-zero under `--strict`.

## 0.6.0 (2026-07-18)

Two self-consistency fixes from the nightly dogfood run, both instances of the same theme the
0.5.x line has been working through: **the tool must not contradict itself across its own
surfaces**. Also carries the 0.5.1 fix below, which was never published separately.

- **Fix:** a widget built from **non-string options** (`st.selectbox("Year", [2023, 2024, 2025])`)
  no longer reports a `value` that violates the `schema` the same call advertises (#62). It read
  back `value: 2023` (int) against `{"type": "string", "enum": ["2023","2024","2025"]}` — a value
  that is neither a member of nor the type of its own schema, so a schema-validating agent balked
  at output the tool itself emitted. #51 fixed only the *write* path (`set_widget` matches on
  string form); the advertised model stayed self-inconsistent. The `enum` now carries **both**
  forms — `[2023, 2024, 2025, "2023", "2024", "2025"]` — so the reported value is always a member,
  and **any** option can be set in either form, not just the one currently selected.

    Streamlit hands over options already stringified, so the current value's type is the only
    evidence of the real option type available at runtime. It's used to recover every option's
    typed form, guarded by a round-trip check so a typed member always denotes the option it came
    from: a mixed list (`[1, "two", 3.0]`) keeps the unrecoverable options in string form, and
    `bool` gets its own mapping (`bool("False")` is `True`). A widget with **nothing selected**
    (an untouched `st.multiselect("Nums", [1,2,3])`) offers no such evidence and keeps the string
    form — still correct and settable, just less informative.

- **Fix:** a command's `--json` form now carries the app-level `exception` its own **text** form
  prints (#64). 0.5.0 (#58) made all four text CLI forms report a crashed app, but bare
  `inspect --json` and `call --state --json` still dropped it — so within the *same command* the
  human saw `exception: boom` and a script doing `inspect --json | jq .exception` got `null`.
  Those two payloads come from `list_widgets`/`get_state`, which legitimately don't carry the
  field (they mirror MCP tools that don't), while `get_layout`/`read_output` do. The value is now
  injected once per command wherever it's missing, rather than being plumbed surface by surface —
  the pattern that let this family (#27 → #58 → #64) keep re-opening. The **MCP contract is
  unchanged**; this is a CLI text↔`--json` parity fix, and it closes a gap against the documented
  guarantee that the exception is surfaced on every read surface.

**Behavior changes:** a non-string-option `selectbox`/`radio`/`select_slider`/`multiselect` now
advertises a mixed-type `enum` (both the typed and string form of each option) and no longer
carries `"type": "string"`, since a mixed enum has no single JSON-Schema type; pure-string-option
widgets are untouched. `inspect --json` and `call --state --json` gain an `"exception"` field when
the served app raised — a healthy app's payload is byte-identical to before. No previously-correct
set stops working.

Thanks to [@Sanjays2402](https://github.com/Sanjays2402) for #63, which found and fixed the
non-string-option schema inconsistency.

## 0.5.1 (2026-07-16 — never published separately; shipped in 0.6.0)

Completes the null-placeholder fix from 0.5.0 (#57), which covered only `selectbox`/`radio` and
left the other widgets that legitimately hold `value: None` broken the same way (#60). The whole
class is now handled by **one shared path** — schema nullability keyed on the value, and a single
kind-agnostic write path — so it can't re-open widget-by-widget.

- **Fix:** a `text_input`/`text_area` built with `value=None` (the "empty field" placeholder) no
  longer **corrupts its value on write-back**. Echoing its reported `value: null` back over MCP —
  `set_widget("name", null)` — stored the literal string `"None"` and returned `isError=False`:
  the value an agent just read couldn't be sent back, state was silently mutated to a wrong value,
  and the failed round-trip was reported as success. The `str(value)` coercion added for #43 (so a
  JSON-typed value on a text field becomes its string — `True` → `"True"`) wrongly caught `None`,
  the field's own no-value sentinel. `None` now passes through and round-trips as `null`. (Non-None
  values still stringify, as #43 intends.)

- **Fix:** the `None`-placeholder **schema is now nullable for every widget that reports
  `value: null`**, not just `selectbox`/`radio`. A `text_input`/`text_area`/`number_input` (and
  `date_input`/`time_input`) built with `value=None` advertised `value: null` against a
  non-nullable schema (`{"type": "string"}` / `{"type": "number"}`), so a schema-validating agent
  balked at a value the tool itself emitted — the (b)-half of #57, left unfixed for non-option
  widgets. `tool_schema_for` now widens the schema to allow null whenever the reported value is
  null, uniformly (`{"type": ["string","null"]}`, `{"type": ["number","null"], …}`), so the
  reported value always satisfies its own schema.

- Under the hood, `set_widget(id, null)` is now one **kind-agnostic** operation ("return the widget
  to its no-value/no-selection state"): a `value=None`/`index=None` placeholder of any kind accepts
  null and round-trips it; a regular widget (a `selectbox` with a default, a plain `text_input`, a
  `number_input` with a value) has no no-value state and **rejects null atomically** — with its
  prior value intact — instead of silently keeping it (text previously stored `"None"`; a regular
  `number_input`/`selectbox` silently no-op'd or reset to default). One documented rule per the
  issue's suggestion, so the next placeholder-capable widget is covered for free.

**Behavior changes:** a `value=None` `text_input`/`text_area`/`number_input`/`date_input`/
`time_input` now advertises a nullable schema (`["…","null"]`) instead of the bare type, and
`set_widget(id, null)` on such a widget round-trips (text no longer stores `"None"`); a regular
widget of those kinds now rejects `null` where text used to store `"None"` and number silently
ignored it. No previously-correct set stops working.

## 0.5.0 (2026-07-15)

Two more fixes from the nightly dogfood routine — both restoring fidelity between what a surface
reports and what it accepts, the same through-line as 0.4.0.

- **Fix:** a **placeholder** `selectbox`/`radio` (built with `index=None` — the ubiquitous
  "please select…" pattern) now round-trips its no-selection value (#57). Its value is reported as
  `null`, but that `null` (a) violated the widget's own advertised `schema` — `list_widgets`/
  `inspect --json` emitted `enum: [...options]` with no `null`, while reporting `value: null` — and
  (b) was **rejected on write-back**: `set_widget("choose", null)` failed with "None is not a valid
  option", even though `null` is exactly the value the tool just reported. So the round-trip was
  broken for the whole placeholder class: an agent read `value: null` and couldn't send it back.
  Two coordinated changes: the schema is now **nullable when the value is null**
  (`{"type": ["string","null"], "enum": [...options, null]}`), so the reported value satisfies its
  own schema; and `set_widget(id, null)` **clears the selection** back to the placeholder (a real
  "reset this filter" operation AppTest supports). A *regular* (`index=0`) selectbox/radio, which
  genuinely has no no-selection state, still rejects `null` — with the prior value rolled back, so
  the set stays atomic. (That path can't be pre-validated: AppTest exposes no "is nullable" flag
  and silently keeps or default-resets a non-nullable widget set to `null`, so it's caught by
  setting `null` and verifying the selection actually cleared — sound because `null` is never a
  value-corrupting write to attempt.)

- **Fix:** the human text CLI now **surfaces a served app's uncaught exception**, matching `--json`
  and MCP (#58). When an app raises, the exception is captured in the structured `exception` field
  and reported on `--json` (`call`/`inspect`) and over MCP (`read_output`/`get_layout`) — but the
  default text CLI dropped it, printing only the partial render with **`exit 0`** and no error line,
  so a crashed app looked like a clean, successful run (and only Streamlit's raw stderr traceback
  hinted otherwise — the very dump #27 keeps off the protocol channel). This broke the headline
  human↔agent parity guarantee on the error surface. `call --read`, `call --state`, and
  `inspect --layout`/bare `inspect` now print an `exception:` line matching what `--json`/MCP carry.

- **New:** a **`--strict` flag** on `call` and `inspect` makes them **exit non-zero** when the
  served app raised an uncaught exception, so a crashed app is detectable in CI/scripts without
  parsing `--json` for a non-null `exception` (`streamlit-mcp call app.py --read --strict || …`).
  Default behavior is unchanged: an app-level exception is a *reported field*, not a failure — over
  MCP it returns with `isError=False`, and the CLI mirrors that with `exit 0` unless `--strict` is
  set. (A guardrail/load error is a real failure and still exits non-zero regardless.)

**Behavior changes** (why this is a minor bump): a placeholder `selectbox`/`radio` advertises a
nullable schema (`["string","null"]`) instead of the bare `string` enum, and `set_widget(id, null)`
on such a widget now succeeds where it used to error; the text CLI prints an `exception:` line for a
crashed app where it previously printed nothing. No previously-working set stops working, and the
default exit codes are unchanged.

## 0.4.0 (2026-07-13)

Five fixes from the nightly dogfood routine, all of the same family: the widget model lost
**type, arity, or placement** fidelity, so a value an agent read back could not be sent back.

- **Fix:** a widget built from **non-string options** (`st.selectbox("Pick", [1, 2, 3])` — a very
  common pattern) can now be set to its natural typed value (#51). AppTest stringifies a widget's
  options but reports its value in the real type, so such a widget advertised
  `options: ["1","2","3"]` while reading back `value: 1` — and `_validate_choice` compared the
  incoming value against the *stringified* options, rejecting `2` (a genuine option, and the same
  type as the value the tool had just advertised) as "not a valid option". The whole class of
  numeric/non-string-option widgets was undrivable on the CLI and misrepresented over MCP, breaking
  the `list_widgets` → `set_widget` round-trip. Membership is now compared on the string form of
  both sides, so **both** the typed value (`2`) and the option's string form (`"2"`) are accepted —
  AppTest resolves either to the real option. A value that genuinely isn't an option is still
  rejected. (Also: a **fractional value on an integer `number_input`** — `Score=30.5`, which
  AppTest silently truncated to `30` while reporting success — is now rejected up front.)

- **Fix:** unsupported widgets placed through a **container accessor** are no longer silently
  dropped (#52). `detect_unsupported` regex-scanned the source for the literal `st.<name>(` form,
  so `st.sidebar.file_uploader(...)`, `col.camera_input(...)`, `container.download_button(...)` and
  `tab.data_editor(...)` — the sidebar and columns idioms most real apps are built from — matched
  nothing and were reported nowhere, on any surface. That is exactly the failure the "never
  silently dropped" guarantee exists to prevent: an agent introspecting such an app got no
  indication the widget existed. The scan now parses the source as an **AST** and matches the call
  node's attribute, so any receiver is caught (including an aliased `import streamlit as sl`), and
  occurrences in comments and string literals — previously reported as real — no longer are.
  (The runtime element tree can't serve as the detector: AppTest names nodes after their protobuf
  type, so `st.data_editor` arrives as `dataframe`, indistinguishable from a plain `st.dataframe`
  output, and pills/segmented_control/feedback all collapse into `button_group`.)

- **Fix:** `st.form` is now a **supported flow**, and `form_submit_button` is no longer
  double-reported (#53). It was listed *both* as a supported, clickable `button` **and** as
  `unsupported` with the reason "drive it another way" — which was simply false: clicking it
  submits the form and runs its body, over the CLI and MCP alike. An agent reading `get_layout`
  reasonably concluded it could not submit the form, and gave up on an interaction it was fully
  capable of performing. `form_submit_button` is dropped from `UNSUPPORTED_ELEMENTS`; a form is
  driven the way a human drives it — set the fields, then click the submit button.

- **Fix:** the CLI no longer JSON-pre-parses a `--set` value that **is one of the widget's own
  options** (#54). An option widget whose options are genuinely strings that look like JSON tokens
  (`["true","false"]`, a `["1","2","3"]` version picker) could not be set from the CLI at all:
  `--set "Env=true"` was pre-parsed to the boolean `True`, matched no option, and was rejected —
  while the identical string sent over MCP was accepted. A CLI-only failure on a common widget
  class, and a human↔agent parity break; the only way through was to guess the `--set 'Env="true"'`
  quoting trick. This is the #43 class (CLI JSON pre-parse corrupting a value that should be a
  literal string), which #43 fixed only for `text_input`/`text_area`. `--set` now prefers an exact
  match against the target's advertised options over the JSON parse (`Rng=[5,95]`, `Tags=[]` and
  `Age=41` keep parsing as before).

- **Fix:** two-handle **range** widgets (`st.slider("P", 0, 100, (20, 80))`,
  `st.select_slider(..., value=("s","l"))`, `st.date_input(..., value=(d1, d2))`) now advertise a
  range, and a wrong-arity value is rejected instead of silently discarded (#55). They hold a
  2-element list but advertised the **scalar** schema of their single-handle form, so nothing in
  the model said the widget was a range — and a schema-following agent that sent the scalar it was
  told to send had its write **silently thrown away** (slider/select_slider reverted to the prior
  value; a date range degraded to a one-element range) while `set_widget` reported success. The
  schema is now range-aware (`{"type": "array", "items": …, "minItems": 2, "maxItems": 2}`), and
  `set_widget` validates **arity** up front, in both directions — a single value sent to a range
  widget, and a list sent to a single-handle one, are both rejected with a clear error, leaving the
  prior value untouched. This closes the silent-revert class (#10/#12/#31/#33) for the arity case:
  those validators guarded a value's *content*, leaving its *shape* unchecked.

**Behavior changes** (why this is a minor bump, not a patch): range widgets advertise an array
schema instead of a scalar one; `form_submit_button` moves from `unsupported` to a supported
`button`; `set_widget` now rejects two inputs it previously accepted and then discarded (a
wrong-arity value, and a fractional value on an integer `number_input`); and an unsupported element
that appears only in a comment or a string literal is no longer reported. Every new rejection
replaces a silent failure — nothing that used to apply cleanly stops applying.

## 0.3.12 (2026-07-08)

- **Fix:** `set_widget`/`click` with a **non-string identifier** (e.g. `None` or a number — an agent
  that omits or nulls the `identifier` argument) now raise a clean `WidgetNotFound` instead of
  crashing with `TypeError: expected string or bytes-like object`. The `kind[index]` resolver added
  in #41 ran `re.fullmatch()` on the identifier; a `None`/int slipped past the key/label comparisons
  and hit the regex, which raised a raw `TypeError`. `_find` now rejects a non-string identifier up
  front. (Surfaced by the StreamlitArena benchmark, driving apps with a small model that emitted a
  null identifier.)

## 0.3.11 (2026-07-07)

- **Fix:** the CLI no longer mangles `text_input`/`text_area` values that look like JSON (#43).
  `--set` JSON-parses values so typed widgets get real numbers/lists/booleans, but that parse was
  applied unconditionally — so `Comment=true` on a text field became the boolean `True`, then was
  `str()`-ified to `"True"`; `null`→`"None"`; a pasted `{"a": 1, "b": true}` came back as a Python
  `repr` (`"{'a': 1, 'b': True}"`, no longer valid JSON). The same value over MCP is stored
  verbatim, so this was silent data corruption on the most common widget kind **and** a human↔agent
  parity break. The CLI now resolves the target widget kind first and passes the **raw string**
  through for `text_input`/`text_area` (keeping JSON parsing for list/number/boolean widgets), so
  `Comment=true` stores `"true"` — matching MCP.

## 0.3.10 (2026-07-06)

- **Fix:** the `kind[index]` identifier that `list_widgets`/`get_layout`/`inspect` advertise for a
  keyless, empty-label widget (e.g. `text_input[1]`) is now resolvable by `set_widget`/`click`
  (#41). `_identifier` minted the `kind[index]` fallback but `_find` only matched key/label, so the
  one handle the tools ever exposed for such a widget was a dead handle — `set_widget`/`click`
  rejected it with `no widget matching`, breaking the `list_widgets` → `set_widget` round-trip on
  both CLI and MCP. `_find` now resolves the `kind[index]` form. To guarantee it names the same
  widget `snapshot()` advertised (accessor order ≠ document order once a sidebar is involved),
  `snapshot()` and `_find` now share one document-order widget iterator, so the numbering can't
  drift between what's shown and what's resolved.

## 0.3.9 (2026-07-05)

- **Fix:** `read_output`/`get_layout`/`list_widgets`/`inspect` now return elements in
  **document/render order** instead of grouping them by kind (#39). `snapshot()` built its lists
  by iterating each kind's typed accessor (`at.title`, `at.markdown`, `at.text_input`, …) in turn,
  so every heading was hoisted above all body text and a form's fields were regrouped by type —
  the transcript an agent read back bore no relation to how the app renders. It now walks the
  block tree (sidebar then main, recursing into columns/expanders) in render order, so the
  "rendered element tree" the README advertises is actually ordered. Same elements are captured —
  only their order changes — on every surface (text CLI, `--json`, MCP). Order *within* a kind was
  already correct; this fixes the cross-kind grouping.

## 0.3.8 (2026-07-04)

Proactive hardening of guardrail enforcement coverage, from a self-audit of every action/read
path against read-only, allow-list, and bearer auth (the class behind #4/#7/#26):

- **Security fix:** the `--allow` allow-list no longer leaks a hidden widget's **value**. A
  non-listed widget was correctly dropped from `list_widgets`/`get_layout` and blocked from
  `set_widget`/`click`, but its value still came back through every `session_state`-bearing read
  (`get_state`, `read_output`, `get_layout`, and the dict a write returns) — so the allow-list
  guarded the *widgets* surface but not the *state* surface (the same "guard misses a path" shape
  as #26). The allow-list now filters those hidden widgets' values out of `session_state` on all
  read paths, on both the CLI and MCP. App state that isn't a widget (counters, flags an app
  stashes in `session_state`) is preserved, so nothing is over-hidden; `--read-only` and the
  no-guard path are unchanged (they don't filter reads). See `docs/security.md` for the one
  remaining caveat (the allow-list governs widget *state*, not what an app chooses to *render*).

## 0.3.7 (2026-07-04)

Proactive hardening of `set_widget` value coercion, from a self-audit of the whole widget
surface for the silent-revert / atomicity class (siblings of #12, #31, #33):

- **Fix:** an out-of-range element in a **`date_input` range** (`(start, end)`) is now rejected
  instead of silently reverting. The range value stayed a list of raw strings (only bare-string
  dates were coerced), so `_validate_range` hit a `str < date` `TypeError`, bailed, and let the
  bad date slip through to a silent revert-and-report-success. `date_input` now coerces **each**
  end of a range to a real date, so the bounds check runs and rejects the bad end up front,
  leaving the prior value untouched (atomic, CLI + MCP).
- **Cleaner errors:** an unparseable `number_input`, `date_input`, or `time_input` value now
  raises a clear, actionable message (e.g. `'abc' is not a valid number for number_input`;
  `'25:99' is not a valid time for time_input; use 24-hour 'HH:MM' like '09:30'`) instead of a
  raw Python `ValueError` (`could not convert string to float`, `Invalid isoformat string`).
- **Boolean spellings:** `checkbox`/`toggle` accept the natural string/int spellings a human
  passes on the CLI (`true`/`false`/`1`/`0`/`yes`/`no`/`on`/`off`, case-insensitive) and reject
  anything else with a clear `not a valid boolean` error rather than an opaque rollback message.

## 0.3.6 (2026-07-04)

- **Fix:** an invalid **range** (two-handle) `select_slider` value is now rejected instead of
  silently reverting (#33). The single-value form was already validated, but `_validate_choice`
  explicitly skipped list/tuple values, so a range set with a handle that isn't an offered option
  (e.g. `["xl", "NOPE"]`) fell through all three safety nets — AppTest reverts the bad handle to
  the default without raising, so `set_widget` reported success (`exit 0` / `isError=false`) while
  discarding the requested value and clobbering any prior valid range. `select_slider` now
  validates **every** handle against `options` (like `multiselect`), raising a clear error up front
  and leaving the prior value untouched (atomic, CLI + MCP). Closes the last known gap in the
  silent-revert class (#10/#12/#31).

## 0.3.5 (2026-07-03)

- **Fix:** an invalid `color_picker` value is now rejected instead of silently reverting (#31).
  `color_picker` became a supported widget in 0.3.4, but a bad value (`"notacolor"`, a CSS name,
  a wrong-length hex) fell through both validation nets: AppTest normalizes it back to the widget
  default **without raising**, so `set_widget` reported success (`exit 0` / `isError=false`) while
  discarding the requested value — and clobbering any prior valid one in a long-lived session. This
  is the same silent-revert class as the out-of-range fix in #12, now closed for `color_picker`:
  `set_widget` validates up front that the value is a `#RGB`/`#RRGGBB` hex string and raises a clear
  error otherwise, leaving the prior value untouched (atomic, on both the CLI and MCP).

## 0.3.4 (2026-07-02)

- **Widgets no longer silently dropped** (#29). Any input widget that was neither in the
  supported set nor the unsupported list vanished from `widgets` **and** `unsupported` on every
  surface, breaking the "reported explicitly, never silently dropped" guarantee. Now:
  - **`time_input`, `toggle`, `select_slider`, and `color_picker` are supported** — introspected
    and drivable via `set_widget` (AppTest drives them; `time_input` accepts `"HH:MM"`). This also
    resolves the inconsistency where `live()` synced `time_input` but `inspect` showed nothing.
  - the remaining input widgets streamlit-mcp can't drive (`pills`, `segmented_control`,
    `feedback`, `link_button`, `page_link`, `form_submit_button`, plus the existing
    file/camera/audio/chat/data_editor/download_button) are **reported in `unsupported`**.

## 0.3.3 (2026-07-01)

- **Fix:** an uncaught app exception no longer corrupts stdout (#27). Streamlit prints a rich
  traceback to **stdout** when a served app raises; that made `--json` unparseable and put
  non-protocol bytes on the stdio MCP JSON-RPC channel. The app's stdout is now redirected to
  stderr for the duration of each run, so stdout carries only the JSON payload / MCP messages —
  the error is still reported in the structured `exception` field.
- **Fix (security):** `--read-only` and `--allow` now cover `@mcp_tool` semantic tools on both the
  CLI and MCP (#26). Previously a semantic tool ran with full side effects despite `--read-only`,
  returning success. It now fails closed: `--read-only` blocks any tool; `--allow` gates tool
  names too (`--allow <tool>` opts one back in).
- **Robustness:** the AppTest run timeout is raised from its 3s default so a slow app or a loaded
  CI box doesn't spuriously fail a run.

## 0.3.2 (2026-06-29)

- **Fix:** `live()`'s polling fragment is now reliably skipped under headless AppTest (the agent
  driving over MCP, or tests). The previous `st.runtime.exists()` gate was `True` under AppTest
  too, so the `run_every` fragment could install and intermittently hang a headless run for apps
  using `st.columns`. AppTest mocks the runtime, so a genuine `Runtime` instance is now the gate;
  the live browser still polls as before.
- **Docs:** new "Dynamic / agent-driven layout" guide + `examples/dynamic_app.py` — the agent
  adds components and rearranges the layout by driving state (the app's structure is a function of
  state it controls), with the human watching live.

## 0.3.1 (2026-06-29)

- **Fix:** `live()` now syncs `date_input`/`time_input` values. `FileStore` used a plain
  `json.dumps`, so a synced `datetime.date` (a documented supported widget) raised
  `TypeError: Object of type date is not JSON serializable` — crashing the rerun, never
  persisting the store, yet reporting success. `FileStore` now uses a symmetric
  date/datetime/time codec so those values round-trip back as real objects (#23).
- **Fix (parity):** `@mcp_tool` semantic tools are now reachable from the CLI, restoring the
  "Human ↔ agent parity" guarantee. `inspect` lists them (text, `--json`, `--layout`) and
  `call --tool <name> [--arg k=v ...]` invokes one — both via the same registry the MCP server
  uses. Previously they were callable over MCP but invisible/uncallable from the CLI (#21).

## 0.3.0 (2026-06-28)

- **New: `streamlit_mcp.live`** — opt-in live human-in-the-loop sync. Wrap your widgets in
  `with live(name, defaults={...}):` and an agent's edits over MCP appear in a watching browser
  live (no manual refresh, no browser automation). It bridges Streamlit's isolated sessions
  through a shared, versioned store the app re-reads — re-seeding widget `session_state` before
  widgets are created, publishing local edits on exit, and polling via `st.fragment(run_every=...)`
  in a live browser (skipped under headless AppTest). Ships a `FileStore` (atomic writes) by
  default and a `Store` protocol so a custom backend (e.g. Redis) can be passed for multi-node.
  Purely app-side — no new MCP tools, no engine/server changes. See the docs "Live /
  human-in-the-loop" page and `examples/live_app.py`.

## 0.2.3 (2026-06-27)

- **Fix:** a `@mcp_tool` defined in the served app file is now actually exposed over `serve`
  (#14). The decorator only fires when the app module executes, but sessions run the app
  lazily — after the tool list was already built — so app-file semantic tools were silently
  never registered. `serve` now loads the app once at startup before building the tool list,
  and `@mcp_tool` registration is idempotent so per-session re-runs don't error. Documented
  in the README.
- **Fix:** `inspect` on a missing/unloadable app file now prints a clean one-line error and
  exits 1, matching `call`, instead of dumping a raw Python traceback (#15).

## 0.2.2 (2026-06-26)

- **Fix:** an out-of-range `number_input`/`slider`/`date_input` `set_widget` is now rejected up
  front with a clear error, instead of silently reverting the widget to its default and reporting
  success (#12). 0.2.1 made *option* widgets atomic; range-constrained widgets fell through both
  safety nets because AppTest doesn't raise on an out-of-range value — it resets to the default —
  so a bad value reported `isError=False` while discarding the prior valid value. `set_widget` now
  range-checks against the widget's `min`/`max` before writing, matching the option path.

## 0.2.1 (2026-06-25)

- **Fix:** a failed `set_widget` no longer poisons a long-lived MCP session (#10). Setting a
  selectbox/radio/multiselect to an option that isn't offered is now rejected up front with a
  clear error (it lists the valid options) **before** any state changes — previously the bad
  value was left pending in the AppTest runtime, so every later `set_widget`/`click` on any
  widget re-raised the stale error and the failing call could silently apply its own mutation.
  Any other failed run is now rolled back to the prior value so the session stays usable, and
  the error is attributed to the call that caused it.

## 0.2.0 (2026-06-25)

- **Bearer auth is now enforced on HTTP/SSE** (#7). `serve --transport http|sse --bearer-token
  <T>` wires a FastMCP token verifier, so every request must carry `Authorization: Bearer <T>`
  — a missing or wrong token gets **401** before any tool runs. stdio stays local/unauthenticated.
  - Non-loopback hosts are now allowed **when a token is set** (auth gates access); without a
    token, `serve` still refuses a non-loopback host (fail closed).
  - Removes the 0.1.2 "token is set but not enforced" startup warning — it's no longer true.
- **CI:** bump `actions/checkout` (v4→v7) and `astral-sh/setup-uv` (v5→v7) to clear the Node-20
  deprecation (#8).

## 0.1.2 (2026-06-24)

- **Fix (security UX):** `serve --transport http/sse` now prints a prominent stderr warning
  when `--bearer-token` is set, because bearer auth is **not yet enforced** on the transport —
  the server accepts unauthenticated loopback requests. Previously the flag was silently
  accepted with no effect while `--help` claimed it was "required", implying a protection that
  did not exist. The `--help` text now states the flag is reserved/not-yet-enforced (#4).
  (Real `FastMCP(auth=…)` enforcement remains the documented top follow-up.)

## 0.1.1 (2026-06-23)

Fixes from a clean-room dogfood of the published 0.1.0.

- **Fix (parity):** `inspect --layout` text output now lists unsupported elements. The
  `unsupported` section was present in `--json` and the MCP `get_layout` tool but silently
  dropped from the default human/text view, contradicting the "reported explicitly, never
  silently dropped" guarantee (#1).
- **Add:** a top-level `--version` flag (`streamlit-mcp --version`) (#2).
- **Fix:** silence Streamlit's explicitly-ignorable "missing ScriptRunContext!" bare-mode
  warning that leaked to stderr on every `inspect`/`call`/`serve` (#2).
- **Packaging/docs:** declare Python 3.13 support (trove classifier + CI matrix); 0.1.0 is
  marked released below (#2).

## 0.1.0 (2026-06-20)

First release. Serve an existing Streamlit app as an MCP server, driven headlessly via
`streamlit.testing.v1.AppTest` — no browser automation.

- Auto-introspect all ten v1 widget kinds (text_input, number_input, text_area, slider,
  selectbox, multiselect, checkbox, radio, button, date_input) into MCP tools.
- Core MCP tools: `list_widgets`, `get_layout`, `set_widget`, `click`, `read_output`,
  `get_state`. Unsupported elements are reported explicitly.
- Transports: stdio and HTTP/SSE (see Known issues for HTTP auth status).
- Human-first CLI (`serve`/`inspect`/`call`) with parity to the MCP tools.
- `@mcp_tool` decorator for opt-in semantic tools.
- Guardrails: read-only mode and widget allow-list (enforced on both CLI and MCP).

### Known issues / immediate follow-ups
_Snapshot as of 0.1.0. Later releases resolved some of these (see the entries above); the
README's "Known limitations" tracks what's still open today._
- **HTTP bearer auth is not yet enforced on the transport.** The token primitive
  (`Guardrails.require_bearer`) is implemented and tested, but is not yet bound to the
  FastMCP HTTP/SSE request path. As a safeguard, `serve` refuses to start an HTTP/SSE
  server on a non-loopback host. Wiring `FastMCP(auth=...)` with a token verifier is the
  top follow-up before networked HTTP is supported.
  **→ Resolved in 0.2.0** — bearer auth is enforced (401 without a valid token), and a
  non-loopback host is allowed when a token is set.
- **Sessions are not yet disposed.** Per-client isolation works, but there is no
  session-close hook, so long-running HTTP servers accumulate runtimes. Single-client and
  stdio use are unaffected.
- **No concurrency locking.** Concurrent requests sharing one session are not serialized;
  AppTest is not known to be re-entrant. Use one in-flight request per session for now.
- Output capture covers headings/markdown/caption/text; `st.write`/`st.error`/etc. are a
  planned coverage expansion.
