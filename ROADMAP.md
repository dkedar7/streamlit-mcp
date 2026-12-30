# Roadmap

Ordered by how much each item helps a new user choose streamlit-mcp and succeed with it. Streamlit
now has its [own agent API](docs/which-one.md), so what it doesn't do comes first: checking and
testing apps, named tools, guardrails, and working without a running server.

1. **An app to try in the first minute.** The README's first commands use an `app.py` it never
   shows. Add one small example app, and say which command to run first. (#162)
2. **Real apps run unchanged.** Support `st.secrets` (#138), a longer timeout for slow apps (#142),
   and files read relative to the app (#243).
3. **`check` as an app's CI test.** Assertions on outputs and state (#143), a copy-paste GitHub
   Actions example, and a decision on probing every advertised value (#263).
4. **Named tools that drive the app.** Let an `@mcp_tool` set widgets and click, so one call can do
   a whole task (#157).
5. **Guardrails a client can see.** Mark which tools only read (#154), and tell the agent what limits
   it's under (#241).
6. **Errors an agent can act on.** The exception's type and line (#165), and the available names when
   a widget isn't found (#152).
7. **Chat apps.** Drive `st.chat_input` (#81) and report who said what (#144).
8. **Pages and full tables.** Streamlit's own API already does both, so these matter mainly to
   people using streamlit-mcp for its other features. (#115, #132)

Ideas and corrections are welcome in [issues](https://github.com/dkedar7/streamlit-mcp/issues).
