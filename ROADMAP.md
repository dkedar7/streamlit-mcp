# Roadmap

## Objectives

streamlit-mcp lets agents use a Streamlit app, and lets the app's author test that they can. We are
working toward:

1. **Unmodified apps run.** Someone with a real app gets value in ten minutes, without editing it.
2. **What an agent reads is true.** A success means the app took the value. Anything the server
   can't see or do is reported, never dropped silently.
3. **`check` can be trusted in CI.** If it passes, an agent can work the app; if it fails, it says why.
4. **The author stays in control.** Limits hold on every surface, and risky powers are off by default.
5. **People and agents can do the same things**, through the same engine.

It works through Streamlit's own test runtime, with no browser, and calls no LLM. It doesn't try to
replace Streamlit's agent API.

## Next

Ordered by how much each item helps a new user choose streamlit-mcp and succeed with it. Streamlit
now has its [own agent API](docs/which-one.md), so what it doesn't do comes first: checking and
testing apps, named tools, guardrails, and working without a running server.

1. **An app to try in the first minute.** The README's first commands use an `app.py` it never
   shows. Add one small example app, and say which command to run first. (#162)
2. **Real apps run unchanged.** Pass `st.secrets` values without a secrets file (#138).
3. **`check` as an app's CI test.** Assertions on outputs and state (#143), and a copy-paste GitHub
   Actions example.
4. **Named tools that drive the app.** Let an `@mcp_tool` set widgets and click, so one call can do
   a whole task (#157).
5. **Guardrails a client can see.** Mark which tools only read (#154).
6. **Errors an agent can act on.** The exception's type and line (#165), and the available names when
   a widget isn't found (#152).
7. **Chat apps.** Drive `st.chat_input` (#81) and report who said what (#144).
8. **Pages and full tables.** Streamlit's own API already does both, so these matter mainly to
   people using streamlit-mcp for its other features. (#115, #132)

## Decided

Settled questions, so they aren't reopened without new information:

- **Guardrails filter widgets and state, not rendered text** (#121, #199). A value the app displays
  can be reformatted or split, so scrubbing would miss some and look safer than it is.
- **`check` writes only values already in the app by default** (#263). `--probe`, `--click` and
  `--adversarial` fire callbacks, so you ask for them.
- **An absolute app path runs in the app's folder, a relative one in yours** (#243, #245).
- **`serve` prints its own status, not FastMCP's banner** (#139).
- **One app run may take 120 seconds unless `--timeout` says otherwise** (#142).

Ideas and corrections are welcome in [issues](https://github.com/dkedar7/streamlit-mcp/issues).
