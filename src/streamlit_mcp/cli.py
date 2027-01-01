"""streamlit-mcp CLI — the human-first surface.

`serve` launches the MCP server; `inspect`/`call` let a human drive the app from the
terminal. All three go through the same engine an agent uses over MCP, so parity (R2)
holds by construction. Guardrail flags apply identically to the CLI and the server.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic_core import to_jsonable_python

from .decorator import registered_semantic_tools
from .elements import other_pages
from .engine import Engine, guard_semantic_tool
from .guardrails import Guardrails
from .runtime import (CONTEXT_FIELDS, DEFAULT_TIMEOUT, SUPPORTED_KINDS, AppTestRuntime,
                      validate_context, validate_timeout,
                      validate_user)


def _force_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_BARE_WARNING_FILTERED = False


def _drop_scriptruncontext_warning(record: logging.LogRecord) -> bool:
    # AppTest runs the app in bare mode (no ScriptRunContext), so Streamlit logs a noisy,
    # explicitly-ignorable "missing ScriptRunContext!" warning on every inspect/call/serve.
    # A filter (not setLevel) is used because Streamlit re-applies its own level to its
    # loggers when the runtime initializes, which would undo a level change.
    return "ScriptRunContext" not in record.getMessage()


def _quiet_bare_mode_warning() -> None:
    """Suppress Streamlit's bare-mode warning and duplicate compile traceback (idempotent)."""
    global _BARE_WARNING_FILTERED
    if _BARE_WARNING_FILTERED:
        return
    logging.getLogger(
        "streamlit.runtime.scriptrunner_utils.script_run_context"
    ).addFilter(_drop_scriptruncontext_warning)
    # The runtime reports the compile error from the runner event like any app exception.
    logging.getLogger("streamlit.runtime.scriptrunner.script_runner").addFilter(
        lambda record: record.msg != "Script compilation error" or not record.exc_info
    )
    _BARE_WARNING_FILTERED = True


def build_guardrails(args: argparse.Namespace) -> Optional[Guardrails]:
    read_only = getattr(args, "read_only", False)
    allow = getattr(args, "allow", None)
    bearer = getattr(args, "bearer_token", None)
    redact = getattr(args, "redact", None)
    if not read_only and not allow and not bearer and not redact:
        return None
    return Guardrails(
        read_only=read_only,
        allow_list=set(allow) if allow else None,
        bearer_token=bearer,
        redact_keys=set(redact) if redact else None,
    )


def resolve_bearer_token(args: argparse.Namespace) -> None:
    """Set ``args.bearer_token`` from ``--bearer-token-env``/``--bearer-token-file`` (#253).

    A token on the command line is visible to anyone on the host (``ps``) and kept in shell
    history; these read it from an environment variable or a file instead. Only one source may
    be given, and a named source that is missing or empty is an error, never "no auth". The
    token itself never appears in a message."""
    literal = getattr(args, "bearer_token", None)
    if literal is not None and not literal.strip():
        # `--bearer-token "$TOKEN"` with TOKEN unset: refuse, as the env and file sources do,
        # rather than start with no auth.
        raise ValueError("--bearer-token is empty (an unset shell variable?): pass a token, "
                         "or leave the flag off to run without one")
    env = getattr(args, "bearer_token_env", None)
    path = getattr(args, "bearer_token_file", None)
    given = [f for f, v in (("--bearer-token", getattr(args, "bearer_token", None)),
                            ("--bearer-token-env", env), ("--bearer-token-file", path))
             if v is not None]
    if len(given) > 1:
        raise ValueError(f"pass only one of {', '.join(given)}: each sets the bearer token")
    if env is not None:
        token = os.environ.get(env, "").strip()
        if not token:
            raise ValueError(f"--bearer-token-env {env}: that environment variable is not set "
                             "or is empty")
        args.bearer_token = token
    elif path is not None:
        try:
            lines = Path(path).expanduser().read_text(encoding="utf-8").splitlines()
        except OSError as e:
            raise ValueError(f"--bearer-token-file {path}: can't read it "
                             f"({e.strerror or e})") from None
        token = lines[0].strip() if lines else ""
        if not token:
            raise ValueError(f"--bearer-token-file {path}: its first line is empty")
        args.bearer_token = token


def parse_user(items: Optional[list[str]]) -> Optional[dict]:
    """The ``--user key=value`` flags as the dict the app reads as ``st.user`` (#235), or None
    when none were given (AppTest's default test user).

    A value is the string as written, except ``true``/``false``/``null`` and a JSON object or
    array, which are parsed. Numbers stay strings: identity claims such as an OIDC ``sub`` are
    strings even when they look numeric. ``is_logged_in`` must be true or false."""
    if not items:
        return None
    user: dict = {}
    for item in items:
        key, sep, raw = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"--user expects 'key=value', got {item!r}")
        value: Any = raw
        if raw in ("true", "false", "null") or raw.lstrip()[:1] in ("{", "["):
            try:
                value = json.loads(raw)
            except ValueError:
                raise ValueError(f"--user {key}: {raw!r} is not valid JSON") from None
        user[key] = value
    try:
        return validate_user(user)
    except ValueError as e:
        raise ValueError(f"--user {e}") from None


def parse_context(items: Optional[list[str]]) -> Optional[dict]:
    """The ``--context key=value`` flags as the dict the app reads as ``st.context`` (#239), or
    None when none were given (AppTest's empty context).

    Each key has one type, so the value is read as that type rather than guessed from its text:
    ``timezone_offset`` an integer, ``is_embedded`` true/false, ``theme`` light/dark, and the rest
    (locale, timezone, url) the string as written. ``null`` leaves a key unset."""
    if not items:
        return None
    context: dict = {}
    for item in items:
        key, sep, raw = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"--context expects 'key=value', got {item!r}")
        kind = CONTEXT_FIELDS.get(key, (None, str))[1]
        value: Any = raw
        if raw == "null":
            value = None
        elif kind is bool and raw in ("true", "false"):
            value = raw == "true"
        elif kind is int and re.fullmatch(r"[+-]?\d+", raw.strip()):
            value = int(raw)
        context[key] = value
    try:
        return validate_context(context)
    except ValueError as e:
        raise ValueError(f"--context: {e}") from None


def _engine(args: argparse.Namespace) -> Engine:
    rt = AppTestRuntime(args.app, user=parse_user(getattr(args, "user", None)),
                        context=parse_context(getattr(args, "context", None)),
                        timeout=args.timeout)
    rt.run()
    return Engine(rt, guard=build_guardrails(args), app_path=args.app)


def _parse_value(raw: str) -> Any:
    """Parse a --set value: JSON when possible (true/41/["a"]), else a plain string."""
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def _split_assignment(item: str) -> tuple[str, Any]:
    if "=" not in item:
        raise ValueError(f"--set expects 'identifier=value', got {item!r}")
    identifier, raw = item.split("=", 1)
    return identifier.strip(), _parse_value(raw)


def _set_targets(eng) -> dict[str, dict]:
    """Every identifier/key/label an app's widgets answer to -> the widget model `--set` will
    actually write to. `--set` needs the target's kind and options to know how to read the raw
    value (see _resolve_value), so this must name the *same* widget the runtime will resolve:
    it mirrors ``runtime._find`` — key before label, kinds in SUPPORTED_KINDS order, then the
    ``kind[index]`` fallback. Otherwise an app with two same-named widgets of different kinds
    would have its value parsed against one widget and written to the other."""
    ranked = sorted(  # stable: document order is preserved within a kind
        eng.list_widgets()["widgets"], key=lambda w: SUPPORTED_KINDS.index(w["kind"])
    )
    targets: dict[str, dict] = {}
    for by in ("key", "label"):
        for w in ranked:
            if w.get(by):
                targets.setdefault(w[by], w)
    for w in ranked:
        targets.setdefault(w["identifier"], w)
    return targets


def _resolve_value(w: Optional[dict], raw: str) -> Any:
    """What `--set identifier=raw` means for this target widget.

    `--set` JSON-parses values so typed widgets get real numbers, lists and booleans — but that
    parse is wrong whenever the widget wants the text as written:

    * a **text_input/text_area** stores the literal string the human typed, so `Comment=true` must
      stay `"true"` and not become the boolean `True` (then `str()`-ified into a mangled `"True"`,
      diverging from MCP, which receives the string verbatim) — #43;
    * an **option widget whose options are genuinely strings that look like JSON tokens**
      (`["true","false"]`, a `["1","2","3"]` version picker) otherwise cannot be set to its own
      option at all: `Env=true` pre-parsed to `True` matches no option and is rejected as invalid —
      while the identical string sent over MCP is accepted. A CLI-only failure on a common widget
      class, and a human<->agent parity break (#54).

    So: a text field takes the raw string; for anything else, an exact match against one of the
    widget's advertised options wins over the JSON parse; failing that, JSON as before (which is
    what keeps `Rng=[5,95]`, `Tags=[]` and `Age=42` working)."""
    if w is None:  # unknown target — let the engine raise WidgetNotFound
        return _parse_value(raw)
    if w["kind"] in ("text_input", "text_area"):
        return raw
    if any(raw == str(o) for o in w.get("constraints", {}).get("options") or ()):
        return raw
    value = _parse_value(raw)
    if value == raw and raw.strip().startswith("[") and raw.strip().endswith("]") and _takes_list(w):
        return _bare_list(raw, w)
    return value


def _takes_list(w: dict) -> bool:
    return w["kind"] == "multiselect" or isinstance(w.get("value"), list)


def _bare_list(raw: str, w: dict) -> list:
    """``[a, b]`` or ``[2026-01-01, 2026-01-31]`` as a list (#93). It isn't JSON without quotes
    around each item, but it's what people type, and what's left once a shell such as PowerShell
    has removed the quotes. An item with a comma in it still needs them."""
    options = {str(o) for o in w.get("constraints", {}).get("options") or ()}
    items = [i.strip() for i in raw.strip()[1:-1].split(",") if i.strip()]
    return [i if i in options else _parse_value(i) for i in items]


def _split_target(item: str, targets: dict[str, dict]) -> tuple[str, str]:
    """``identifier=value`` split where the left side names a widget, so an identifier containing
    ``=`` works (#127). The first such split wins; with none, the first ``=``."""
    cuts = [i for i, c in enumerate(item) if c == "="]
    cut = next((i for i in cuts if item[:i].strip() in targets), cuts[0])
    return item[:cut].strip(), item[cut + 1:]


def _report_exception(exception: Optional[str], args: argparse.Namespace) -> int:
    """Render the served app's uncaught exception on the text CLI (so a human sees what the agent
    already gets over MCP and what --json carries — #58), and return the exit code. By default an
    app-level exception is a reported field, not a failure: over MCP it comes back with
    ``isError=False``, so the CLI mirrors that with exit 0 unless ``--strict`` is set. Printing is
    skipped for --json, whose payload carries the field instead (see _with_exception)."""
    if exception and not getattr(args, "json", False):
        print(f"  exception: {exception}")
    return 1 if getattr(args, "strict", False) and exception else 0


def _with_exception(payload: dict, exception: Optional[str]) -> dict:
    """Ensure a ``--json`` payload carries the app-level exception its own text form prints.

    A command's text and ``--json`` forms must report the same fields — a script doing
    ``inspect --json | jq .exception`` has to see what the human running plain ``inspect`` sees.
    They drifted because the exception reaches the two paths differently: it is computed once for
    the text/exit-code path, while the JSON path just dumps whatever the engine call returned — and
    only *some* of those carry it. ``get_layout``/``read_output`` do; ``list_widgets``/``get_state``
    don't, because they mirror MCP tools that don't. So bare ``inspect --json`` and
    ``call --state --json`` silently dropped a crash their text forms reported (#64 — the residual
    half of #58, which fixed the text side of exactly this split).

    Injecting the already-computed value keeps one source of truth rather than recomputing it per
    surface, which is how this family kept re-opening surface by surface. A payload that already
    has the key is left alone: ``read_output`` supplies its own, and ``get_state`` is the app's own
    key namespace, where a widget keyed ``exception`` must not be overwritten by ours."""
    if exception is not None and "exception" not in payload:
        return {**payload, "exception": exception}
    return payload


def _app_directory(args: argparse.Namespace) -> Optional[Path]:
    """The directory the app runs in, or None to stay in the current one (#243, #245).

    An app reads its bundled files, ``.streamlit/secrets.toml`` and ``.streamlit/config.toml``
    relative to the working directory, and an MCP client starts the server from its own. A
    relative app path was typed in a shell, so it keeps the shell's directory, as ``streamlit run
    src/app.py`` does. An absolute one, which is what a client config has to use, says nothing
    about the directory, so the app runs in its own. ``--cwd`` overrides both."""
    if getattr(args, "cwd", None) is not None:
        folder = Path(args.cwd).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(f"--cwd: {folder} is not a directory")
        return folder
    app = Path(args.app).expanduser()
    if app.is_absolute() and app.parent.is_dir():
        return app.parent
    return None


@contextlib.contextmanager
def _in_app_directory(args: argparse.Namespace):
    """Run one command in the app's directory. It's set once, before Streamlit is imported (which
    is when it looks for secrets.toml) and before any session starts: the working directory is
    process-wide, so changing it around each run would race between sessions."""
    folder = _app_directory(args)
    if folder is None:
        yield
        return
    # Paths on the command line are relative to where it was typed.
    args.app = os.path.abspath(os.path.expanduser(args.app))
    if getattr(args, "bearer_token_file", None):
        args.bearer_token_file = os.path.abspath(os.path.expanduser(args.bearer_token_file))
    before = os.getcwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(before)


# --------------------------------------------------------------------- commands
def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve
    try:
        resolve_bearer_token(args)
        serve(
            args.app,
            transport=args.transport,
            host=args.host,
            port=args.port,
            guard=build_guardrails(args),
            session_ttl=args.session_ttl,
            max_sessions=args.max_sessions,
            user=parse_user(args.user),
            context=parse_context(args.context),
            allow_set_user=args.allow_set_user,
            timeout=args.timeout,
        )
    except ValueError as e:  # fail-closed / bad transport -> clean message, not a traceback
        print(str(e), file=sys.stderr)
        return 1
    return 0


def _serve_args(args: argparse.Namespace, app: str) -> list[str]:
    """The ``serve`` argv that reproduces this config's app, transport and guardrails."""
    argv = ["serve", app]
    if getattr(args, "cwd", None) is not None:
        argv += ["--cwd", args.cwd]
    if args.transport != "stdio":
        argv += ["--transport", args.transport, "--host", args.host, "--port", str(args.port)]
    if args.timeout != DEFAULT_TIMEOUT:
        argv += ["--timeout", f"{args.timeout:g}"]
    if args.read_only:
        argv.append("--read-only")
    for flag, values in (("--allow", args.allow), ("--redact", args.redact),
                         ("--user", getattr(args, "user", None)),
                         ("--context", getattr(args, "context", None))):
        for v in values or []:
            argv += [flag, v]
    if getattr(args, "allow_set_user", False):
        argv.append("--allow-set-user")
    if args.bearer_token:
        argv += ["--bearer-token", args.bearer_token]
    return argv


def _client_url(host: str, port: int, transport: str) -> str:
    """The URL a client dials for a server bound to ``host`` (shared with serve's status line)."""
    from .server import WILDCARD_HOSTS, client_url
    if host in WILDCARD_HOSTS:
        print(f"note: the server binds every interface ({host or 'all'}); the URL below uses "
              "127.0.0.1, so for a client on another machine replace it with this machine's "
              "address", file=sys.stderr)
    return client_url(host, port, "mcp" if transport == "http" else "sse")


def _local_executable() -> Optional[str]:
    """This environment's ``streamlit-mcp`` script, beside the running interpreter."""
    import shutil
    here = Path(sys.executable).parent / ("streamlit-mcp.exe" if os.name == "nt" else "streamlit-mcp")
    if here.is_file():
        return str(here)
    return shutil.which("streamlit-mcp")


def _launcher(args: argparse.Namespace) -> list[str]:
    """The command a client runs to start streamlit-mcp: uvx (with any --with packages), or,
    with --local, this environment's own executable, which sees the app's packages (#292)."""
    if args.local:
        exe = _local_executable()
        if exe is None:
            raise ValueError("--local: can't find a streamlit-mcp executable in this environment")
        return [exe]
    argv = ["uvx"]
    for pkg in args.with_packages or []:
        argv += ["--with", pkg]
    return argv + ["streamlit-mcp"]


# Import names whose PyPI distribution is named differently, for a package that isn't installed
# where config runs (when it is, its installed metadata gives the name). `--with sklearn` would
# install a deprecated stub and `--with cv2` nothing at all (#292).
PYPI_NAMES = {
    "sklearn": "scikit-learn", "cv2": "opencv-python", "PIL": "pillow", "yaml": "pyyaml",
    "bs4": "beautifulsoup4", "skimage": "scikit-image", "dateutil": "python-dateutil",
    "dotenv": "python-dotenv", "docx": "python-docx", "pptx": "python-pptx",
    "fitz": "pymupdf", "Crypto": "pycryptodome", "jwt": "pyjwt", "serial": "pyserial",
    "zmq": "pyzmq", "git": "gitpython", "OpenSSL": "pyopenssl", "magic": "python-magic",
    "attr": "attrs", "MySQLdb": "mysqlclient",
    "psycopg2": "psycopg2-binary", "osgeo": "gdal", "Levenshtein": "levenshtein",
}


def _uvx_missing(app: Path) -> list[tuple[str, bool]]:
    """Distributions the app imports that uvx's environment won't have: a top-level import that
    isn't the standard library and that streamlit-mcp's own dependencies don't provide. Named by
    the distribution installed here, so the hint can say ``--with <name>``. Best-effort: each
    entry is ``(name, guessed)``, guessed when the package isn't installed here and isn't in
    PYPI_NAMES, so its name is only the import name."""
    import ast
    import importlib.metadata as md
    import re as _re

    try:
        tree = ast.parse(app.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return []
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            mods.add(node.module.split(".")[0])
    mods -= set(sys.stdlib_module_names)
    # The app's own sibling modules load from its folder, so uvx finds them.
    mods = {m for m in mods if not (app.parent / f"{m}.py").exists()
            and not (app.parent / m).is_dir()}
    provided, todo = set(), ["streamlit-mcp"]
    while todo:  # streamlit-mcp's dependency closure, as installed here
        name = norm_pkg(todo.pop())
        if name in provided:
            continue
        provided.add(name)
        try:
            reqs = md.requires(name) or []
        except md.PackageNotFoundError:
            continue
        for r in reqs:
            if "extra ==" in r:
                continue
            m = _re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", r)
            if m:
                todo.append(m.group(0))
    by_module = md.packages_distributions()
    missing = []
    for mod in sorted(mods):
        dists = by_module.get(mod)
        if dists is None:  # not installed here (or not mapped, like an editable install)
            known = PYPI_NAMES.get(mod)
            if norm_pkg(known or mod) not in provided:
                missing.append((known or mod, known is None))
        elif not any(norm_pkg(d) in provided for d in dists):
            missing.append((dists[0], False))
    return sorted(set(missing), key=lambda m: m[0].lower())


def norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def cmd_example(args: argparse.Namespace) -> int:
    """Write the example app and say what to run on it (#162). It never replaces a file."""
    target = Path(args.path).expanduser()
    source = Path(__file__).with_name("example_app.py").read_text(encoding="utf-8")
    try:
        with open(target, "x", encoding="utf-8") as fh:
            fh.write(source)
    except FileExistsError:
        print(f"{target} already exists; name another file, e.g. "
              f"streamlit-mcp example signup.py", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"couldn't write {target}: {e.strerror}", file=sys.stderr)
        return 1
    app = f'"{args.path}"' if " " in args.path else args.path
    print(f"Wrote {target}, a small signup app. Try:\n"
          f"  streamlit-mcp inspect {app}\n"
          f"  streamlit-mcp call {app} --set Name=Ada --set Plan=Pro --click Save\n"
          f"  streamlit-mcp check {app} --probe\n"
          f"Then connect it to your agent:\n"
          f"  streamlit-mcp config {app}")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    """Print ready-to-paste MCP client wiring for an app, with its path made absolute (#190).

    A client launches the server from its own working directory, so a relative app path in a
    client config points somewhere else; resolving it here makes the snippet correct as printed."""
    app = Path(args.app).expanduser().resolve()
    if not app.is_file():
        print(f"warning: {app} does not exist (yet); the client will fail to start it",
              file=sys.stderr)
    try:
        # serve would refuse a malformed --user/--context; don't print a config for it
        parse_user(getattr(args, "user", None))
        parse_context(getattr(args, "context", None))
        validate_timeout(args.timeout)
        resolve_bearer_token(args)  # an empty --bearer-token would drop auth from the config
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    try:
        if args.cwd is not None:
            args.cwd = str(_app_directory(args))
        elif not Path(args.app).expanduser().is_absolute() and Path.cwd().resolve() != app.parent:
            # The config's absolute path would run the app in its own directory, but this relative
            # path runs in the current one here, so carry that over.
            args.cwd = str(Path.cwd().resolve())
            print(f"note: the app will run in {args.cwd}, as it does from here. If it reads its "
                  f"files relative to its own folder, pass --cwd {shlex.quote(str(app.parent))}",
                  file=sys.stderr)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    serve_argv = _serve_args(args, str(app))
    try:
        if args.local and args.with_packages:
            raise ValueError("--with adds packages to uvx's environment; --local doesn't use uvx")
        launch = _launcher(args)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    if not args.local:
        given = {norm_pkg(w) for w in args.with_packages or []}
        found = [(d, g) for d, g in _uvx_missing(app) if norm_pkg(d) not in given]
        if found:
            names = [d for d, _ in found]
            guessed = [d for d, g in found if g]
            note = (f"note: the app imports {', '.join(names)}, which uvx's environment won't "
                    f"have, so the server would load it with zero widgets. Add "
                    f"{' '.join('--with ' + d for d in names)}, or run config --local from the "
                    f"app's own environment.")
            if guessed:
                note += (f" {', '.join(guessed)} {'is' if len(guessed) == 1 else 'are'} not "
                         f"installed here, so the name is the import name; the PyPI package "
                         f"may be named differently.")
            print(note, file=sys.stderr)
    if args.transport == "stdio":
        if args.client == "claude-code":
            print(shlex.join(["claude", "mcp", "add", args.name, "--", *launch, *serve_argv]))
            return 0
        entry: dict = {"command": launch[0], "args": [*launch[1:], *serve_argv]}
    else:
        from .server import check_bind
        try:
            check_bind(args.transport, args.host, bool(args.bearer_token))
        except ValueError as e:  # the serve command below would be refused; say so, print nothing
            print(str(e), file=sys.stderr)
            return 1
        # The client connects to a server you run yourself; print that command for reference.
        print("# start the server with: " + shlex.join([*launch, *serve_argv]),
              file=sys.stderr)
        url = _client_url(args.host, args.port, args.transport)
        if args.client == "claude-desktop":
            print("Claude Desktop's config file only launches local stdio servers; use "
                  "--transport stdio, or add the URL as a custom connector in its settings.",
                  file=sys.stderr)
            return 1
        if args.client == "claude-code":
            cmd = ["claude", "mcp", "add", "--transport", args.transport, args.name, url]
            if args.bearer_token:
                cmd += ["--header", f"Authorization: Bearer {args.bearer_token}"]
            print(shlex.join(cmd))
            return 0
        entry = {"url": url}
        if args.bearer_token:
            entry["headers"] = {"Authorization": f"Bearer {args.bearer_token}"}
    if args.client == "vscode":
        # VS Code's .vscode/mcp.json keys servers under "servers" and needs an explicit "type";
        # it silently ignores an mcpServers block (#203). The entry itself is the same.
        print(json.dumps({"servers": {args.name: {"type": args.transport, **entry}}}, indent=2))
        return 0
    print(json.dumps({"mcpServers": {args.name: entry}}, indent=2))
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    try:
        eng = _engine(args)  # runs the app, which also registers any @mcp_tool it defines
        out = eng.get_layout() if args.layout else eng.list_widgets()
    except Exception as e:  # mirror cmd_call: a bad/missing app file -> clean message, exit 1
        print(str(e), file=sys.stderr)
        return 1
    # The served app's uncaught exception, if any. get_layout carries it; list_widgets doesn't, so
    # read it separately for a bare `inspect` — the text CLI used to drop it entirely (#58).
    exception = out.get("exception")
    if exception is None and not args.layout:
        exception = eng.read_output().get("exception")
    # Human<->agent parity: surface @mcp_tool semantic tools the agent sees over MCP.
    tools = [{"name": s.name, "description": s.description, "read_only": s.read_only}
             for s in registered_semantic_tools()]
    if tools:
        out["tools"] = tools
    if args.json:
        print(json.dumps(_with_exception(out, exception), indent=2, default=str))
        return _report_exception(exception, args)
    if not out["widgets"]:
        # An empty list used to print nothing at all, which looks like a hang (#150).
        hint = "" if args.layout else " (run with --layout to see outputs and unsupported elements)"
        print(f"  No supported widgets found{hint}.")
    for w in out["widgets"]:
        flag = " [action]" if w.get("action") else ""
        if w.get("form"):
            flag += f" [form: {w['form']}]"
        value = "<redacted>" if w.get("redacted") else repr(w.get("value"))
        print(f"  {w['kind']:<13} {w['identifier']:<14} = {value}{flag}")
    if args.layout:
        for o in out.get("outputs", []):
            print(f"  [{o['kind']}] {o['text']}")
        state = out.get("session_state") or {}
        if state:
            print("  session_state:")
            for k, v in state.items():
                print(f"    {k} = {v!r}")
        unsupported = out.get("unsupported") or []
        if unsupported:
            print("  unsupported:")
            for u in unsupported:
                print(f"    {u['element']}: {u['reason']}")
    if tools:
        print("  tools:")
        for t in tools:
            flag = " [read-only]" if t["read_only"] else ""
            print(f"    {t['name']:<14} {t['description']}{flag}")
    return _report_exception(exception, args)


def _same_state(raw: str, actual: Any) -> bool:
    """Whether a state value, as JSON carries it, is what ``--expect-state KEY=raw`` names. ``raw``
    is parsed as ``--set`` parses it, so ``saved=true`` means the bool; text that looks like JSON
    also matches itself, so ``zip=97062`` matches the string an app stores."""
    actual = json.loads(json.dumps(actual, default=str))
    if isinstance(actual, str) and actual == raw:
        return True
    expected = _parse_value(raw)
    if isinstance(expected, bool) or isinstance(actual, bool):  # True == 1 in Python
        return expected is actual
    return expected == actual


def _check_expectations(args: argparse.Namespace, read: dict) -> list[dict]:
    """Judge each ``--expect-*`` against what the agent reads after the last action (#143)."""
    texts = [o["text"] for o in read.get("outputs", [])]
    cut = any("… [truncated, " in t for t in texts)
    state = read.get("session_state") or {}
    rows = []
    for option, expected in args.expectations or ():
        actual: Any = None
        if option == "--expect-state":
            key, raw = _split_target(expected, state)
            if key in state:
                actual = state[key]
                passed, why = _same_state(raw, actual), f"{key} is {actual!r}"
            else:
                passed, why = False, (f"session_state has no {key!r}; it has: "
                                      f"{', '.join(map(str, state)) or 'nothing'}")
        else:
            found = [t for t in texts if expected in t]
            actual = found or texts
            if option == "--expect-output":
                passed = bool(found)
                why = "the app shows: " + (" | ".join(texts) or "nothing")
            else:
                # Text past the output limit was never read, so its absence can't be promised.
                passed = not found and not cut
                why = ("the app shows: " + " | ".join(found) if found else
                       "an output was truncated, so the rest of it wasn't checked")
        rows.append({"option": option, "expected": expected, "passed": passed, "actual": actual,
                     "detail": None if passed else why})
    return rows


def _report_expectations(rows: list[dict], exception: Optional[str],
                         args: argparse.Namespace) -> bool:
    """Print how the ``--expect-*`` options went, failures on stderr; True if all hold."""
    failed = [r for r in rows if not r["passed"]]
    for r in failed:
        print(f"FAIL  {r['option']} {r['expected']!r}: {r['detail']}", file=sys.stderr)
    if exception:  # a page that crashed isn't a result to sign off, so --strict is implied
        print(f"FAIL  the app raised: {exception}", file=sys.stderr)
    if failed or exception:
        return False
    if not args.json:
        print(f"All {len(rows)} expectations met." if len(rows) > 1 else "Expectation met.")
    return True


def cmd_call(args: argparse.Namespace) -> int:
    for option, expected in args.expectations or ():
        error = None
        if args.tool:
            error = (f"{option} checks the app's page, which --tool doesn't change; "
                     f"use a separate call")
        elif not expected.strip():
            error = f"{option} needs some text to look for"
        elif option == "--expect-state" and "=" not in expected:
            error = f"--expect-state expects 'key=value', got {expected!r}"
        if error:
            print(error, file=sys.stderr)
            return 1
    if not getattr(args, "mcp", False):
        return _run_call(args, None)
    # --mcp (#277): the same sequence through FastMCP's in-memory client and the server serve
    # builds, guardrails included, so the output is what an agent receives over MCP.
    quieted = logging.getLogger("fastmcp")
    saved_level = quieted.level
    quieted.setLevel(logging.CRITICAL)  # a refused call is reported below, not as a traceback
    eng = None
    try:
        try:
            server = _mcp_server(args.app, parse_user(getattr(args, "user", None)),
                                 parse_context(getattr(args, "context", None)),
                                 guard=build_guardrails(args), timeout=args.timeout)
            eng = McpEngine(server)
        except Exception as e:
            print(str(e), file=sys.stderr)
            return 1
        return _run_call(args, eng)
    finally:
        if eng is not None:
            eng.close()
        quieted.setLevel(saved_level)


def _run_call(args: argparse.Namespace, mcp: Optional[McpEngine]) -> int:
    """``call``'s sequence, on the Engine or, when ``mcp`` is given, over MCP."""
    if args.tool:  # invoke a @mcp_tool semantic tool — the CLI counterpart of the MCP call
        try:
            if args.widget_actions:  # they used to be dropped without a word (#99)
                raise ValueError("--tool calls a function, not the app's widgets, so it can't be "
                                 "combined with --set or --click; use a separate call")
            if mcp is None:
                _engine(args)  # runs the app, registering its @mcp_tool definitions
            spec = next((s for s in registered_semantic_tools() if s.name == args.tool), None)
            if spec is None:
                names = [s.name for s in registered_semantic_tools()]
                raise ValueError(f"no semantic tool named {args.tool!r}"
                                 + (f"; available: {names}" if names else ""))
            kwargs = dict(_split_assignment(a) for a in (args.arg or []))
            if mcp is not None:  # the server applies the guardrails and the tool's schema
                result = mcp.call_tool(args.tool, kwargs)
            else:
                guard_semantic_tool(build_guardrails(args), args.tool,  # read-only / allow-list
                                    read_only=spec.read_only)
                from fastmcp.utilities.types import get_cached_typeadapter

                # FastMCP's adapter validates the arguments and invokes the function in one step.
                result = get_cached_typeadapter(spec.func).validate_python(kwargs)
                if asyncio.iscoroutine(result):
                    result = asyncio.run(result)
                if args.json or not isinstance(result, str):
                    # Use the same JSON conversion as FastMCP for semantic tool values.
                    # Keep the existing string fallback for values without JSON representation.
                    try:
                        result = to_jsonable_python(result, fallback=str)
                    except UnicodeDecodeError:
                        # Binary values are not in MCP's structured JSON.
                        # Retain the CLI's established representation for them.
                        pass
        except Exception as e:
            print(str(e), file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, default=str))
        else:
            print(result if isinstance(result, str) else json.dumps(result, default=str))
        return 0
    try:
        eng = _engine(args) if mcp is None else mcp
        for option, item in args.widget_actions or ():
            if option == "--click":
                eng.click(item)
                continue
            if "=" not in item:
                raise ValueError(f"--set expects 'identifier=value', got {item!r}")
            # An earlier action can reveal the widget, so resolve against the current app.
            targets = _set_targets(eng)
            ident, raw = _split_target(item, targets)
            eng.set_widget(ident, _resolve_value(targets.get(ident), raw))
        # --read prints everything read_output returns, session_state included, as --json and MCP
        # do (#149); so --read --state means both, not "--state wins" (#270).
        state_only = args.state and not args.read
        result = eng.get_state() if state_only else eng.read_output()
        # The structured app-level exception (present when the *served app* raised, as opposed to a
        # guardrail/load error). The agent sees it over MCP via read_output/get_layout, and --json
        # carries it, but the text CLI used to drop it — so a crashed app rendered as a clean
        # partial success at exit 0 (#58). get_state() doesn't carry it (parity with MCP get_state),
        # so read it from read_output when we're in --state mode.
        read = result if not state_only else eng.read_output()
        exception = read.get("exception")
        expectations = _check_expectations(args, read)
    except Exception as e:  # CLI: surface any failure as a clean message + exit 1
        print(str(e), file=sys.stderr)
        return 1
    if args.json:
        payload = _with_exception(result, exception)
        if expectations and "expectations" not in payload:  # a state key keeps its name
            payload = {**payload, "expectations": expectations}
        print(json.dumps(payload, indent=2, default=str))
    elif state_only:
        for k, v in result.items():
            print(f"  {k} = {v!r}")
    else:
        for o in result.get("outputs", []):
            print(f"  [{o['kind']}] {o['text']}")
        state = result.get("session_state") or {}
        if state or (args.read and args.state):  # the state block as inspect --layout prints it
            print("  session_state:")
            for k, v in state.items():
                print(f"    {k} = {v!r}")
    code = _report_exception(exception, args)
    if expectations and not _report_expectations(expectations, exception, args):
        return 1
    return code


def _comparable(value: Any) -> str:
    """A widget value as the agent receives it, for comparing a read before and after a write."""
    return json.dumps(value, sort_keys=True, default=str)


def _skip_reason(w: dict, clicking: bool = False) -> Optional[str]:
    if w.get("action") and not clicking:
        return "action (clicked, not set; --click clicks it)"
    if not w.get("supported", True):
        return "not supported"
    if w.get("disabled"):
        return "disabled"
    return None


def _check_click(fresh: Callable[[], Engine], ident: str) -> tuple[str, Optional[str]]:
    """Click one button in a session of its own and report whether that made the app fail (#273).
    A fresh session per click means one button's effect (a wizard step, a cleared form) can't
    change what the next one starts from, and a form submit sends the fields' reported values."""
    eng = fresh()
    before = eng.read_output().get("exception")
    try:
        eng.click(ident)
    except Exception as e:
        return "fail", f"the click was refused: {e}"
    after = eng.read_output().get("exception")
    if after and after != before:
        return "fail", f"clicking made the app raise: {after}"
    return "pass", None


def check_app(eng: Engine, fresh: Optional[Callable[[], Engine]] = None) -> list[dict]:
    """Write each settable widget's advertised value back to it and read the result (#260).

    The contract an agent relies on is that the ``value`` a widget reports can be sent to
    ``set_widget`` unchanged. A widget fails when that write raises, when it makes the app raise
    an exception it didn't have before, or when the value read back differs from what was
    advertised. Each widget is re-read just before its write, so the value sent is the one an
    agent would see at that moment; writing a widget's own value changes nothing (no on_change
    fires), and a failed write is rolled back by the runtime, so one widget can't skew the next.
    Buttons aren't clicked unless ``fresh`` is given (``check --click``): each is then clicked in
    a new session from ``fresh()``, since a click can have real side effects."""
    results = []
    for w0 in eng.list_widgets()["widgets"]:
        ident, kind = w0["identifier"], w0["kind"]
        row = {"identifier": ident, "kind": kind}
        skip = _skip_reason(w0, clicking=fresh is not None)
        if skip:
            results.append({**row, "status": "skip", "detail": skip})
            continue
        if w0.get("action"):
            status, detail = _check_click(fresh, ident)
            results.append({**row, "status": status, "detail": detail})
            continue
        current = next((w for w in eng.list_widgets()["widgets"]
                        if w["identifier"] == ident and w["kind"] == kind), None)
        if current is None:
            results.append({**row, "status": "fail",
                            "detail": "disappeared after an earlier widget was written back"})
            continue
        advertised = current.get("value")
        before = eng.read_output().get("exception")
        try:
            eng.set_widget(ident, advertised)
        except Exception as e:
            results.append({**row, "status": "fail",
                            "detail": f"rejected the value it reports: {e}"})
            continue
        after = eng.read_output().get("exception")
        if after and after != before:
            results.append({**row, "status": "fail",
                            "detail": f"writing back {advertised!r} made the app raise: {after}"})
            continue
        back = next((w for w in eng.list_widgets()["widgets"]
                     if w["identifier"] == ident and w["kind"] == kind), None)
        if back is None:
            results.append({**row, "status": "fail",
                            "detail": f"the widget disappeared after writing back {advertised!r}"})
        elif _comparable(back.get("value")) != _comparable(advertised):
            results.append({**row, "status": "fail",
                            "detail": f"wrote {advertised!r}, read back {back.get('value')!r}"})
        else:
            results.append({**row, "status": "pass", "detail": None})
    return results


NOT_AN_OPTION = "__not_an_option__"


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _finite(x: Any) -> bool:
    # number_input with no bounds advertises +/-1.8e308; there's no "below" that to probe.
    return _num(x) and abs(x) < 1e300


def _clock(text: str) -> Optional[int]:
    """'09:30' / '09:30:15' -> seconds since midnight, or None."""
    try:
        parts = [int(p) for p in text.split(":")]
    except (AttributeError, ValueError):
        return None
    if len(parts) not in (2, 3):
        return None
    h, m, sec = (parts + [0])[:3]
    return h * 3600 + m * 60 + sec


def adversarial_values(w: dict) -> list[tuple[Any, str]]:
    """Values outside a widget's domain, each with what makes it invalid (#279).

    They are derived only from what the widget advertises (its ``value``, ``schema`` and
    ``constraints``), never from the write path being tested, so a value the write accepts is a
    hole in what the agent was promised. A widget that advertises nothing to violate (a
    text_input without ``max_chars``) gets no values and is skipped."""
    kind, v = w["kind"], w.get("value")
    c = w.get("constraints") or {}
    schema = ((w.get("schema") or {}).get("properties") or {}).get("value") or {}
    lo, hi, step = c.get("min"), c.get("max"), c.get("step")
    pair = isinstance(v, list) and len(v) == 2
    out: list[tuple[Any, str]] = []
    if pair and v[0] != v[1] and kind in ("slider", "select_slider", "date_input"):
        out.append(([v[1], v[0]], "an inverted range"))
    if kind in ("checkbox", "toggle"):
        out += [(2, "not a boolean"), ("maybe", "not a boolean")]
    elif kind == "color_picker":
        out.append(("red", "not a #RGB/#RRGGBB color"))
    elif isinstance(c.get("options"), list) and c["options"]:
        opts = c["options"]
        array = schema.get("type") == "array" and not pair
        if array:
            out.append(([opts[0], opts[0]], "a duplicate member"))
            most = c.get("max_selections")
            if most and len(opts) > most:
                out.append((opts[:most + 1], "more than max_selections"))
        if kind == "multiselect" and c.get("accept_new_options"):
            return out  # An unlisted string is a valid new option.
        if array:
            out.append(([NOT_AN_OPTION], "not one of the advertised options"))
        elif pair:
            out.append(([opts[0], NOT_AN_OPTION], "not one of the advertised options"))
        else:
            out.append((NOT_AN_OPTION, "not one of the advertised options"))
    elif kind in ("slider", "number_input", "feedback") and (_num(v) or v is None):
        by = step if _num(step) and step > 0 else 1
        if _finite(lo):
            out.append((lo - by, "below the minimum"))
        if _finite(hi):
            out.append((hi + by, "above the maximum"))
        if c.get("integer"):
            out.append(((lo if _finite(lo) else 0) + 0.5, "not an integer"))
        # Only a slider's grid is out of reach for a human, who can only drag between its stops.
        # A number_input commits whatever is typed into it (Streamlit's frontend sends the parsed
        # text, not snapped to step; step only drives the +/- buttons), so 0.25 in a step=0.5 box
        # is a value a human can enter, and probing it was a false failure (#281).
        if (kind == "slider" and _finite(lo) and _num(step) and step > 0
                and (not c.get("integer") or step >= 2)):
            off = lo + (1 if c.get("integer") else step / 2)
            if not _finite(hi) or off < hi:
                out.append((off, "off the step grid"))
        out.append(("x", "not a number"))
    elif kind == "slider" and pair and all(_num(x) for x in v) and _finite(lo):
        out.append(([lo - (step if _num(step) and step > 0 else 1), v[1]], "below the minimum"))
    elif kind == "date_input" and isinstance(v, str):
        import datetime as _dt
        for bound, delta, why in ((lo, -1, "before the minimum"), (hi, 1, "after the maximum")):
            try:
                day = _dt.date.fromisoformat(bound) + _dt.timedelta(days=delta)
            except (TypeError, ValueError):
                continue
            out.append((day.isoformat(), why))
        out.append(("not a date", "not a date"))
    elif kind == "time_input" and isinstance(v, str):
        # Its picker also takes a typed time, so 09:07 on a 15-minute step is a value a human can
        # enter (as with number_input, #281), but it has no seconds.
        now = _clock(v)
        if now is not None:
            out.append((f"{now // 3600:02d}:{now // 60 % 60:02d}:30", "has seconds"))
        out.append(("25:61", "not a time"))
    elif kind in ("text_input", "text_area") and _num(schema.get("maxLength")):
        out.append(("x" * (int(schema["maxLength"]) + 1), "longer than maxLength"))
    return out


def adversarial_check(eng: Any, fresh: Callable[[], Any]) -> list[dict]:
    """Send each widget the out-of-domain values from ``adversarial_values`` and report the ones
    it accepts (#279). Each widget starts from a fresh session, and so does the probe after an
    accepted one, since an accepted write leaves an impossible value behind; a rejected write is
    rolled back by the runtime. Buttons aren't probed."""
    rows = []
    for w in eng.list_widgets()["widgets"]:
        if w.get("action"):
            continue
        ident, kind = w["identifier"], w["kind"]
        row = {"identifier": ident, "kind": kind}
        skip = _skip_reason(w, clicking=True)
        values = [] if skip else adversarial_values(w)
        if not values:
            rows.append({**row, "status": "skip",
                         "detail": skip or "advertises no constraint to violate", "probes": []})
            continue
        probes, session = [], None
        for value, why in values:
            session = session or fresh()
            before = session.read_output().get("exception")
            try:
                session.set_widget(ident, value)
            except Exception as e:
                probes.append({"value": value, "why": why, "outcome": "rejected",
                               "detail": str(e)})
                continue
            after = session.read_output().get("exception")
            back = next((x.get("value") for x in session.list_widgets()["widgets"]
                         if x["identifier"] == ident and x["kind"] == kind), None)
            session = None  # don't let the impossible value leak into the next probe
            raised = after and after != before
            if (why == "an inverted range" and not raised
                    and _comparable(back) == _comparable(value[::-1])):
                # Put back in order, as a human's crossed handles would be: a value a human can
                # produce, not the impossible state #101 is about.
                probes.append({"value": value, "why": why, "outcome": "normalized",
                               "detail": f"stored {back!r}"})
                continue
            detail = f"stored {back!r}"
            if raised:
                detail += f", and the app raised: {after}"
            probes.append({"value": value, "why": why, "outcome": "accepted", "detail": detail})
        accepted = [p for p in probes if p["outcome"] == "accepted"]
        if accepted:
            detail = "; ".join(f"accepted {p['value']!r} ({p['why']}), {p['detail']}"
                               for p in accepted)
            rows.append({**row, "status": "fail", "detail": detail, "probes": probes})
        else:
            n = sum(p["outcome"] == "rejected" for p in probes)
            parts = [f"rejected {n} out-of-domain value" + ("s" if n != 1 else "")] if n else []
            if n < len(probes):
                parts.append("put the inverted range back in order")
            detail = ", ".join(parts)
            rows.append({**row, "status": "pass", "detail": detail, "probes": probes})
    return rows


MAX_PROBED_OPTIONS = 20


def advertised_values(w: dict) -> tuple[list[Any], Optional[str]]:
    """Values a widget says it accepts, to send with ``check --probe`` (#263), and a note when
    they're only a sample. Like ``adversarial_values`` they come only from what the widget
    advertises: each option, each end of a range, both states of a checkbox, and ``null`` where
    the schema allows it. A widget whose domain can't be sampled this way gets none."""
    kind, v = w["kind"], w.get("value")
    c = w.get("constraints") or {}
    schema = ((w.get("schema") or {}).get("properties") or {}).get("value") or {}
    lo, hi = c.get("min"), c.get("max")
    types = schema.get("type")
    types = types if isinstance(types, list) else [types]
    pair = isinstance(v, list) and len(v) == 2 and kind in ("slider", "select_slider", "date_input")
    out: list[Any] = []
    note = None
    if kind in ("checkbox", "toggle"):
        out = [True, False]
    elif kind == "color_picker":
        out = ["#000000", "#fff"]
    elif isinstance(c.get("options"), list):
        opts = c["options"]
        picked = opts
        if len(opts) > MAX_PROBED_OPTIONS:  # spread over the list, both ends included
            last = MAX_PROBED_OPTIONS - 1
            picked = [opts[i * (len(opts) - 1) // last] for i in range(MAX_PROBED_OPTIONS)]
            note = f"{MAX_PROBED_OPTIONS} of {len(opts)} options"
        if pair:
            out = [[opts[0], opts[-1]]] if opts else []
        elif "array" in types:
            out = [[o] for o in picked]
        else:
            out = list(picked)
    elif kind in ("slider", "number_input", "feedback", "date_input"):
        usable = [x for x in (lo, hi) if isinstance(x, str) or _finite(x)]
        if pair or "array" in types:
            out = [[lo, hi]] if len(usable) == 2 else []
        else:
            out = usable or ([1] if kind == "number_input" else [])
    elif kind == "time_input":
        out = ["00:00", "23:45"]
    elif kind in ("text_input", "text_area"):
        most = schema.get("maxLength")
        out = ["probe"[:int(most)] if _num(most) else "probe"]
    if out and "null" in types:
        out.append(None)
    return out, note


def _same_value(sent: Any, back: Any) -> bool:
    """Whether a widget reads back what was written, allowing for the forms it may be reported in:
    the real type of a non-string option (2 for "2"), 5 for 5.0, or "09:30:00" for "09:30"."""
    if isinstance(sent, list) and isinstance(back, list):
        return len(sent) == len(back) and all(map(_same_value, sent, back))
    if sent is None or back is None:
        return sent is back
    if sent == back or str(sent) == str(back):
        return True
    clock = _clock(sent) if isinstance(sent, str) else None
    return clock is not None and isinstance(back, str) and clock == _clock(back)


def probe_check(eng: Any, fresh: Callable[[], Any]) -> list[dict]:
    """Send each widget the values it advertises (``advertised_values``) and fail it when one is
    refused, makes the app raise, or reads back as something else (#263). The default round trip
    can't see any of these: it only resends the value the widget already has. Each widget starts
    from a fresh session, and so does the value after a failed one."""
    rows = []
    widgets = eng.list_widgets()["widgets"]
    known = {(w["kind"], w["identifier"]) for w in widgets}
    for w in widgets:
        if w.get("action"):
            continue
        ident, kind = w["identifier"], w["kind"]
        row = {"identifier": ident, "kind": kind}
        skip = _skip_reason(w, clicking=True)
        values, note = ([], None) if skip else advertised_values(w)
        if not values:
            rows.append({**row, "status": "skip",
                         "detail": skip or "advertises no values to try", "probes": []})
            continue
        probes, session, reveals = [], None, []
        for value in values:
            session = session or fresh()
            before = session.read_output().get("exception")
            problem = None
            try:
                session.set_widget(ident, value)
            except Exception as e:
                problem = f"refused: {e}"
            else:
                after = session.read_output().get("exception")
                now = session.list_widgets()["widgets"]
                for x in now:
                    if (x["kind"], x["identifier"]) not in known:
                        known.add((x["kind"], x["identifier"]))
                        reveals.append({"identifier": x["identifier"], "kind": x["kind"],
                                        "value": value})
                back = next((x for x in now
                             if x["identifier"] == ident and x["kind"] == kind), None)
                if after and after != before:
                    problem = f"made the app raise: {after}"
                elif back is None:
                    problem = "the widget disappeared"
                elif not _same_value(value, back.get("value")):
                    problem = f"read back {back.get('value')!r}"
            if problem:
                session = None
            probes.append({"value": value, "outcome": "failed" if problem else "accepted",
                           "detail": problem})
        bad = [p for p in probes if p["detail"]]
        if bad:
            detail = "; ".join(f"{p['value']!r} {p['detail']}" for p in bad[:3])
            if len(bad) > 3:
                detail += f"; and {len(bad) - 3} more"
        else:
            detail = f"accepted {len(probes)} advertised value" + ("s" if len(probes) != 1 else "")
        if note:
            detail += f" ({note})"
        rows.append({**row, "status": "fail" if bad else "pass", "detail": detail,
                     "probes": probes, "reveals": reveals})
    return rows


def not_checked(app: str, eng: Any, results: list[dict], tools: list[dict],
                probe: list[dict]) -> list[dict]:
    """What a passing ``check`` says nothing about, as ``{name, reason}``, so a green CI step
    can't be read as covering all of the app (#292). A widget that appears only after a change is
    known only when ``--probe`` made that change."""
    out = [{"name": r["identifier"], "reason": r["detail"]}
           for r in results if r["status"] == "skip"]
    out += [{"name": r["name"], "reason": r["detail"]} for r in tools if r["status"] == "skip"]
    out += [{"name": f"st.{u['element']}", "reason": "not supported"}
            for u in eng.get_layout().get("unsupported") or []
            if u["element"] != "chat_message"]  # a container: what's inside it is read
    out += [{"name": x["identifier"], "reason": f"appears when {r['identifier']}={x['value']!r}"}
            for r in probe for x in r.get("reveals", ())]
    if other_pages(app):
        out.append({"name": "other pages", "reason": "only the landing page is opened"})
    return out


def _print_not_checked(rows: list[dict], limit: int = 10) -> None:
    if not rows:
        return
    print("Not checked:")
    by_reason: dict[str, list[str]] = {}
    for r in rows:
        by_reason.setdefault(r["reason"], []).append(r["name"])
    for reason, names in by_reason.items():
        more = f" and {len(names) - limit} more" if len(names) > limit else ""
        print(f"  {', '.join(names[:limit])}{more}: {reason}")


def _required_params(func: Callable) -> list[str]:
    """The parameters a call has to supply, which ``check`` has no value for."""
    import inspect
    try:
        params = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return []
    return [p.name for p in params if p.default is inspect.Parameter.empty
            and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]


def check_tools(eng: Any, writes: bool) -> list[dict]:
    """Call each ``@mcp_tool`` with no arguments and fail it if the call raises (#287).

    A read-only tool is called by default: its author declared it changes nothing. A write tool
    runs the app's own code, side effects included, so it's called only when ``writes`` is set
    (``check --click``, which already opts in to running the app's handlers). A tool with a
    required parameter is skipped, since check would have to invent its value. Over MCP (``eng``
    is an McpEngine) the call goes through the server, so FastMCP's serialization and its check of
    the result against the tool's output schema apply too."""
    import asyncio
    import inspect

    rows = []
    for spec in registered_semantic_tools():
        row = {"name": spec.name, "read_only": spec.read_only}
        required = _required_params(spec.func)
        if required:
            rows.append({**row, "status": "skip", "detail": "takes required argument(s) "
                         f"{', '.join(required)}, which check can't invent"})
            continue
        if not spec.read_only and not writes:
            rows.append({**row, "status": "skip",
                         "detail": "write tool (not declared read_only; --click calls it)"})
            continue
        try:
            if isinstance(eng, McpEngine):
                eng.call_tool(spec.name, {})
            else:
                result = spec.func()
                if inspect.isawaitable(result):  # an async tool raises only when awaited
                    asyncio.run(result)
        except Exception as e:
            first = (str(e).strip().splitlines() or [""])[0]  # a schema error runs to many lines
            rows.append({**row, "status": "fail", "detail": f"raised {type(e).__name__}: {first}"})
            continue
        rows.append({**row, "status": "pass", "detail": None})
    return rows


CORE_TOOLS = ("list_widgets", "get_layout", "set_widget", "click", "read_output", "get_state",
              "get_server_config")


class McpEngine:
    """The Engine calls ``check_app`` makes, sent over the MCP protocol instead (#275).

    It connects FastMCP's in-memory ``Client`` to a server built the way ``serve`` builds it, so
    each call goes through JSON-RPC, FastMCP's argument validation and its result serialization:
    the path a real agent's calls take, which the Engine-based commands never touch. No
    subprocess, no port. The client lives on an event loop in a background thread so that
    ``check_app`` can stay synchronous; each instance is one MCP session.
    """

    def __init__(self, server: Any):
        import asyncio
        import concurrent.futures
        import threading

        from fastmcp import Client

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        ready: concurrent.futures.Future = concurrent.futures.Future()
        self._stop: Any = None

        async def hold() -> None:
            self._stop = asyncio.Event()
            try:
                async with Client(server) as client:
                    ready.set_result(client)
                    await self._stop.wait()
            except BaseException as e:
                if not ready.done():
                    ready.set_exception(e)
                raise

        self._held = asyncio.run_coroutine_threadsafe(hold(), self._loop)
        try:
            self.client = ready.result()
        except BaseException:
            self._shutdown()
            raise

    def run(self, coro: Any) -> Any:
        import asyncio
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    def call(self, tool: str, arguments: Optional[dict] = None) -> dict:
        """Call a tool and return its result as the client received it. A tool error raises."""
        result = self.run(self.client.call_tool(tool, arguments or {}))
        if result.structured_content is not None:
            return result.structured_content
        return json.loads(result.content[0].text) if result.content else {}

    def list_widgets(self) -> dict:
        return self.call("list_widgets")

    def read_output(self) -> dict:
        return self.call("read_output")

    def get_layout(self) -> dict:
        return self.call("get_layout")

    def set_widget(self, identifier: str, value: Any) -> dict:
        return self.call("set_widget", {"identifier": identifier, "value": value})

    def click(self, identifier: str) -> dict:
        return self.call("click", {"identifier": identifier})

    def get_state(self) -> dict:
        return self.call("get_state")

    def call_tool(self, name: str, arguments: Optional[dict] = None) -> Any:
        """Call an ``@mcp_tool`` and return its result as the agent receives it (#277): FastMCP's
        structured result, unwrapped from the ``{"result": ...}`` envelope it puts around a
        non-object return, or else the text content (parsed when it's JSON)."""
        tool = next((t for t in self.run(self.client.list_tools()) if t.name == name), None)
        result = self.run(self.client.call_tool(name, arguments or {}))
        sc = result.structured_content
        if sc is not None:
            wrapped = bool((getattr(tool, "outputSchema", None) or {}).get("x-fastmcp-wrap-result"))
            return sc.get("result") if wrapped else sc
        texts = [c.text for c in result.content if getattr(c, "text", None) is not None]
        if not texts:
            return None
        text = "".join(texts)
        try:
            return json.loads(text)
        except ValueError:
            return text

    def close(self) -> None:
        if self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
            try:
                self._held.result(timeout=10)
            except Exception:
                pass
        self._shutdown()

    def _shutdown(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)


def _mcp_server(app: str, user: Optional[dict], context: Optional[dict],
                guard: Optional[Guardrails] = None,
                timeout: float = DEFAULT_TIMEOUT) -> Any:
    """The server ``serve`` would build for this app, for ``check --mcp`` and ``call --mcp``."""
    from .server import _load_app_semantic_tools, build_server

    validate_timeout(timeout)
    _load_app_semantic_tools(app, user, context, timeout)
    try:
        return build_server(app, guard=guard, user=user, context=context, timeout=timeout)
    except Exception as e:
        raise RuntimeError(f"couldn't build the MCP server, so serve would fail the same "
                           f"way: {e}") from e


def check_protocol(eng: McpEngine) -> list[dict]:
    """Check the MCP handshake: the server identifies itself as this streamlit-mcp version,
    and ``list_tools`` advertises the core tools plus every ``@mcp_tool`` the app defines, a
    read-only one with ``readOnlyHint`` (#275)."""
    from . import __version__

    rows = []
    info = eng.client.initialize_result.serverInfo
    got = f"{info.name} {info.version}"
    ok = info.name == "streamlit-mcp" and info.version == __version__
    rows.append({"check": "initialize", "status": "pass" if ok else "fail",
                 "detail": got if ok else f"server says {got}, expected streamlit-mcp "
                                          f"{__version__}"})
    tools = {t.name: t for t in eng.run(eng.client.list_tools())}
    expected = list(CORE_TOOLS) + [s.name for s in registered_semantic_tools()]
    problems = [f"{name} is not advertised" for name in expected if name not in tools]
    for spec in registered_semantic_tools():
        ann = getattr(tools.get(spec.name), "annotations", None)
        if spec.read_only and spec.name in tools and not getattr(ann, "readOnlyHint", None):
            problems.append(f"{spec.name} is read-only but not marked readOnlyHint")
    rows.append({"check": "list_tools", "status": "fail" if problems else "pass",
                 "detail": "; ".join(problems) if problems else f"{len(tools)} tools"})
    return rows


def cmd_check(args: argparse.Namespace) -> int:
    opened: list[McpEngine] = []
    protocol: list[dict] = []
    quieted = logging.getLogger("fastmcp")
    saved_level = quieted.level
    try:
        user, context = parse_user(args.user), parse_context(args.context)
        if args.mcp:
            # A refused write is a result here, not a server fault: keep FastMCP from printing
            # a traceback for each one.
            quieted.setLevel(logging.CRITICAL)
            server = _mcp_server(args.app, user, context, timeout=args.timeout)

            def fresh() -> Any:
                eng = McpEngine(server)  # a new connection is a new session
                opened.append(eng)
                return eng
        else:
            def fresh() -> Any:
                rt = AppTestRuntime(args.app, user=user, context=context,
                                    timeout=args.timeout)
                rt.run()
                return Engine(rt, app_path=args.app)  # no guardrails: the check has to write

        eng = fresh()
        if args.mcp:
            protocol = check_protocol(eng)
        exception = eng.read_output().get("exception")
        results = check_app(eng, fresh if args.click else None)
        adversarial = adversarial_check(eng, fresh) if args.adversarial else []
        probe = probe_check(eng, fresh) if args.probe else []
        tools = check_tools(eng, writes=args.click)
        unchecked = not_checked(args.app, eng, results, tools, probe)
    except Exception as e:
        print(str(e), file=sys.stderr)
        return 1
    finally:
        for e in opened:
            e.close()
        quieted.setLevel(saved_level)
    failed = [r for r in results if r["status"] == "fail"]
    checked = [r for r in results if r["status"] != "skip"]
    protocol_failed = any(r["status"] == "fail" for r in protocol)
    adv_failed = [r for r in adversarial if r["status"] == "fail"]
    adv_probed = [r for r in adversarial if r["status"] != "skip"]
    probe_failed = [r for r in probe if r["status"] == "fail"]
    probe_tried = [r for r in probe if r["status"] != "skip"]
    tools_failed = [r for r in tools if r["status"] == "fail"]
    tools_called = [r for r in tools if r["status"] != "skip"]
    via = " over MCP" if args.mcp else ""
    if args.json:
        out = {"results": results, "checked": len(checked), "failed": len(failed),
               "exception": exception}
        if args.mcp:
            out["protocol"] = protocol
        if args.adversarial:
            out["adversarial"] = adversarial
        if args.probe:
            out["probe"] = probe
        out["tools"] = tools
        out["not_checked"] = unchecked
        print(json.dumps(out, indent=2, default=str))
    else:
        for r in protocol:
            line = f"  {'protocol':<13} {r['check']:<14} {r['status'].upper()}"
            if r["detail"]:
                line += f"  {r['detail']}"
            print(line)
        for r in results:
            if r["status"] == "skip" and not args.all:
                continue
            line = f"  {r['kind']:<13} {r['identifier']:<14} {r['status'].upper()}"
            if r["detail"]:
                line += f"  {r['detail']}"
            print(line)
        for r in tools:
            if r["status"] == "skip" and not args.all:
                continue
            line = f"  {'mcp_tool':<13} {r['name']:<14} {r['status'].upper()}"
            if r["detail"]:
                line += f"  {r['detail']}"
            print(line)
        if exception:
            print(f"  exception: {exception}")
        if failed:
            print(f"{len(failed)} of {len(checked)} checked widgets failed{via}." if args.click
                  else f"{len(failed)} of {len(checked)} settable widgets can't be written back "
                  f"with the value they report{via}.")
        elif args.click:
            print(f"All {len(checked)} checked widgets pass{via}, buttons included.")
        else:
            print(f"All {len(checked)} settable widgets accept the value they report{via}.")
        if tools_failed:
            print(f"{len(tools_failed)} of {len(tools_called)} called @mcp_tool tools "
                  f"raised{via}.")
        elif tools_called:
            print(f"All {len(tools_called)} called @mcp_tool tools return without error{via}.")
        if protocol_failed:
            print("The MCP handshake check failed.")
        if args.probe:
            print("Advertised values (--probe):")
            for r in probe:
                if r["status"] == "skip" and not args.all:
                    continue
                print(f"  {r['kind']:<13} {r['identifier']:<14} {r['status'].upper()}  "
                      f"{r['detail']}")
            if probe_failed:
                print(f"{len(probe_failed)} of {len(probe_tried)} probed widgets fail on a value "
                      f"they advertise{via}.")
            else:
                print(f"All {len(probe_tried)} probed widgets take the values they "
                      f"advertise{via}.")
        if args.adversarial:
            print("Out-of-domain values (--adversarial):")
            for r in adversarial:
                if r["status"] == "skip" and not args.all:
                    continue
                print(f"  {r['kind']:<13} {r['identifier']:<14} {r['status'].upper()}  "
                      f"{r['detail']}")
            if adv_failed:
                print(f"{len(adv_failed)} of {len(adv_probed)} probed widgets accepted a value "
                      f"outside what they advertise{via}.")
            else:
                print(f"All {len(adv_probed)} probed widgets reject every out-of-domain "
                      f"value{via}.")
        _print_not_checked(unchecked)
    return 1 if (failed or exception or protocol_failed or adv_failed or probe_failed
                 or tools_failed) else 0


# --------------------------------------------------------------------- parser
def _version_string() -> str:
    from .server import version_string
    return version_string()


def _add_guard_flags(p: argparse.ArgumentParser, *, bearer: bool,
                     token_sources: bool = False) -> None:
    p.add_argument("--read-only", dest="read_only", action="store_true",
                   help="block state-changing actions")
    p.add_argument("--allow", action="append",
                   help="allow-list a widget identifier (repeatable). Hides the other widgets "
                        "and their session_state, not what the app renders: a value it displays "
                        "is still returned in the outputs")
    p.add_argument("--redact", action="append", metavar="KEY",
                   help="scrub this session_state key from every read (repeatable; e.g. a token "
                        "the app stores after login). Filters state only: a value the app "
                        "renders into an output is still returned")
    if bearer:
        p.add_argument("--bearer-token", dest="bearer_token",
                       help="require this bearer token on HTTP/SSE (enforced — 401 if the "
                            "Authorization header is missing or wrong; lets you bind a "
                            "non-loopback host)")
    if token_sources:  # keep the token out of argv, where ps and shell history see it (#253)
        p.add_argument("--bearer-token-env", dest="bearer_token_env", metavar="VAR",
                       help="read the bearer token from this environment variable instead")
        p.add_argument("--bearer-token-file", dest="bearer_token_file", metavar="PATH",
                       help="read the bearer token from the first line of this file instead "
                            "(e.g. a mounted secret)")


def _add_user_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--user", action="append", metavar="KEY=VALUE",
                   help="what the app reads as st.user (repeatable), e.g. --user "
                        "is_logged_in=true --user email=alice@example.com. Replaces AppTest's "
                        "default test user; true/false/null and JSON objects are parsed, "
                        "anything else is a string")
    p.add_argument("--context", action="append", metavar="KEY=VALUE",
                   help="what the app reads as st.context (repeatable), e.g. --context "
                        "locale=fr-FR --context timezone=Europe/Paris. Keys: "
                        + ", ".join(sorted(CONTEXT_FIELDS)) + " (headers and cookies can't be set)")


class _AppendWidgetAction(argparse.Action):
    """Collect different call flags in the order argparse encounters them."""

    def __call__(self, parser, namespace, values, option_string=None):
        actions = getattr(namespace, self.dest, None)
        if actions is None:
            actions = []
            setattr(namespace, self.dest, actions)
        actions.append((option_string, values))


def _add_cwd_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--cwd", metavar="DIR",
                   help="run the app in this directory, where it finds its relative files and "
                        ".streamlit/secrets.toml. Default: the current directory for a relative "
                        "app path, the app's own for an absolute one")


def _add_timeout_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="SECONDS",
                   help="how long one run of the app may take, for the first load and for each "
                        f"rerun (default: {DEFAULT_TIMEOUT:g})")


def _add_set_user_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--allow-set-user", dest="allow_set_user", action="store_true",
                   help="expose the set_user tool, which lets a client change st.user (log in as "
                        "someone else) for its session. Off by default: it lets any caller "
                        "impersonate any user. --read-only blocks it; an --allow list must name it")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="streamlit-mcp",
                                     description="Serve a Streamlit app as an MCP server.")
    parser.add_argument("--version", action="version", version=_version_string())
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="serve an app over MCP")
    p_serve.add_argument("app")
    p_serve.add_argument("--transport", choices=["stdio", "http", "sse"], default="stdio")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--session-ttl", dest="session_ttl", type=float, default=None,
                         metavar="SECONDS",
                         help="discard a client session idle for this long (HTTP/SSE; default: "
                              "never). The client's next call starts a fresh app session")
    p_serve.add_argument("--max-sessions", dest="max_sessions", type=int, default=None,
                         metavar="N",
                         help="keep at most N client sessions, discarding the least recently "
                              "used (default: unlimited)")
    _add_guard_flags(p_serve, bearer=True, token_sources=True)
    _add_user_flag(p_serve)
    _add_cwd_flag(p_serve)
    _add_timeout_flag(p_serve)
    _add_set_user_flag(p_serve)
    p_serve.set_defaults(func=cmd_serve)

    p_config = sub.add_parser(
        "config", help="print MCP client config for an app (its path made absolute)")
    p_config.add_argument("app")
    p_config.add_argument("--client", choices=["generic", "claude-desktop", "cursor", "claude-code",
                                                    "vscode"],
                          default="generic",
                          help="claude-code prints a `claude mcp add` command; vscode prints a "
                               ".vscode/mcp.json `servers` block; the others print an "
                               "mcpServers JSON block (default: generic)")
    p_config.add_argument("--name", default="streamlit-mcp", help="server name in the client")
    p_config.add_argument("--transport", choices=["stdio", "http", "sse"], default="stdio")
    p_config.add_argument("--host", default="127.0.0.1")
    p_config.add_argument("--port", type=int, default=8000)
    p_config.add_argument("--with", dest="with_packages", action="append", metavar="PKG",
                          help="add a package the app imports to uvx's environment (repeatable); "
                               "uvx runs streamlit-mcp in an environment of its own")
    p_config.add_argument("--local", action="store_true",
                          help="launch this environment's streamlit-mcp instead of uvx, so the "
                               "server sees the packages installed here")
    _add_guard_flags(p_config, bearer=True)
    _add_user_flag(p_config)
    _add_cwd_flag(p_config)
    _add_timeout_flag(p_config)
    _add_set_user_flag(p_config)
    p_config.set_defaults(func=cmd_config)

    p_example = sub.add_parser("example", help="write a small example app to try the commands on")
    p_example.add_argument("path", nargs="?", default="app.py",
                           help="the file to write (default: app.py); an existing file is kept")
    p_example.set_defaults(func=cmd_example)

    p_inspect = sub.add_parser("inspect", help="print the app's widgets")
    p_inspect.add_argument("app")
    p_inspect.add_argument("--layout", action="store_true", help="full layout (outputs, state, unsupported)")
    p_inspect.add_argument("--json", action="store_true")
    p_inspect.add_argument("--strict", action="store_true",
                           help="exit non-zero if the served app raised an uncaught exception")
    _add_guard_flags(p_inspect, bearer=False)
    _add_user_flag(p_inspect)
    _add_cwd_flag(p_inspect)
    _add_timeout_flag(p_inspect)
    p_inspect.set_defaults(func=cmd_inspect)

    p_call = sub.add_parser("call", help="drive the app (same engine agents use)")
    p_call.add_argument("app")
    p_call.add_argument("--set", dest="widget_actions", action=_AppendWidgetAction,
                        metavar="IDENTIFIER=VALUE", help="set a widget (repeatable, in flag order)")
    p_call.add_argument("--click", dest="widget_actions", action=_AppendWidgetAction,
                        metavar="IDENTIFIER", help="click a button (repeatable, in flag order)")
    p_call.add_argument("--tool", help="invoke a @mcp_tool semantic tool by name")
    p_call.add_argument("--arg", action="append",
                        help="key=value argument for --tool (repeatable)")
    p_call.add_argument("--read", action="store_true", help="print rendered output and session_state (default)")
    p_call.add_argument("--state", action="store_true", help="print session_state only (with --read, print both)")
    p_call.add_argument("--json", action="store_true")
    p_call.add_argument("--strict", action="store_true",
                        help="exit non-zero if the served app raised an uncaught exception")
    for option, metavar, text in (
            ("--expect-output", "TEXT", "exit non-zero unless an output contains TEXT once the "
                                        "last action has run (repeatable)"),
            ("--expect-no-output", "TEXT", "exit non-zero if an output contains TEXT (repeatable)"),
            ("--expect-state", "KEY=VALUE", "exit non-zero unless session_state[KEY] equals VALUE, "
                                            "parsed as --set parses it (repeatable)")):
        p_call.add_argument(option, dest="expectations", action=_AppendWidgetAction,
                            metavar=metavar, help=f"{text}; implies --strict")
    p_call.add_argument("--mcp", action="store_true",
                        help="run the sequence over the MCP protocol, through an in-memory client "
                             "connected to the server serve builds, and print what the agent "
                             "receives")
    _add_guard_flags(p_call, bearer=False)
    _add_user_flag(p_call)
    _add_cwd_flag(p_call)
    _add_timeout_flag(p_call)
    p_call.set_defaults(func=cmd_call)

    p_check = sub.add_parser(
        "check", help="write each widget's reported value back to it; exit 1 if any fails")
    p_check.add_argument("app")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--all", action="store_true",
                         help="also list the widgets it skips (buttons, disabled widgets)")
    p_check.add_argument("--click", action="store_true",
                         help="also click each button and form submit, each in a fresh session, "
                              "and fail if that makes the app raise; and call each write "
                              "@mcp_tool (read-only ones are always called). Clicks and write "
                              "tools run the app's handlers, side effects included")
    p_check.add_argument("--probe", action="store_true",
                         help="also send each widget the values it advertises (every option, both "
                              "ends of a range...), each widget in a fresh session, and fail it "
                              "if one is refused, reads back differently or makes the app raise. "
                              "Fires on_change, side effects included")
    p_check.add_argument("--adversarial", action="store_true",
                         help="also send each widget values outside what it advertises (off the "
                              "step grid, out of range, an unknown option, a duplicate member, "
                              "an inverted range...), each widget in a fresh session, and fail "
                              "it if one is accepted. An accepted value fires the widget's "
                              "on_change, side effects included")
    p_check.add_argument("--mcp", action="store_true",
                         help="run the check over the MCP protocol, through an in-memory client "
                              "connected to the server serve builds, and check the handshake")
    _add_user_flag(p_check)
    _add_cwd_flag(p_check)
    _add_timeout_flag(p_check)
    p_check.set_defaults(func=cmd_check)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    _force_utf8_output()
    _quiet_bare_mode_warning()
    args = build_parser().parse_args(argv)
    if args.func in (cmd_config, cmd_example):  # neither runs an app, so neither needs its folder
        return args.func(args)
    try:
        with _in_app_directory(args):
            return args.func(args)
    except ValueError as e:  # a bad --cwd; the commands report their own errors
        print(str(e), file=sys.stderr)
        return 1


def _cli() -> None:
    """Console-script entry point. Propagates the exit code — entry-point shims call the
    target and ignore its return value, so returning from main() would always exit 0."""
    if not sys.stdout.isatty():  # piped output (--json, a client) stays ours alone (#292)
        from .runtime import reserve_stdio
        reserve_stdio()
    raise SystemExit(main())


if __name__ == "__main__":
    _cli()
