# Contributing to streamlit-mcp

Bug reports, ideas and pull requests are welcome. Several fixes in recent releases came from people
outside the project.

## Report a bug

[Open an issue](https://github.com/dkedar7/streamlit-mcp/issues/new) with:

- the smallest app that shows it, a few lines if you can
- the command you ran, or what your MCP client called
- what you expected and what came back
- the output of `streamlit-mcp --version`, which also names your Streamlit version

For a security problem, see the [security page](docs/security.md) first, and leave secrets out of
the issue.

## Pick something to work on

- [Good first issues](https://github.com/dkedar7/streamlit-mcp/labels/good%20first%20issue) are small,
  and each one says what the result should look like.
- The [roadmap](ROADMAP.md) lists what matters most, in order, and the questions already decided.

Say on the issue that you're taking it, so two people don't do the same work. For something bigger
than a fix, ask there before you write it.

## Set up and test

You need [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/dkedar7/streamlit-mcp
cd streamlit-mcp
uv run --with pytest pytest -q
```

No browser is needed. The checks on your pull request run the same tests on Python 3.10 to 3.13, and
once more with the newest Streamlit and FastMCP.

Most changes land in `src/streamlit_mcp/runtime.py`, which drives the app. `server.py` is the MCP side
and `cli.py` the command line. Small apps to test against are in `tests/apps`.

## Send a pull request

- Keep it to one change, and link the issue.
- Add a test that fails without your change.
- If the command line and MCP both offer the feature, change both. People and agents should be able to
  do the same things.
- If behaviour changes, update the README or `docs/`, and add a line under **Unreleased** in
  `CHANGELOG.md`.

Using an AI assistant to write code is fine. Run the tests yourself, and be ready to explain the
change.

By contributing, you agree that your work is released under the project's [MIT license](LICENSE).
