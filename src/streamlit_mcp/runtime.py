"""Headless runtime that drives a Streamlit app via AppTest, behind an interface.

Streamlit has no callback graph — it reruns the whole script per interaction — so we
drive the app through ``streamlit.testing.v1.AppTest``: introspect widgets, set values,
click buttons (each triggers a rerun), and read the rendered element tree + session_state.

``Runtime`` is the interface so a lower-level ScriptRunner implementation can replace
``AppTestRuntime`` later without touching the element model, server, or CLI.
"""

from __future__ import annotations

import contextlib
import copy
import datetime
import difflib
import functools
import io
import json
import math
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable


@contextlib.contextmanager
def _stdout_to_stderr():
    """Keep the app's own output off stdout during a run. Streamlit prints an uncaught-exception
    traceback (and any ``print()`` the app makes) to stdout; stdout must stay clean for the CLI's
    ``--json`` and the stdio MCP JSON-RPC channel, so redirect it to stderr for the duration. The
    error itself is still captured in the snapshot's ``exception`` field (origin: dogfood #27)."""
    saved = sys.stdout
    sys.stdout = sys.stderr
    try:
        yield
    finally:
        sys.stdout = saved


_RESERVED: set = set()


def reserve_stdio(stdin: bool = False) -> None:
    """Keep this process's real stdout (and, with ``stdin``, stdin) for our own output and input.
    ``_stdout_to_stderr`` only swaps ``sys.stdout``; a subprocess the app starts inherits the real
    fd 1, so its output lands in the CLI's ``--json`` or the stdio JSON-RPC channel. Without a
    trailing newline it is glued to the next message, which an MCP client then drops. Its stdin
    is the channel too under stdio serve: a child that reads stdin takes the client's bytes, and
    on Windows starting a child at all stalls while the server is blocked reading that pipe.

    So ``sys.stdout`` (``sys.stdin``) moves to a private duplicate of fd 1 (fd 0), fd 1 points at
    stderr and fd 0 at the null device. Process-wide and one-way; calling it again is a no-op."""
    if "out" not in _RESERVED:
        sys.stdout.flush()
        channel = os.dup(1)
        os.dup2(2, 1)
        sys.stdout = open(channel, "w", encoding="utf-8", errors="replace", closefd=True)
        _RESERVED.add("out")
    if stdin and "in" not in _RESERVED:
        channel = os.dup(0)
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
        sys.stdin = open(channel, "r", encoding="utf-8", closefd=True)
        _RESERVED.add("in")


# What the run starting on this thread should see as st.user and st.context, on a Streamlit whose
# AppTest can't set them itself: before ~1.67 its runner hard-codes the user
# {"email": "test@example.com"} and sends no context. Thread-local because sessions are served on
# different threads, and AppTest builds and starts its runner on the calling thread.
_SEED_FOR_RUN = threading.local()

# One app run at a time in this process, whichever session it belongs to. AppTest swaps in a mock
# for the process-wide Runtime._instance and sets it to None when it finishes, so a run that ended
# while another session's was in progress killed that one's script thread: its write was lost and
# reported as a success (#292). _stdout_to_stderr swaps a process-wide sys.stdout too.
_RUN_LOCK = threading.Lock()

# The st.context keys AppTest can set, as (ContextInfo field, type). Headers, cookies and
# ip_address aren't in what a browser sends with a rerun, so AppTest can't set them (#239).
CONTEXT_FIELDS: dict[str, tuple[str, type]] = {
    "locale": ("locale", str),
    "timezone": ("timezone", str),
    "timezone_offset": ("timezone_offset", int),
    "url": ("url", str),
    "is_embedded": ("is_embedded", bool),
    "theme": ("color_scheme", str),
}
CONTEXT_THEMES = ("light", "dark")


def validate_context(context: Any) -> dict:
    """Check a context the app will read as st.context, by the rules AppTest applies, so a bad
    one is refused up front with our message rather than an AppTest error mid-run (#239). A None
    value leaves that key unset."""
    if not isinstance(context, dict):
        raise ValueError(f"a context must be an object, got {type(context).__name__}")
    for key, value in context.items():
        if key not in CONTEXT_FIELDS:
            raise ValueError(f"st.context key {key!r} can't be set; supported keys: "
                             f"{', '.join(sorted(CONTEXT_FIELDS))}")
        if value is None:
            continue
        _, kind = CONTEXT_FIELDS[key]
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            wanted = {bool: "true or false", int: "an integer"}.get(kind, "a string")
            raise ValueError(f"st.context {key} must be {wanted}, got {value!r}")
        if key == "theme" and value not in CONTEXT_THEMES:
            raise ValueError(f"st.context theme must be 'light' or 'dark', got {value!r}")
        if key == "timezone_offset" and not -2**31 <= value < 2**31:
            raise ValueError(f"st.context timezone_offset is out of range: {value}")
    return dict(context)


def _context_info(context: dict):
    """The ContextInfo proto a browser sends with a rerun, which is what st.context reads."""
    from streamlit.proto.ClientState_pb2 import ContextInfo

    info = ContextInfo()
    for key, value in context.items():
        if value is not None:
            setattr(info, CONTEXT_FIELDS[key][0], value)
    return info


def validate_user(user: Any) -> dict:
    """Check a user the app will read as st.user: a JSON object whose ``is_logged_in``, if
    present, is a boolean. Shared by ``--user`` and the ``set_user`` tool (#235, #237)."""
    if not isinstance(user, dict):
        raise ValueError(f"a user must be an object of st.user keys, got {type(user).__name__}")
    if "is_logged_in" in user and not isinstance(user["is_logged_in"], bool):
        raise ValueError(f"is_logged_in must be true or false, got {user['is_logged_in']!r}")
    return copy.deepcopy(user)


@contextlib.contextmanager
def _seeded_run(user: Optional[dict], context: Optional[dict]):
    """Seed st.user (#235) and st.context (#239) where needed and collect compile errors (#86)."""
    from streamlit.runtime.scriptrunner import ScriptRunnerEvent

    # Compilation stops before AppTest can render an exception element. The runner sends
    # the error on its script thread, so capture this run's list on the calling thread.
    errors: list[str] = []

    def on_event(sender: Any, event: ScriptRunnerEvent, **data: Any) -> None:
        if event is ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR:
            error = data["exception"]
            errors.append(f"{type(error).__name__}: {error}")

    _install_seeding_runner()
    _SEED_FOR_RUN.user = copy.deepcopy(user)
    _SEED_FOR_RUN.context = _context_info(context) if context is not None else None
    _SEED_FOR_RUN.on_event = on_event
    try:
        yield errors
    finally:
        _SEED_FOR_RUN.user = _SEED_FOR_RUN.context = _SEED_FOR_RUN.on_event = None


def _install_seeding_runner() -> None:
    """Swap AppTest's runner for one that takes user_info and context_info from _SEED_FOR_RUN
    (idempotent). ScriptRunner copies the user_info it is built with (``_user_info``) and the
    rerun request's ``context_info`` into each run's context, which st.user and st.context read."""
    import dataclasses

    from streamlit.runtime.scriptrunner import ScriptRunnerEvent
    from streamlit.testing.v1 import app_test

    base = app_test.LocalScriptRunner
    if getattr(base, "_streamlit_mcp_seeded", False):
        return

    class _SeedingRunner(base):  # type: ignore[misc, valid-type]
        _streamlit_mcp_seeded = True

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            on_event = getattr(_SEED_FOR_RUN, "on_event", None)
            if on_event is not None:
                self.on_event.connect(on_event)
            user = getattr(_SEED_FOR_RUN, "user", None)
            if user is not None:
                self._user_info = copy.deepcopy(user)
            self._streamlit_mcp_context = getattr(_SEED_FOR_RUN, "context", None)
            self._streamlit_mcp_died: Optional[BaseException] = None

        def _run_script_thread(self) -> None:
            # An app's own errors are caught inside and shown on the page. Anything that gets here
            # ended the thread before the run was finalized. AppTest doesn't notice: Streamlit 1.58
            # waits out the whole timeout, and 1.69 returns the page as if the run had worked.
            try:
                super()._run_script_thread()
            except BaseException as e:
                if not isinstance(e, SystemExit):  # sys.exit() in the app just ends its run
                    self._streamlit_mcp_died = e
                if not self.script_stopped():
                    from streamlit.proto.ClientState_pb2 import ClientState
                    self.on_event.send(self, event=ScriptRunnerEvent.SHUTDOWN,
                                       client_state=ClientState())

        def run(self, *args: Any, **kwargs: Any):  # type: ignore[no-untyped-def]
            tree = super().run(*args, **kwargs)
            died = self._streamlit_mcp_died
            if died is not None:
                raise RuntimeError(f"the app's run stopped before it finished: "
                                   f"{type(died).__name__}: {died}") from died
            return tree

        def request_rerun(self, rerun_data):  # type: ignore[no-untyped-def]
            if self._streamlit_mcp_context is not None:
                rerun_data = dataclasses.replace(rerun_data,
                                                 context_info=self._streamlit_mcp_context)
            return super().request_rerun(rerun_data)

    app_test.LocalScriptRunner = _SeedingRunner

# The widget kinds we drive (origin R10). Order is display order.
# The one color a color_picker takes: #RGB or #RRGGBB. The write check (_validate_color) and the
# advertised schema (elements.tool_schema_for) both read it, so the schema can't drift from the
# rule again (#102).
COLOR_PATTERN = r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$"  # used with fullmatch: no trailing \n

# Seconds one app run may take: the first load and each rerun. A cold first run can pass 30s on
# imports alone, so the default leaves room; --timeout changes it (#142).
DEFAULT_TIMEOUT = 120.0


def validate_timeout(timeout: Any) -> float:
    """A usable run limit as a float, or ValueError. nan and inf would never time out."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(f"--timeout must be a positive number of seconds, got {timeout}")
    return float(timeout)


SUPPORTED_KINDS = (
    "text_input",
    "number_input",
    "text_area",
    "slider",
    "select_slider",
    "selectbox",
    "multiselect",
    "checkbox",
    "toggle",
    "radio",
    "button",
    "date_input",
    "time_input",
    "color_picker",
    "pills",
    "segmented_control",
    "feedback",
    "data_editor",
)

# st.data_editor has no typed accessor before ~1.67 and arrives as a `dataframe` node either way;
# what separates it from a read-only st.dataframe is the proto's editing_mode (#204).
_EDITABLE_MODES = ("FIXED", "DYNAMIC")
_EMPTY_EDITS = {"edited_rows": {}, "added_rows": [], "deleted_rows": []}
# data_editor column types a browser edits with a picker (#250): the ISO form each takes,
# and the JSON Schema string format advertised for it.
_TEMPORAL_CELLS = {"datetime": "YYYY-MM-DDTHH:MM:SS", "date": "YYYY-MM-DD", "time": "HH:MM:SS",
                   "datetime with a UTC offset": "YYYY-MM-DDTHH:MM:SS+HH:MM"}
_TEMPORAL_FORMATS = {"datetime": "date-time", "date": "date", "time": "time"}
_SLIDER_TEMPORAL_TYPES = {"DATE": datetime.date, "TIME": datetime.time, "DATETIME": datetime.datetime}
# The only shape each picker sends (#256, #258): pd.Timestamp alone also reads "09:30:00" as
# today at 09:30 and "2026-03-01T09:30" as a date, which a date-only picker can't produce, and a
# datetime picker always sends both a date and a time. A UTC offset must match the column: the
# app crashes when Streamlit writes an offset into a naive column, or none into an aware one.
_TIME_SHAPE = r"\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?"
_DATETIME_SHAPE = r"\d{4}-\d{2}-\d{2}T" + _TIME_SHAPE
_TEMPORAL_SHAPES = {"date": re.compile(r"\d{4}-\d{2}-\d{2}"),
                    "time": re.compile(_TIME_SHAPE),
                    "datetime": re.compile(_DATETIME_SHAPE),
                    "datetime with a UTC offset": re.compile(_DATETIME_SHAPE
                                                             + r"(Z|[+-]\d{2}:\d{2})")}
_NO_DEFAULT = object()  # a widget whose default couldn't be read (see _widget_default)

# st.pills and st.segmented_control are the SAME element in the tree — both arrive typed
# `button_group`, which is why they were once written off as undetectable — but AppTest exposes
# them under separate typed accessors. Resolving the real kind from those accessors is what lets
# them be supported under the names an agent actually writes in the app, rather than a shared
# protobuf name that matches neither.
BUTTON_GROUP_KINDS = ("pills", "segmented_control")

# Widgets that pick from `options`, each of which the app's format_func turns into a label.
CHOICE_KINDS = ("selectbox", "radio", "select_slider", "multiselect", *BUTTON_GROUP_KINDS)


class _Label(str):
    """An option's displayed label on its way to AppTest, which must not format it again (#107).

    A browser sends the label the user picked. AppTest instead takes the raw option and runs the
    app's format_func on it, but it never exposes the raw options, so we only have labels. Passing
    a plain label got it formatted twice: ``f"Week {x}"`` turned "Week 2" into "Week Week 2", and a
    label equal to another raw option silently selected that other option. ``sent`` is the value as
    the caller gave it (the int ``2`` for the label "2"), for reporting a held form field."""

    sent: Any

    def __new__(cls, value: Any) -> "_Label":
        label = super().__new__(cls, value)
        label.sent = value
        return label

# st.feedback's option count is fixed by its style and is not exposed on the AppTest element, so it
# comes off the widget proto's enum — keyed by NAME rather than number, so a renumbering upstream
# can't silently turn thumbs into a 5-point scale.
_FEEDBACK_OPTION_COUNTS = {"THUMBS": 2, "FACES": 5, "STARS": 5}

# Output element kinds we render to agent-readable text.
#
# The prose kinds alone left an agent unable to see the two things an app most often says back to
# it. The STATUS kinds are the load-bearing ones: an agent that sets a field and clicks submit had
# no way to tell whether the app answered st.success("Saved") or st.error("Invalid date") — the
# outcome of its own action was invisible, so it could only re-read widget values and guess. The
# DATA kinds carry the results an app reports through (a metric on a dashboard, a table of rows,
# a JSON payload) rather than through markdown.
#
# `exception` is deliberately NOT here; snapshot() handles it. An *uncaught* crash renders as an `exception` element too,
# indistinguishable from a deliberate st.exception(e), so including it would duplicate the crash
# into `outputs` — and the crash already has its own dedicated surface, the snapshot's `exception`
# field (#27/#58/#64). One surface per fact.
OUTPUT_KINDS = (
    # prose
    "title", "header", "subheader", "markdown", "caption", "text", "latex",
    # status — what the app says about what just happened
    "success", "error", "warning", "info", "toast",
    # data — results reported as something other than prose
    "metric", "code", "json", "dataframe", "table",
)

# Rendered elements that show the user nothing to read.
_DECORATION = {"divider", "balloons", "snow", "empty", "space", "skeleton", "logo", "spinner"}
# Inputs are reported as widgets, or by elements.detect_unsupported, so they aren't outputs too.
_UNDRIVEN_INPUTS = {"button_group", "form_submit_button", "file_uploader", "camera_input",
                    "audio_input", "chat_input", "download_button", "link_button", "page_link"}
# Protobuf names that differ from what an app author calls the element.
_ELEMENT_NAMES = {"imgs": "image", "deck_gl_json_chart": "map", "iframe": "embedded page",
                  "help_info": "help", "component_instance": "custom component",
                  "bidi_component": "custom component"}

# live()'s own bookkeeping key. It has to sit in the app's session_state, but it isn't the app's (#77).
LIVE_VERSION_KEY = "_smcp_live_v"

# An output's text becomes agent context, and some kinds are unbounded: st.json serializes a whole
# structure (a 2000-element list is ~11 KB), where a DataFrame self-truncates through pandas. Cap
# what any single element contributes so one big output can't crowd out the rest of the app.
MAX_OUTPUT_CHARS = 2000

# A chart's records go into a structured `data` field rather than its text. A year of daily values
# across a few series is thousands of points, so the field is capped like the text is, and the
# text says how many points there are and how many are included.
MAX_CHART_POINTS = 200

# st.line_chart/bar_chart/area_chart/scatter_chart melt the app's DataFrame into long form under
# these generated column names. They are renamed to what they mean, so a record reads
# {"x": "Jan", "series": "revenue", "value": 10} rather than echoing Streamlit's internals.
# Each generated name has fallbacks: the app's own columns keep their names, so a one-column
# chart of a column called "x" puts its index under "index" rather than a second "x" (#213).
_CHART_COLUMNS = {
    "index -- streamlit-generated": ("x", "index"),
    "color -- streamlit-generated": ("series",),
    "value -- streamlit-generated": ("value",),
}


def _chart_renames(columns: list) -> dict:
    """How to rename one chart frame's generated columns without colliding with its others.
    A generated column whose names are all taken keeps its generated name."""
    taken = {c for c in columns if c not in _CHART_COLUMNS}
    renames = {}
    for generated, names in _CHART_COLUMNS.items():
        if generated in columns:
            name = next((n for n in names if n not in taken), None)
            if name:
                renames[generated] = name
                taken.add(name)
    return renames


# Plotly trace types whose points are x/y pairs as plotted. Others are computed from their data
# (a histogram bins raw samples) or aren't x/y at all (pie, maps, 3-D), so they aren't read.
_PLOTLY_XY_TRACES = {"scatter", "scattergl", "bar"}
# Fills that draw an area under (or between) traces, down to an axis or the previous trace.
_PLOTLY_AREA_FILLS = {"tozeroy", "tozerox", "tonexty", "tonextx", "tonext"}


def _plotly_array(value) -> Optional[list]:
    """A Plotly trace's x or y as a list. Plotly writes numpy and pandas data as a typed array,
    {"dtype": "f8", "bdata": <base64>}, rather than a JSON list; a plain list is used as is."""
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and isinstance(value.get("bdata"), str):
        import base64

        import numpy as np
        dtype = np.dtype(value.get("dtype") or "f8").newbyteorder("<")
        return np.frombuffer(base64.b64decode(value["bdata"], validate=True), dtype=dtype).tolist()
    return None


def _json_safe(v):
    """NaN and infinity aren't JSON; a client reads them as null, as pandas' to_json writes them."""
    return None if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))) else v

# The vega-lite mark a chart draws, named as a person would call the chart. st.scatter_chart draws
# circles and altair's mark_point draws points; both are scatter plots.
_CHART_MARKS = {"circle": "scatter", "point": "scatter"}

# The two container nodes _walk yields before their children. They bracket the tree rather than
# being content in it, so they never count as the last rendered element (see app_exception).
_ROOT_BLOCKS = ("sidebar", "main")


def _hashable(value: Any) -> Any:
    """A chart record value as a set/dict key; JSON records hold only scalars, lists and dicts."""
    return json.dumps(value, sort_keys=True) if isinstance(value, (list, dict)) else value


def _display(value: Any) -> str:
    """A value as it should read in an error message an agent or human acts on: dates and times as
    the ISO strings they're set with, not ``datetime.date(2026, 1, 1)`` Python reprs."""
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time)):
        return repr(value.isoformat())
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_display(v) for v in value) + "]"
    return repr(value)


class RuntimeError_(Exception):
    """Base error for runtime operations."""


class WidgetNotFound(RuntimeError_):
    """Raised when an identifier matches no widget."""

    @classmethod
    def for_identifier(cls, identifier: object, available: list[str]) -> WidgetNotFound:
        message = f"no widget matching {identifier!r}."
        if isinstance(identifier, str):
            matches = difflib.get_close_matches(identifier, available, n=1)
            if matches:
                message += f" Did you mean {matches[0]!r}?"
        limit = 20
        message += f" Available identifiers: {available[:limit]!r}"
        if len(available) > limit:
            message += f" (and {len(available) - limit} more)"
        return cls(message + ".")


def advertised_identifier(kind: str, index: int, key: Optional[str], label: Optional[str]) -> str:
    """The one handle a widget is advertised under — key, else label, else ``kind[index]``. Both
    list_widgets (what an agent is told) and _find (what a write resolves) use it."""
    return key or label or f"{kind}[{index}]"


@dataclass
class WidgetSnapshot:
    kind: str
    index: int
    key: Optional[str]
    label: Optional[str]
    value: Any
    options: Optional[list] = None
    min: Any = None
    max: Any = None
    step: Any = None
    # The widget's numeric data type ("INT"/"FLOAT", or a slider's "DATE"/"TIME"/"DATETIME"), read
    # off its proto — None for kinds that carry none. See AppTestRuntime._data_type.
    data_type: Optional[str] = None
    disabled: bool = False
    # The st.form this widget belongs to (a field, or the form's submit button); None outside one.
    form: Optional[str] = None
    # data_editor only: its column names, and whether rows can be added/deleted (num_rows="dynamic").
    columns: Optional[list] = None
    dynamic: Optional[bool] = None
    # data_editor only: {column: JSON type} for the columns whose cells are type-checked (#218).
    column_types: Optional[dict] = None
    # data_editor only: {column: {"options": [...]} | {"min": x, "max": y}} from the app's
    # column_config SelectboxColumn / NumberColumn (#220).
    column_rules: Optional[dict] = None
    # data_editor only: columns the app made read-only (disabled=[...] or column_config
    # disabled=True), which a browser user can't edit (#223).
    disabled_columns: Optional[list] = None
    accept_new_options: bool = False
    max_selections: Optional[int] = None  # multiselect: how many members it takes (#80)
    max_chars: Optional[int] = None  # text_input/text_area (#97)


@dataclass
class OutputSnapshot:
    kind: str
    text: str
    # The records behind the output, for kinds whose text can only summarize them (a chart).
    data: Optional[list] = None
    # Which record key holds a chart's x-axis, its series and its plotted value (#233). The keys
    # are the app's own column names on some charts, so a reader can't assume them.
    fields: Optional[dict] = None


@dataclass
class RuntimeSnapshot:
    widgets: list[WidgetSnapshot] = field(default_factory=list)
    outputs: list[OutputSnapshot] = field(default_factory=list)
    session_state: dict = field(default_factory=dict)
    exception: Optional[str] = None


@runtime_checkable
class Runtime(Protocol):
    """The interface the element model, server, and CLI depend on."""

    def run(self) -> None: ...
    def snapshot(self) -> RuntimeSnapshot: ...
    def set_widget(self, identifier: str, value: Any) -> None: ...
    def click(self, identifier: str) -> None: ...


class AppTestRuntime:
    """Drives one Streamlit app instance via AppTest. One instance == one session."""

    def __init__(self, app_path: Optional[str] = None, *, script: Optional[str] = None,
                 user: Optional[dict] = None, context: Optional[dict] = None,
                 timeout: float = DEFAULT_TIMEOUT):
        self._timeout = validate_timeout(timeout)
        from streamlit.testing.v1 import AppTest

        if script is not None:
            self.at = AppTest.from_string(script)
        elif app_path is not None:
            # AppTest.from_file resolves a relative path against ITS caller's file (this module,
            # in site-packages), not the working directory, so resolve it here (#91, #244).
            path = os.path.abspath(os.path.expanduser(app_path))
            if not os.path.isfile(path):
                # Streamlit's own message says a relative path resolves against the caller's
                # file, which isn't true here; say what is.
                raise FileNotFoundError(f"App file not found at {path}. A relative path is "
                                        f"resolved against the current directory, "
                                        f"{os.getcwd()}.")
            self.at = AppTest.from_file(path)
        else:
            raise ValueError("provide app_path or script")
        # What the app reads as st.user (#235). None keeps AppTest's own default test user. It
        # REPLACES that default rather than merging into it, as a real login shows only the
        # identity provider's claims.
        self._user = copy.deepcopy(user) if user is not None else None
        if self._user is not None and hasattr(self.at, "user"):
            self.at.user = copy.deepcopy(self._user)
        # What the app reads as st.context (#239); None keeps AppTest's empty default.
        self._context = validate_context(context) if context is not None else None
        if self._context is not None and hasattr(self.at, "context"):
            self.at.context = dict(self._context)
        self._started = False
        self._compile_error: Optional[str] = None
        # Writes to st.form fields that are waiting for that form's submit click:
        # form id -> {widget id -> value}. See _hold_for_submit.
        self._pending_forms: dict[str, dict[str, Any]] = {}
        # Applied st.data_editor edits, by session_state key: {edited_rows, added_rows, deleted_rows}.
        # Re-asserted before every run, because whether AppTest keeps this state across reruns
        # depends on the Streamlit version (1.58 drops it, 1.67 keeps it). See _edit_table.
        self._table_edits: dict[str, dict] = {}

    def _run_script(self, *, clear_groups=()) -> None:
        """Run the app, keeping its stdout output (tracebacks, print) off our stdout. The
        limit is ours (``--timeout``), not AppTest's 3s default, which trips for a slow app."""
        for state_key, edits in self._table_edits.items():
            self.at.session_state[state_key] = copy.deepcopy(edits)
        if self._started:
            self._keep_new_options()
        with _RUN_LOCK, _stdout_to_stderr(), _seeded_run(
                None if hasattr(self.at, "user") else self._user,
                None if hasattr(self.at, "context") else self._context) as compile_errors:
            # Older AppTest (including 1.58 and 1.64) reads the previous selection back
            # immediately after ButtonGroup.set_value(None). Send the empty selection a
            # browser sends in that case. set_value([]) would format [] as a single option.
            stale_ids = {el.id for el in clear_groups if el.value is not None}
            if stale_ids:
                states = self.at._tree.get_widget_states()
                for widget in states.widgets:
                    if widget.id in stale_ids:
                        del widget.string_array_value.data[:]
                run = functools.partial(self.at._run, states)
            else:
                run = self.at.run
            try:
                run(timeout=self._timeout)
            except RuntimeError as e:
                if "timed out" not in str(e):
                    raise
                raise RuntimeError(
                    f"the app's run passed the {self._timeout:g}s limit. If it needs longer (loading "
                    f"a model, a slow query), raise it with --timeout SECONDS on the streamlit-mcp "
                    f"command.") from e
        self._compile_error = compile_errors[-1] if compile_errors else None

    def run(self) -> None:
        self._run_script()
        self._started = True

    def _ensure(self) -> None:
        if not self._started:
            self.run()

    # ------------------------------------------------------------- introspect
    def _walk(self):
        """Yield sidebar and main elements in render order, then the open dialog if any.
        AppTest's typed accessors (at.text_input, at.markdown, ...) each return one list per kind,
        so concatenating them kind-by-kind reorders the app — every heading hoisted above all body
        text, a form's fields regrouped by type — bearing no relation to how it renders (#39).
        Walking the blocks preserves render order and still yields the same rich element objects.
        Sidebar first (it's the left rail / first in the DOM), then main; nested blocks (columns,
        expanders) recurse, and their container nodes fall through since their .type isn't a
        widget/output kind. at.main alone excludes the sidebar, so both roots are walked."""
        for root in (getattr(self.at, "sidebar", None), self.at.main):
            if root is None:
                continue
            yield from root
        # Dialogs are modal overlays in AppTest's event block, outside main and sidebar.
        # Walk only the dialog subtree; toasts are collected separately after the outputs.
        for event in self.at.get("event"):
            for dialog in event.get("dialog"):
                yield from dialog

    def _iter_widgets(self):
        """(kind, index, el) for every supported widget in document order. The single source of
        widget identity — snapshot() (what an agent reads) and _find() (what set_widget/click
        resolve) both consume it, so an advertised identifier is exactly the one _find accepts,
        including the ``kind[index]`` fallback (#41). ``index`` is a per-kind counter in this order."""
        supported = set(SUPPORTED_KINDS)
        overrides = self._button_group_kinds()
        kind_index: dict[str, int] = {}
        for el in self._walk():
            kind = getattr(el, "type", None)
            if kind == "button_group":
                # Shared protobuf name for pills and segmented_control — resolve which one it is.
                # An unrecognized button_group (a future widget on the same proto) maps to None and
                # falls through as unsupported, rather than being driven under the wrong kind.
                kind = overrides.get(self._widget_id(el))
            elif kind == "dataframe" and self._editing_mode(el) in _EDITABLE_MODES:
                kind = "data_editor"
            if kind in supported:
                idx = kind_index.get(kind, 0)
                kind_index[kind] = idx + 1
                yield kind, idx, el

    @staticmethod
    def _editing_mode(el) -> Optional[str]:
        """A dataframe node's editing mode by enum NAME (READ_ONLY / FIXED / DYNAMIC), else None."""
        proto = getattr(el, "proto", None)
        try:
            field = proto.DESCRIPTOR.fields_by_name["editing_mode"]
            return field.enum_type.values_by_number[proto.editing_mode].name
        except Exception:
            return None

    @classmethod
    def _table_rows(cls, el) -> list:
        """The editor's ORIGINAL rows as JSON records: AppTest only ever holds the data the app
        passed in. The grid with its edits applied is reported beside it as ``table``."""
        import json
        df = getattr(el, "value", None)
        try:
            rows = json.loads(df.to_json(orient="records", date_format="iso"))
        except Exception:
            return []
        # pandas writes a date as a midnight datetime; a date column's cell is "YYYY-MM-DD", the
        # form its schema advertises and a write takes (#252).
        for c, typ in cls._column_types(el).items():
            if typ != "date" or c not in df.columns:
                continue
            for row, v in zip(rows, df[c]):
                if c in row and hasattr(v, "isoformat") and row[c] is not None:
                    row[c] = v.isoformat()
        return rows

    @staticmethod
    def _column_types(el) -> dict:
        """{column: type} for an editor's columns whose cells a browser user can only fill with
        one type: integer, number, boolean, or string (an object column holding only strings), and
        datetime, date or time, which a browser edits with a picker (#250). The one source for
        both the advertised schema and the write check (#218). Other columns (categories, mixed)
        are left out and not checked."""
        import datetime as dt
        from pandas.api import types as pt
        df = getattr(el, "value", None)
        out: dict = {}
        for c in getattr(df, "columns", []):
            col = df[c]
            vals = col.dropna() if pt.is_object_dtype(col) else ()
            if pt.is_datetime64_any_dtype(col):
                out[str(c)] = "datetime"
            elif len(vals) and all(isinstance(v, dt.datetime) for v in vals):
                out[str(c)] = "datetime"
            elif len(vals) and all(isinstance(v, dt.date) for v in vals):
                out[str(c)] = "date"
            elif len(vals) and all(isinstance(v, dt.time) for v in vals):
                out[str(c)] = "time"
            elif pt.is_bool_dtype(col):
                out[str(c)] = "boolean"
            elif pt.is_integer_dtype(col):
                out[str(c)] = "integer"
            elif pt.is_float_dtype(col):
                out[str(c)] = "number"
            elif pt.is_string_dtype(col) or pt.is_object_dtype(col):
                vals = col.dropna()
                if len(vals) and all(isinstance(v, str) for v in vals):
                    out[str(c)] = "string"
        return out

    @classmethod
    def _write_types(cls, el) -> dict:
        """``_column_types`` for the write check: a datetime column holding timezone-aware values
        takes a datetime with a UTC offset, and a naive one a datetime without (#258)."""
        from pandas.api import types as pt
        df = getattr(el, "value", None)
        types = cls._column_types(el)
        for c, typ in types.items():
            if typ != "datetime" or c not in getattr(df, "columns", []):
                continue
            col = df[c]
            if pt.is_datetime64_any_dtype(col):
                aware = getattr(col.dt, "tz", None) is not None
            else:
                vals = col.dropna()
                aware = bool(len(vals)) and vals.iloc[0].tzinfo is not None
            if aware:
                types[c] = "datetime with a UTC offset"
        return types

    @staticmethod
    def _column_config(el) -> dict:
        """The app's column_config for an editor, as Streamlit sends it (proto.columns JSON)."""
        import json
        try:
            config = json.loads(getattr(getattr(el, "proto", None), "columns", "") or "{}")
        except ValueError:
            return {}
        return config if isinstance(config, dict) else {}

    @classmethod
    def _disabled_columns(cls, el) -> list:
        """Columns a browser shows read-only: st.data_editor(disabled=[...]) and column_config
        disabled=True both arrive as `disabled: true` in the column config (#223)."""
        columns = [str(c) for c in getattr(getattr(el, "value", None), "columns", [])]
        config = cls._column_config(el)
        return [c for c in columns
                if isinstance(config.get(c), dict) and config[c].get("disabled") is True]

    @classmethod
    def _column_rules(cls, el) -> dict:
        """{column: rule} for the value rules the app set in column_config, which a browser's cell
        editor enforces: a SelectboxColumn's options (a dropdown, no free text) and a
        NumberColumn's min_value/max_value. The one source for the advertised constraints and the
        write check (#220). Other column_config settings aren't checked."""
        config = cls._column_config(el)
        columns = {str(c) for c in getattr(getattr(el, "value", None), "columns", [])}
        out: dict = {}
        for col, cfg in config.items():
            tc = cfg.get("type_config") if isinstance(cfg, dict) else None
            if col not in columns or not isinstance(tc, dict):
                continue
            if tc.get("type") == "selectbox" and isinstance(tc.get("options"), list):
                out[col] = {"options": list(tc["options"])}
            elif tc.get("type") == "number":
                rule = {k: tc[src] for k, src in (("min", "min_value"), ("max", "max_value"))
                        if isinstance(tc.get(src), (int, float)) and not isinstance(tc[src], bool)}
                if rule:
                    out[col] = rule
        return out

    @classmethod
    def _cell_value(cls, column: str, typ: Optional[str], v: Any, where: str,
                    rule: Optional[dict] = None) -> Any:
        """A cell value checked against its column's type and column_config rule (#218, #220)."""
        v = cls._cell_type(column, typ, v, where)
        if v is None or not rule:
            return v
        if "options" in rule and v not in rule["options"]:
            raise RuntimeError_(f"{v!r} is not a valid option for {column} in {where}; "
                                f"choose one of {rule['options']}")
        num = isinstance(v, (int, float)) and not isinstance(v, bool)
        if ("min" in rule or "max" in rule) and not num:
            raise RuntimeError_(f"{column} in {where} must be a number; got {v!r}")
        if "min" in rule and v < rule["min"]:
            raise RuntimeError_(f"{v!r} is out of range for {column} in {where}: "
                                f"minimum is {rule['min']}")
        if "max" in rule and v > rule["max"]:
            raise RuntimeError_(f"{v!r} is out of range for {column} in {where}: "
                                f"maximum is {rule['max']}")
        return v

    @staticmethod
    def _cell_type(column: str, typ: Optional[str], v: Any, where: str) -> Any:
        """A cell value checked against its column's type, as the browser's cell editor would.
        Streamlit itself coerces a misfit to NaN with only a stderr traceback, so the edit has to
        be rejected here, before anything is written (#218). null clears the cell."""
        if v is None or typ is None:
            return v
        num = isinstance(v, (int, float)) and not isinstance(v, bool)
        if typ == "integer":
            if num and float(v).is_integer():
                return int(v)
            want = "an integer"
        elif typ == "number":
            if num:
                return v
            want = "a number"
        elif typ == "boolean":
            if isinstance(v, bool):
                return v
            want = "true or false"
        elif typ in _TEMPORAL_CELLS:
            # Streamlit parses these cells with pd.Timestamp and stores NaT, logging only a
            # stderr warning, when that fails; a browser's picker only sends an ISO string.
            import pandas as pd
            fmt = _TEMPORAL_CELLS[typ]
            shape = _TEMPORAL_SHAPES.get(typ)
            if (isinstance(v, str) and v.strip().lower() not in ("now", "today")
                    and (shape is None or shape.fullmatch(v))):
                try:
                    if not pd.isna(pd.Timestamp(v)):
                        return v
                except (ValueError, TypeError, OverflowError):
                    pass
            raise RuntimeError_(f"{column} in {where} must be a valid {typ} as an ISO string "
                                f"({fmt}); got {v!r}")
        else:
            if isinstance(v, str):
                return v
            want = "a string"
        raise RuntimeError_(f"{column} in {where} must be {want}; got {v!r}")

    def _state_key(self, el) -> str:
        """Where an editor's edit state lives in session_state: its key, else its widget id."""
        return getattr(el, "key", None) or self._widget_id(el)

    def _editor_value(self, el, pending: dict) -> dict:
        edits = pending.get(self._widget_id(el)) or self._table_edits.get(self._state_key(el))
        rows, edits = self._table_rows(el), copy.deepcopy(edits or _EMPTY_EDITS)
        return {"rows": rows, "edits": edits,
                "table": self._edited_table(rows, edits, self._columns(el))}

    @staticmethod
    def _columns(el) -> list:
        return [str(c) for c in getattr(getattr(el, "value", None), "columns", [])]

    @staticmethod
    def _edited_table(rows: list, edits: Optional[dict], columns: list) -> list:
        """The grid as a browser shows it (#242): the app's rows with ``edits`` applied, deleted
        rows dropped and added rows appended, in the same record form as ``rows``. Row numbers in
        ``edits`` are positions in ``rows``, whether or not other rows were deleted. This is the
        editor's own state, not the frame the app gets back (no index, no dtype conversion)."""
        edits = edits or _EMPTY_EDITS
        edited = {int(r): c for r, c in (edits.get("edited_rows") or {}).items()}
        deleted = {int(r) for r in edits.get("deleted_rows") or []}
        table = [{**row, **edited.get(i, {})} for i, row in enumerate(rows) if i not in deleted]
        # An added row shows every column; a cell left out is empty.
        table += [{c: row.get(c) for c in columns} for row in edits.get("added_rows") or []]
        return table

    @staticmethod
    def _widget_id(el) -> Optional[str]:
        """The widget's own protobuf id — stable across accessor reads, unlike Python identity."""
        return getattr(getattr(el, "proto", None), "id", None)

    def _button_group_kinds(self) -> dict:
        """widget id -> real kind, for the elements whose ``.type`` is the shared `button_group`."""
        mapping: dict = {}
        for kind in BUTTON_GROUP_KINDS:
            for el in getattr(self.at, kind, []) or []:
                wid = self._widget_id(el)
                if wid is not None:
                    mapping[wid] = kind
        return mapping

    @classmethod
    def _feedback_max(cls, el) -> Optional[int]:
        """Highest valid index for an st.feedback widget (thumbs -> 1, faces/stars -> 4).

        An unrecognized style yields None, so no bound is advertised or enforced rather than a
        wrong one — better to let a value through than to reject a valid rating."""
        proto = getattr(el, "proto", None)
        if proto is None:
            return None
        try:
            field = proto.DESCRIPTOR.fields_by_name["type"]
            name = field.enum_type.values_by_number[getattr(proto, "type", 0)].name
        except Exception:
            return None
        count = _FEEDBACK_OPTION_COUNTS.get(name)
        return count - 1 if count else None

    @staticmethod
    def _data_type(el) -> Optional[str]:
        """A number_input/slider's declared data type, by enum NAME ("INT", "FLOAT", and for a
        slider "DATE"/"TIME"/"DATETIME"); None when the element has none.

        This is the one source of truth for "is this an integer widget". It used to be inferred
        from the *current value's* Python type, which is absent exactly when it matters: an empty
        ``value=None`` integer input has no value to inspect, so the fractional-truncation guard
        bailed and 30.5 was stored as 30 (#161). The proto carries the type regardless of value —
        and it's also what lets an integer widget advertise ``integer`` rather than ``number`` (#98)."""
        proto = getattr(el, "proto", None)
        try:
            field = proto.DESCRIPTOR.fields_by_name["data_type"]
            return field.enum_type.values_by_number[proto.data_type].name
        except Exception:
            return None

    @classmethod
    def _numeric_bound(cls, el, name: str) -> Any:
        """min/max/step as the widget's own type. AppTest reports them as floats even for an
        integer widget (``min=0.0`` on ``st.number_input('Age', 0, 120)``), so an integer widget
        advertised float bounds alongside a value it would truncate (#98)."""
        val = getattr(el, name, None)
        if cls._data_type(el) == "INT" and isinstance(val, float) and val.is_integer():
            return int(val)
        return val

    @classmethod
    def _value_bound(cls, kind: str, el, name: str) -> Any:
        value = cls._numeric_bound(el, name)
        temporal = cls._data_type(el) if kind == "slider" else None
        if value is None or temporal not in _SLIDER_TEMPORAL_TYPES:
            return value
        # Streamlit stores wall-clock microseconds since the epoch, not a timezone conversion.
        bound = datetime.datetime(1970, 1, 1) + datetime.timedelta(microseconds=value)
        if temporal == "DATE":
            return bound.date()
        if temporal == "TIME":
            return bound.time()
        return bound

    def snapshot(self) -> RuntimeSnapshot:
        self._ensure()
        output_kinds = set(OUTPUT_KINDS)
        pending = {wid: v for held in self._pending_forms.values() for wid, v in held.items()}
        widgets = [
            WidgetSnapshot(
                kind=kind,
                index=idx,
                key=getattr(el, "key", None),
                label=getattr(el, "label", None),
                # A form field shows what was typed into it even before Submit, as in a browser.
                value=(self._editor_value(el, pending) if kind == "data_editor"
                       else self._reported(kind, el, pending.get(
                           self._widget_id(el), getattr(el, "value", None)))),
                options=list(getattr(el, "options", []) or []) or None,
                accept_new_options=bool(getattr(el, "accept_new_options", False)),
                max_selections=self._limit(el, "max_selections"),
                max_chars=self._limit(el, "max_chars"),
                # A feedback widget carries no min/max of its own; its bounds are the option count
                # implied by its style, so they're derived and advertised like any other range.
                min=0 if kind == "feedback" else self._value_bound(kind, el, "min"),
                max=self._feedback_max(el) if kind == "feedback" else self._value_bound(kind, el, "max"),
                step=self._numeric_bound(el, "step"),
                data_type=self._data_type(el),
                # A browser shows a disabled widget greyed out; AppTest rejects a write to one. The
                # agent has to be told up front too, or it can only learn by failing a write (#160).
                disabled=bool(getattr(el, "disabled", False)),
                # Which submit sends this field: without it an agent driving a multi-form app has
                # to guess, and a wrong guess silently discards the held fields (#189).
                form=self._form_id(el) or None,
                columns=([str(c) for c in getattr(el.value, "columns", [])]
                         if kind == "data_editor" else None),
                dynamic=(self._editing_mode(el) == "DYNAMIC") if kind == "data_editor" else None,
                column_types=self._column_types(el) if kind == "data_editor" else None,
                column_rules=self._column_rules(el) if kind == "data_editor" else None,
                disabled_columns=self._disabled_columns(el) if kind == "data_editor" else None,
            )
            for kind, idx, el in self._iter_widgets()
        ]
        outputs: list[OutputSnapshot] = []
        crash = self._crash_element()
        for el in self._walk():
            kind = getattr(el, "type", None)
            if kind == "dataframe" and self._editing_mode(el) in _EDITABLE_MODES:
                continue  # an editor is a widget now, not an anonymous dataframe output (#128)
            if kind in output_kinds:
                text = self._output_text(kind, el)
                if text is not None:
                    outputs.append(OutputSnapshot(kind=kind, text=text))
            elif kind == "vega_lite_chart":
                # Every Streamlit chart that carries its own data arrives as one vega-lite element:
                # line/bar/area/scatter_chart, altair_chart and vega_lite_chart. For a dashboard
                # the chart is the answer, and it was dropped from every surface (#207).
                outputs.append(self._chart_output(el))
            elif kind == "plotly_chart":
                outputs.append(self._plotly_output(el))  # (#229)
            elif kind == "exception":
                if el is not crash:  # an error the app handled and chose to show (#87)
                    outputs.append(OutputSnapshot(kind="exception", text=self._error_text(el)))
            elif kind == "progress":
                proto = getattr(el, "proto", None)
                text = f"{getattr(proto, 'value', '?')}% {getattr(proto, 'text', '')}".strip()
                outputs.append(OutputSnapshot(kind="progress", text=text))
            elif not (kind is None or hasattr(el, "children") or kind in _DECORATION
                      or kind in SUPPORTED_KINDS or kind in _UNDRIVEN_INPUTS):
                # Say that something is there, in its place on the page, rather than drop it (#92).
                outputs.append(OutputSnapshot(kind="not_captured", text=self._element_name(el)))
        # st.toast is the app's answer to an action ("Saved!") and renders in the event block,
        # outside the sidebar/main tree _walk covers — so it was dropped on every surface even
        # though AppTest exposes it (#170). It floats over the page rather than sitting at a
        # position in it, so it is reported after the document-order outputs.
        for el in getattr(self.at, "toast", None) or []:
            text = self._output_text("toast", el)
            if text is not None:
                outputs.append(OutputSnapshot(kind="toast", text=text))
        return RuntimeSnapshot(
            widgets=widgets,
            outputs=outputs,
            session_state=self._session_state(),
            exception=self.app_exception(),
        )

    @classmethod
    def _error_text(cls, el) -> str:
        """An st.exception box as its heading reads: ``ValueError: message``."""
        message = str(getattr(el, "value", "") or "")
        name = str(getattr(getattr(el, "proto", None), "type", "") or "")
        return cls._truncate(": ".join(part for part in (name, message) if part))

    @classmethod
    def _element_name(cls, el) -> str:
        """What an uncaptured element is, with its caption if it's an image that has one."""
        name = _ELEMENT_NAMES.get(el.type, el.type)
        try:
            proto = el.proto
            images = getattr(proto, "imgs", None)
            if images is not None:  # the ImageList proto, or the element wrapping it
                images = getattr(images, "imgs", images)
                captions = [i.caption for i in images if i.caption]
                if captions:
                    return cls._truncate(f"{name}: {'; '.join(captions)}")
        except Exception:
            pass  # a caption is a bonus; the element itself is still reported
        return name

    @classmethod
    def _output_text(cls, kind: str, el) -> Optional[str]:
        """One output element as the line an agent reads, or None to skip it.

        A `metric` needs assembling rather than stringifying: its `value` is the bare number
        ("1234"), so rendering it like the prose kinds would drop the label and delta that give it
        meaning — a dashboard of four metrics would read as four anonymous numbers."""
        try:
            value = getattr(el, "value", None)
        except Exception:
            # AppTest raises rather than returning None for some elements' `value` (a link_button
            # whose state was never registered raises KeyError). An unreadable output is skipped,
            # never fatal to the whole snapshot.
            return None
        if value is None:
            return None
        if kind == "metric":
            label = getattr(el, "label", None)
            delta = getattr(el, "delta", None)
            text = f"{label}: {value}" if label else str(value)
            if not delta:
                return text
            verdict = cls._metric_verdict(el)
            return f"{text} ({delta}, {verdict})" if verdict else f"{text} ({delta})"
        return cls._truncate(str(value))

    # A metric delta's colour is the author's verdict on it, and it is NOT derivable from the
    # delta's sign: delta_color="inverse" paints a rising error rate red. Reading only the delta
    # made "+2%, bad" and "+8%, good" byte-identical to an agent (#174). Keyed by enum NAME, like
    # the feedback scale; GRAY (delta_color="off") is neutral and adds nothing.
    _METRIC_VERDICTS = {"GREEN": "good", "RED": "bad"}

    @classmethod
    def _metric_verdict(cls, el) -> Optional[str]:
        proto = getattr(el, "proto", None)
        try:
            field = proto.DESCRIPTOR.fields_by_name["color"]
            return cls._METRIC_VERDICTS.get(field.enum_type.values_by_number[proto.color].name)
        except Exception:
            return None

    @classmethod
    def _chart_output(cls, el) -> OutputSnapshot:
        """A vega-lite chart as a one-line summary plus the records it plots.

        AppTest has no accessor for charts, so the spec and the Arrow-encoded data are read off
        the proto. A chart whose data can't be decoded is still reported, with no `data`, so its
        presence is never silent."""
        proto = getattr(el, "proto", None)
        try:
            spec = json.loads(proto.spec or "{}")
        except Exception:
            spec = {}
        label = cls._chart_label(spec)
        try:
            records, renames = cls._chart_records(proto)
        except Exception:
            return OutputSnapshot(kind="chart", text=f"{label} (data not readable)")
        total = len(records)
        x, y, color = cls._chart_axes(spec, renames)
        text = f"{label}: {cls._chart_summary(records, x, y, color)}" if records else f"{label} (no data)"
        data, note = cls._cap_chart(records, x, color)
        if note:
            text += f" ({total} points; {note})"
        elif records:
            text += f" ({total} point{'' if total == 1 else 's'})"
        return OutputSnapshot(kind="chart", text=cls._truncate(text), data=data,
                              fields=cls._chart_fields(records, x, y, color))

    @staticmethod
    def _chart_fields(records: list, x: Optional[str], y: Optional[str],
                      color: Optional[str]) -> Optional[dict]:
        """{"x", "series", "value"}: the record key for each, or null where the chart has none
        (one series, or a measure with no column, such as an aggregate count). Only keys the
        records actually carry are named."""
        if not records:
            return None
        columns = set(records[0])

        def key(k: Optional[str]) -> Optional[str]:
            return k if k in columns else None

        value = key(y) if y not in (x, color) else None
        return {"x": key(x), "series": key(color), "value": value}

    @classmethod
    def _plotly_output(cls, el) -> OutputSnapshot:
        """An st.plotly_chart as a chart output, in the shape a native chart of several series has:
        records of {x, series, value}, one series per trace (#229).

        The figure arrives as Plotly's JSON in the proto's `spec`, so plotly itself isn't needed.
        Only x/y traces (scatter, line, bar) are read: other trace types, such as a histogram
        (whose bars are computed from raw samples), a pie or a map, are named in the text as not
        captured, so the chart is never silently missing."""
        proto = getattr(el, "proto", None)
        try:
            fig = json.loads(getattr(proto, "spec", None) or "{}")
        except Exception:
            fig = {}
        fig = fig if isinstance(fig, dict) else {}
        traces = [t for t in fig.get("data") or [] if isinstance(t, dict)]
        layout = fig.get("layout") if isinstance(fig.get("layout"), dict) else {}
        marks = list(dict.fromkeys(cls._plotly_mark(t) for t in traces))
        label = f"plotly {marks[0]} chart" if len(marks) == 1 else "plotly chart"
        title = cls._plotly_title(layout.get("title"))
        if title:
            label += f" {json.dumps(title)}"
        skipped = list(dict.fromkeys(t.get("type") or "scatter" for t in traces
                                     if (t.get("type") or "scatter") not in _PLOTLY_XY_TRACES))
        try:
            records = cls._plotly_records(traces, layout)
        except Exception:
            return OutputSnapshot(kind="chart", text=f"{label} (data not readable)")
        not_captured = f"{', '.join(skipped)} data not captured" if skipped else None
        if not records:
            return OutputSnapshot(kind="chart", text=f"{label} ({not_captured or 'no data'})")
        total = len(records)
        text = f"{label}: {cls._chart_summary(records, 'x', 'value', 'series')}"
        data, note = cls._cap_chart(records, "x", "series")
        notes = [f"{total} points; {note}" if note else f"{total} point{'' if total == 1 else 's'}"]
        if not_captured:
            notes.append(not_captured)
        text += "".join(f" ({n})" for n in notes)
        return OutputSnapshot(kind="chart", text=cls._truncate(text), data=data,
                              fields={"x": "x", "series": "series", "value": "value"})

    @staticmethod
    def _plotly_mark(trace: dict) -> str:
        """What a person would call the trace: a scatter trace drawn with lines is a line chart
        (Plotly's default mode draws lines), and other trace types go by their own name."""
        kind = trace.get("type") or "scatter"
        if kind in ("scatter", "scattergl"):
            # An area chart is a filled scatter trace, as st.area_chart reads "area chart" (#231).
            # px.area sets no `fill` but a `stackgroup`, which Plotly fills unless fill is "none".
            # fill="toself" closes the trace into a shape, which isn't an area chart.
            fill = trace.get("fill")
            if fill in _PLOTLY_AREA_FILLS or (trace.get("stackgroup") and fill in (None, "")):
                return "area"
            mode = trace.get("mode")
            return "line" if not isinstance(mode, str) or "lines" in mode else "scatter"
        return kind

    @staticmethod
    def _plotly_title(title) -> Optional[str]:
        title = title.get("text") if isinstance(title, dict) else title
        return title if isinstance(title, str) and title else None

    @classmethod
    def _plotly_records(cls, traces: list, layout: dict) -> list:
        """{x, series, value} records for each x/y trace, series-major like a native chart. A
        trace's series is its name, else (an unnamed single trace, as Plotly Express draws one)
        the y-axis title, which is the app's column name, else ``trace <n>``. A horizontal bar
        plots its categories on y, so x and y swap. A missing x is the point's position."""
        xy = [t for t in traces if (t.get("type") or "scatter") in _PLOTLY_XY_TRACES]
        records: list = []
        for i, t in enumerate(xy):
            xs, ys = _plotly_array(t.get("x")), _plotly_array(t.get("y"))
            horizontal = t.get("orientation") == "h"
            if horizontal:
                xs, ys = ys, xs
                axis = layout.get("xaxis")
            else:
                axis = layout.get("yaxis")
            if ys is None:
                continue
            if xs is None:
                xs = list(range(len(ys)))
            name = t.get("name") if isinstance(t.get("name"), str) else None
            if not name and len(xy) == 1:
                name = cls._plotly_title(axis.get("title")) if isinstance(axis, dict) else None
            series = name or f"trace {i}"
            records += [{"x": _json_safe(x), "series": series, "value": _json_safe(y)}
                        for x, y in zip(xs, ys)]
        return records

    @staticmethod
    def _chart_axes(spec: dict, renames: dict) -> tuple[Optional[str], Optional[str], Optional[str]]:
        """The record fields on the chart's x-axis, its measured axis and its colour channel, from
        the spec's encoding. The measured field is what the chart plots: a frame can carry columns
        the chart never draws, so subtracting x and colour from its columns over-reported (#216).

        The x column is named by the app, not by us: an unnamed index becomes `x`, but a named
        index (`month`) or an explicit `x="t"` keeps its own name. Assuming `x` misread both (#211).
        A native line chart is a layer, so the first node with an encoding is used.

        `horizontal=True` draws the same chart sideways by swapping the x and y channels, so the
        app's x column sits on `y` and the measured values on `x`. Taking `x` as-is read the
        values as the axis (#215). When `x` is quantitative and `y` isn't, `y` is the axis."""
        for node in (spec, *(spec.get("layer") or [])):
            encoding = node.get("encoding") if isinstance(node, dict) else None
            if not isinstance(encoding, dict):
                continue

            def field(channel: str) -> Optional[str]:
                f = encoding.get(channel)
                f = f.get("field") if isinstance(f, dict) else None
                return renames.get(f, f) if isinstance(f, str) else None

            def kind(channel: str) -> Optional[str]:
                f = encoding.get(channel)
                return f.get("type") if isinstance(f, dict) else None

            axis, measure = "x", "y"
            if kind("x") == "quantitative" and kind("y") not in (None, "quantitative"):
                axis, measure = "y", "x"
            return field(axis), field(measure), field("color")
        return None, None, None

    @staticmethod
    def _cap_chart(records: list, x: Optional[str], color: Optional[str]) -> tuple[list, Optional[str]]:
        """The records to return under MAX_CHART_POINTS, and how the cut was made (None if none).

        A native chart of several series is melted series-major: every point of the first series,
        then the second, and so on. A flat slice of that kept the leading series whole and cut the
        last one short or dropped it, while the summary still listed it (#209). It is cut along the
        x-axis instead, so what comes back is a smaller chart with every series present."""
        if len(records) <= MAX_CHART_POINTS:
            return records, None
        if records and x in records[0] and color in records[0]:
            xs = list(dict.fromkeys(_hashable(r.get(x)) for r in records))
            n_series = len(dict.fromkeys(_hashable(r.get(color)) for r in records))
            keep = max(1, MAX_CHART_POINTS // max(1, n_series))
            if keep < len(xs):
                kept = set(xs[:keep])
                data = [r for r in records if _hashable(r.get(x)) in kept]
                return data, (f"data has the first {keep} of {len(xs)} x-values, "
                              f"for all {n_series} series")
        return records[:MAX_CHART_POINTS], f"the first {MAX_CHART_POINTS} are in data"

    @staticmethod
    def _chart_records(proto) -> tuple[list, dict]:
        """The chart's rows as JSON-safe records, and the renames applied to its generated
        columns. Streamlit sends inline data either as the chart's `data` or as named `datasets`;
        both are Arrow IPC streams."""
        import pyarrow as pa

        streams = [proto.data.data] if proto.data.data else []
        streams += [ds.data.data for ds in proto.datasets]
        records: list = []
        renames: dict = {}
        for raw in streams:
            frame = pa.ipc.open_stream(io.BytesIO(raw)).read_all().to_pandas()
            frame_renames = _chart_renames(list(frame.columns))
            renames.update(frame_renames)
            frame = frame.rename(columns=frame_renames)
            # to_json makes timestamps ISO strings and NaN null, as a JSON client needs them.
            records += json.loads(frame.to_json(orient="records", date_format="iso"))
        return records, renames

    @staticmethod
    def _chart_label(spec: dict) -> str:
        """'line chart', 'bar chart "Revenue"', … from the spec's mark and title. A native line
        chart is a layer (the line plus hover points), so the first layer with a mark names it."""
        mark = None
        for node in (spec, *(spec.get("layer") or [])):
            m = node.get("mark") if isinstance(node, dict) else None
            m = m.get("type") if isinstance(m, dict) else m
            if isinstance(m, str):
                mark = m
                break
        label = f"{_CHART_MARKS.get(mark, mark)} chart" if mark else "chart"
        title = spec.get("title")
        title = title.get("text") if isinstance(title, dict) else title
        if isinstance(title, list):
            title = " ".join(str(t) for t in title)
        return f"{label} {json.dumps(title)}" if title else label

    @staticmethod
    def _chart_summary(records: list, x: Optional[str], y: Optional[str], color: Optional[str]) -> str:
        """What the chart plots, in a few words: 'revenue, cost over Jan, Feb, Mar' for a native
        chart of several series, 'sales by region (east, west) over Mon, Tue' for an explicit
        colour, 'temp over …' for one series. Without a known x-axis, the columns it plots."""

        def few(values: list) -> str:
            seen = list(dict.fromkeys(str(v) for v in values))
            head = ", ".join(seen[:6])
            return head + (f", … ({len(seen)} in all)" if len(seen) > 6 else "")

        columns = list(records[0])
        if x not in columns:
            return ", ".join(columns)
        xs = few([r.get(x) for r in records])
        # The encoded measure when the chart names one; otherwise (a y with no field, such as an
        # aggregate count) every column that isn't the axis or the colour.
        if y in columns and y not in (x, color):
            plotted = y
        else:
            plotted = ", ".join(c for c in columns if c not in (x, color))
        if color in columns:
            groups = few([r.get(color) for r in records])
            if color == "series":  # Streamlit melted the app's columns: each one is a series
                return f"{groups} over {xs}"
            return f"{plotted} by {color} ({groups}) over {xs}"
        return f"{plotted} over {xs}" if plotted else xs

    @staticmethod
    def _truncate(text: str) -> str:
        if len(text) <= MAX_OUTPUT_CHARS:
            return text
        return text[:MAX_OUTPUT_CHARS] + f"… [truncated, {len(text)} chars total]"

    def _session_state(self) -> dict:
        ss = self.at.session_state
        try:
            state = dict(ss.filtered_state)
        except AttributeError:
            try:  # Iterating ss yields positions, not keys.
                state = {k: ss[k] for k in ss.keys()}
            except Exception:
                return {}

        # Streamlit includes implicit form submit button keys even in filtered_state.
        return {
            k: v for k, v in state.items()
            if not (isinstance(k, str) and k.startswith("FormSubmitter:"))
            and k != LIVE_VERSION_KEY
        }

    def _last_element(self):
        """The last element the script rendered, or None."""
        last = None
        for el in self._walk():
            # The roots themselves are yielded before their children, so they never stand as the
            # final element — skipping them keeps an empty sidebar from masking a real crash.
            if getattr(el, "type", None) not in _ROOT_BLOCKS:
                last = el
        return last

    def _crash_element(self):
        """The exception element app_exception() reports as the crash, if there is one."""
        last = self._last_element() if self._compile_error is None else None
        return last if getattr(last, "type", None) == "exception" else None

    def app_exception(self) -> Optional[str]:
        """The app's *uncaught* exception, if it crashed — not every exception it displays.

        Streamlit renders a deliberate ``st.exception(e)`` and an uncaught crash as the SAME
        element kind, and its testing API exposes no flag separating them: there is no
        SCRIPT_STOPPED_WITH_EXCEPTION event (an uncaught runtime error still reports
        SCRIPT_STOPPED_WITH_SUCCESS — only *compile* errors get their own event), and
        ``stack_trace`` doesn't discriminate either, since ``st.exception(e)`` on a *caught*
        exception carries a real traceback identical in shape to a crash's. So reading every
        exception element reported an app that merely handled an error as having crashed, and
        ``--strict`` failed CI for a healthy app (#69).

        The one sound signal is position: an uncaught exception HALTS the script, so nothing can
        render after it. Anything following an exception element therefore proves the script kept
        running and that exception was deliberate. This holds even for awkward placements — a crash
        inside ``with st.sidebar:`` or inside an expander still renders its exception element last.

        The converse does not hold: a deliberate ``st.exception(e)`` as the app's final statement
        is genuinely indistinguishable from a crash, and that case keeps reporting. Missing a real
        crash would break the guarantee #27/#58/#64 exist to give, where over-reporting is only
        noisy — so the ambiguity is resolved toward reporting, deliberately.
        """
        if self._compile_error is not None:
            return self._compile_error
        exc = getattr(self.at, "exception", None)
        if not exc:
            return None
        last = self._last_element()
        if last is not None and getattr(last, "type", None) != "exception":
            return None  # the script ran past every exception it rendered — all deliberate
        if last is not None:
            return str(getattr(last, "value", last))
        try:  # nothing rendered at all; report whatever the run surfaced
            return "; ".join(str(getattr(e, "value", e)) for e in exc)
        except TypeError:
            return str(exc)

    # ----------------------------------------------------------------- act
    def set_widget(self, identifier: str, value: Any) -> None:
        kind, el = self._find(identifier)
        if kind == "button":
            raise RuntimeError_(f"{identifier!r} is a button; use click()")
        if kind == "data_editor":
            self._edit_table(identifier, el, value)
            return
        self._refuse_disabled(kind, el)
        coerced = self._coerce(kind, value, el)
        form = self._form_id(el)
        if kind in BUTTON_GROUP_KINDS and coerced is None and el.proto.required:
            held = self._pending_forms.get(form, {})
            if held.get(self._widget_id(el), el.value) is not None:
                raise RuntimeError_(
                    f"{kind} {identifier!r} cannot be set to null: a selection is required."
                )
        if form:
            if coerced is not None:  # a null on a form field is held as-is, like any other value
                self._validate_all(kind, identifier, el, coerced)
            self._hold_for_submit(form, el, self._as_labels(kind, coerced))
            return
        # Setting a widget to null means "return it to its no-value/no-selection state" — the state
        # a value=None / index=None placeholder is born in and reports as its value. It's not an
        # option/number/date to validate, so it takes one shared attempt-and-verify path across
        # every kind (#57 selectbox/radio, #60 text/number), see _clear_to_none.
        if coerced is None:
            self._clear_to_none(identifier, kind, el)
            return
        # Reject a bad value BEFORE writing it. An invalid *option* raises inside at.run()
        # and the pending bad value poisons every later call (#10); an out-of-range *number/
        # slider/date* does the opposite — AppTest silently resets it to the widget default
        # and run() does NOT raise, so it must be caught up front too (#12). A bad *color*
        # reverts the same silent way (#31), so it needs its own up-front check as well. So does
        # a wrong *arity* — a scalar sent to a two-handle range widget, or vice versa (#55) — and
        # a *fractional* value on an integer number_input, which AppTest truncates (#51).
        self._validate_all(kind, identifier, el, coerced)
        prior = getattr(el, "value", None)
        self._set(kind, el, self._as_labels(kind, coerced))
        try:
            self._run_script()
        except Exception as e:
            # Any other failed run() also leaves bad pending state. Roll back to the prior
            # value and re-run so the session stays usable, and attribute the failure to
            # THIS call rather than letting it leak into the next one.
            self._rollback(identifier, prior)
            raise RuntimeError_(
                f"setting {identifier!r} to {value!r} failed and was rolled back: {e}"
            ) from e

    def _validate_all(self, kind: str, identifier: str, el, value: Any) -> None:
        self._validate_arity(kind, identifier, el, value)
        self._validate_choice(kind, el, value)
        # The type check runs before the bounds check: True and NaN both pass `lo <= v <= hi`.
        self._validate_number(kind, identifier, el, value)
        self._validate_range(kind, el, value)
        self._validate_color(kind, value)
        self._validate_feedback(kind, identifier, el, value)
        self._validate_reachable(kind, identifier, el, value)

    @staticmethod
    def _limit(el, name: str) -> Optional[int]:
        """A proto limit such as max_chars, where 0 means the app set none."""
        return getattr(getattr(el, "proto", None), name, 0) or None

    @staticmethod
    def _refuse_disabled(kind: str, el) -> None:
        """AppTest before ~1.64 lets a disabled widget be written and clicked (#104)."""
        if getattr(getattr(el, "proto", None), "disabled", False):
            raise RuntimeError_(f"Cannot update a disabled {kind} widget. A browser user cannot "
                                "interact with a disabled widget.")

    @classmethod
    def _validate_reachable(cls, kind: str, identifier: str, el, value: Any) -> None:
        """Reject a value of the right type that no browser user could enter.

        AppTest stores these, so the app computed on an impossible state while the write reported
        success: a member picked twice (#89, #122), more members than max_selections (#80, which
        also made the app raise and drop the widget), a range with its handles crossed (#101), a
        slider between its stops (#90), text past max_chars (#97, silently cut), and seconds on a
        time_input (#113, silently dropped).

        Not here, because a browser user can type them: a number_input off its step (#281) and a
        time_input off its step (its picker takes typed times). A widget's current value always
        passes, since the app may have set it to something a user couldn't."""
        many = isinstance(value, (list, tuple))
        now = cls._reported(kind, el, getattr(el, "value", None))
        if value == now or (many and isinstance(now, (list, tuple)) and list(value) == list(now)):
            return

        def refuse(why: str) -> None:
            raise RuntimeError_(f"{_display(value)} is not a value {kind} {identifier!r} can hold: "
                                f"{why}")

        if many and (kind == "multiselect" or kind in BUTTON_GROUP_KINDS):
            members = [str(v) for v in value]
            if len(set(members)) < len(members):
                refuse("each option can be picked once")
            limit = cls._limit(el, "max_selections")
            if limit and len(members) > limit:
                refuse(f"it takes at most {limit}")
        elif many and len(value) == 2:
            low, high = value
            if kind == "select_slider":
                options = [str(o) for o in el.options]
                low, high = options.index(str(low)), options.index(str(high))
            try:
                crossed = low > high
            except TypeError:  # not comparable: leave it to AppTest, as _validate_range does
                crossed = False
            if crossed:
                refuse("a range is [low, high]")
        if kind == "slider":
            for v in (value if many else [value]):
                cls._validate_stop(el, v, refuse)
        elif kind in ("text_input", "text_area"):
            limit = cls._limit(el, "max_chars")
            if limit and len(value) > limit:
                raise RuntimeError_(f"{kind} {identifier!r} takes at most {limit} characters "
                                    f"(max_chars); got {len(value)}")
        elif kind == "time_input" and isinstance(value, datetime.time):
            if value.second or value.microsecond:
                refuse("it has no seconds; send HH:MM")

    @classmethod
    def _validate_stop(cls, el, value: Any, refuse) -> None:
        """A slider can only be dragged to ``min + n * step``, or to its max."""
        low, high = cls._value_bound("slider", el, "min"), cls._value_bound("slider", el, "max")
        step = cls._numeric_bound(el, "step")
        if low is None or not step or step <= 0:
            return

        def number(v: Any) -> Any:  # temporal sliders step in wall-clock microseconds
            if isinstance(v, datetime.time):
                v = datetime.datetime.combine(datetime.date(1970, 1, 1), v)
            elif isinstance(v, datetime.date) and not isinstance(v, datetime.datetime):
                v = datetime.datetime.combine(v, datetime.time())
            if isinstance(v, datetime.datetime):
                gap = v.replace(tzinfo=None) - datetime.datetime(1970, 1, 1)
                return gap // datetime.timedelta(microseconds=1)
            return v

        start, at = number(low), number(value)
        stops = (at - start) / step
        if high is not None and at == number(high):
            return
        if abs(stops - round(stops)) > 1e-6 * max(1.0, abs(stops) * 1e-3):
            size = (datetime.timedelta(microseconds=step) if start is not low else step)
            refuse(f"it moves in steps of {size} from {_display(low)}")

    @staticmethod
    def _form_id(el) -> str:
        """The st.form an element belongs to ('' outside any form)."""
        return getattr(getattr(el, "proto", None), "form_id", "") or ""

    def _hold_for_submit(self, form: str, el, value: Any) -> None:
        """Hold a write to an st.form field until that form's submit button is clicked.

        In a browser, typing into a form field changes nothing until Submit: no rerun, no
        session_state update. Then Submit sends every field and the click together, in one rerun.
        set_widget used to write the field and rerun right away, which AppTest handles in two
        version-dependent ways, both wrong. Up to ~1.63 the field committed without a submit
        (#130), a state no browser user can produce. From ~1.64 the non-submit rerun DISCARDED the
        pending value, so Submit sent the defaults while every set had reported success (#151).

        Holding the value here and applying it in the submit's own rerun (see click) is the browser
        model, and it doesn't depend on which way AppTest treats an intervening rerun. A held value
        also survives other interactions before Submit (a widget outside the form, another
        button), the same way a browser keeps unsubmitted text in a form."""
        self._pending_forms.setdefault(form, {})[self._widget_id(el)] = value

    def _clear_to_none(self, identifier: str, kind: str, el) -> None:
        """Set any widget to null — its no-value/no-selection state. A widget built with
        ``value=None`` / ``index=None`` (a text/number/date/time placeholder, or a 'please select…'
        selectbox/radio) is born holding null and reports it as its value, so an agent must be able
        to send null straight back (#57/#60). This is the one write that can't be pre-validated:
        AppTest exposes no 'is nullable' flag, and a placeholder that currently holds a value looks
        identical to a regular widget. It doesn't need to be — null is never a value-corrupting
        write to attempt. A widget that supports null accepts it and reads back null; one that
        doesn't (a regular selectbox, a plain text field) silently keeps its value or resets to its
        default, never raising. So we set null and VERIFY it took: if the value didn't become null,
        roll the prior value back and reject, keeping the set atomic and never reporting a non-clear
        as success — the same guarantee the up-front checks (#12/#31/#55) give value-corrupting
        writes, reached here by detection since there's nothing harmful to prevent."""
        prior = getattr(el, "value", None)
        if prior is None:
            return  # already null — an agent echoing back the reported value; nothing to change
        self._set(kind, el, None)
        try:
            self._run_script(clear_groups=[el] if kind in BUTTON_GROUP_KINDS else [])
        except Exception as e:
            self._rollback(identifier, prior)
            raise RuntimeError_(
                f"clearing {identifier!r} to null failed and was rolled back: {e}"
            ) from e
        _, after = self._find(identifier)
        if getattr(after, "value", None) is not None:
            # Not nullable: the widget didn't clear (it kept its value, or reset to the default).
            # Restore the prior value so the failed set leaves state untouched, then reject.
            self._rollback(identifier, prior)
            options = list(getattr(el, "options", []) or [])
            hint = f" Choose one of {options}." if options else ""
            if kind in BUTTON_GROUP_KINDS:
                raise RuntimeError_(
                    f"{kind} {identifier!r} cannot be set to null: a selection remained "
                    f"after the app reran.{hint}"
                )
            raise RuntimeError_(
                f"{kind} {identifier!r} cannot be set to null: it has no no-value state (it was not "
                f"created with value=None / index=None).{hint}"
            )

    _EDIT_OPS = ("edit", "add", "delete")

    def _edit_table(self, identifier: str, el, value: Any) -> None:
        """Apply ``{"edit": {row: {col: v}}, "add": [{col: v}], "delete": [row]}`` to a data_editor
        (#204), or reset it to the app's data with null.

        AppTest has no set_value for the editor; its documented route is the edit state Streamlit
        itself uses ({edited_rows, added_rows, deleted_rows} in session_state), which the app then
        applies. Row numbers are positions in the app's ORIGINAL data, as in that protocol; row
        ``n + i`` edits the i-th added row. Edits accumulate, like a browser user's. Everything is
        validated before anything is written, so a bad op leaves the table as it was."""
        import json
        if isinstance(value, str):  # the CLI hands over the raw --set text
            try:
                value = json.loads(value)
            except ValueError:
                pass
        if value is not None and bool(getattr(getattr(el, "proto", None), "disabled", False)):
            # AppTest's own guard never runs here: edits go through session_state (#223).
            raise RuntimeError_("Cannot update a disabled data_editor widget. A browser user "
                                "cannot interact with a disabled widget.")
        n_rows = len(self._table_rows(el))
        columns = self._columns(el)
        dynamic = self._editing_mode(el) == "DYNAMIC"
        state_key, form = self._state_key(el), self._form_id(el)
        held = self._pending_forms.get(form, {}).get(self._widget_id(el)) if form else None
        base = copy.deepcopy(held or self._table_edits.get(state_key) or _EMPTY_EDITS)
        if isinstance(value, dict) and value and set(value) <= {"rows", "edits", "table"}:
            # The editor's own reported value, sent back (#227): it replaces the edit state.
            value, base = self._state_as_ops(identifier, el, value), copy.deepcopy(_EMPTY_EDITS)
        if value is None:
            merged = copy.deepcopy(_EMPTY_EDITS)
        else:
            merged = self._merge_edits(identifier, value, base, n_rows, columns, dynamic,
                                       self._write_types(el), self._column_rules(el),
                                       self._disabled_columns(el))
        if form:  # held until the form's submit, like any other form field
            self._hold_for_submit(form, el, merged)
            return
        prior = self._table_edits.get(state_key)
        self._table_edits[state_key] = merged
        try:
            self._run_script()
        except Exception as e:
            self._table_edits[state_key] = prior or copy.deepcopy(_EMPTY_EDITS)
            try:
                self._run_script()
            except Exception:
                pass
            raise RuntimeError_(f"editing {identifier!r} failed and was rolled back: {e}") from e

    def _state_as_ops(self, identifier: str, el, value: dict) -> Optional[dict]:
        """The value an editor reports, ``{"rows": ..., "edits": {edited_rows, added_rows,
        deleted_rows}, "table": ...}``, as the ops that rebuild that edit state from scratch, so it
        goes through every check a patch does. ``rows`` is the app's data: it's optional, and if
        it's sent it must be unchanged, since the data can only be changed through ``edits``.
        ``table`` is derived from the two, so it's optional too, and if it's sent it must match
        the edits; a change made only to ``table`` is refused rather than silently dropped. Empty
        edits mean a reset."""
        import json
        norm = lambda v: json.dumps(v, sort_keys=True, default=str)  # noqa: E731
        if "rows" in value:
            if norm(value["rows"]) != norm(self._table_rows(el)):
                raise RuntimeError_(f'"rows" of {identifier!r} is the app\'s data and can\'t be '
                                    'changed; send the changes as "edits" (or use "edit"/"add"/'
                                    '"delete")')
        edits = value.get("edits", _EMPTY_EDITS)  # just the app's rows: no edits
        if edits is None:
            return None
        keys = set(_EMPTY_EDITS)
        if not isinstance(edits, dict) or set(edits) - keys:
            raise RuntimeError_(f'"edits" of {identifier!r} must be an object with '
                                f'{sorted(keys)}, as the editor reports it')
        edited = edits.get("edited_rows") or {}
        added = edits.get("added_rows") or []
        deleted = edits.get("deleted_rows") or []
        if not (isinstance(edited, dict) and isinstance(added, list)
                and isinstance(deleted, list)):
            raise RuntimeError_(f'"edits" of {identifier!r} must have an object edited_rows and '
                                'list added_rows and deleted_rows')
        both = sorted({str(r) for r in edited} & {str(r) for r in deleted})
        if both:
            raise RuntimeError_(f"row(s) {both} of {identifier!r} are both edited and deleted")
        if "table" in value:
            try:
                expected = self._edited_table(self._table_rows(el), edits, self._columns(el))
            except (TypeError, ValueError, AttributeError):
                expected = value["table"]  # malformed edits: the row checks below say why
            if norm(value["table"]) != norm(expected):
                raise RuntimeError_(f"\"table\" of {identifier!r} is read-only: it's the rows "
                                    "with the edits applied. Send the changes as \"edits\" (or "
                                    "use \"edit\"/\"add\"/\"delete\")")
        ops = {op: v for op, v in (("edit", edited), ("add", added), ("delete", deleted)) if v}
        return ops or None

    def _merge_edits(self, identifier, value, base, n_rows, columns, dynamic,
                     types=None, rules=None, disabled=None) -> dict:
        types, rules, disabled = types or {}, rules or {}, disabled or []
        usage = (f'data_editor {identifier!r} takes {{"edit": {{row: {{column: value}}}}, '
                 f'"add": [{{column: value}}], "delete": [row]}}, its own value '
                 f'{{"rows": ..., "edits": ...}} as read, or null to reset')
        if not isinstance(value, dict) or not value or set(value) - set(self._EDIT_OPS):
            raise RuntimeError_(usage)
        n_total = n_rows + len(base["added_rows"])

        def row_of(r) -> int:
            if isinstance(r, bool):
                raise RuntimeError_(f"{r!r} is not a row number; {usage}")
            try:
                i = int(r)
            except (TypeError, ValueError):
                raise RuntimeError_(f"{r!r} is not a row number; {usage}") from None
            if str(i) != str(r).strip():
                raise RuntimeError_(f"{r!r} is not a row number; {usage}")
            if not 0 <= i < n_total:
                raise RuntimeError_(f"row {i} is out of range for {identifier!r}: "
                                    f"it has rows 0-{n_total - 1}")
            return i

        def cells(d, where) -> dict:
            if not isinstance(d, dict):
                raise RuntimeError_(f"{where} must be an object of column: value; {usage}")
            unknown = [c for c in d if c not in columns]
            if unknown:
                raise RuntimeError_(f"unknown column(s) {unknown} in {where}; "
                                    f"{identifier!r} has columns {columns}")
            # A browser shows a disabled column read-only, in added rows too: it stays empty.
            locked = [c for c in d if c in disabled and (where.startswith("edit")
                                                          or d[c] is not None)]
            if locked:
                raise RuntimeError_(f"column(s) {locked} of {identifier!r} are disabled and can't "
                                    f"be edited ({where})")
            # An empty disabled cell is left out, so the state stays within the write schema.
            return {c: self._cell_value(c, types.get(c), v, where, rules.get(c))
                    for c, v in d.items() if c not in disabled}

        edit, add, delete = (value.get(op) for op in self._EDIT_OPS)
        if edit is not None and not isinstance(edit, dict):
            raise RuntimeError_(usage)
        if add is not None and not isinstance(add, list):
            raise RuntimeError_(usage)
        if delete is not None and not isinstance(delete, list):
            raise RuntimeError_(usage)
        if (add or delete) and not dynamic:
            raise RuntimeError_(f"{identifier!r} has a fixed set of rows (the app did not pass "
                                'num_rows="dynamic"), so rows can\'t be added or deleted')
        merged = copy.deepcopy(base)
        for r, changes in (edit or {}).items():
            i = row_of(r)
            changes = cells(changes, f"edit of row {r}")
            if i < n_rows:
                if i in merged["deleted_rows"]:
                    raise RuntimeError_(f"row {i} of {identifier!r} was deleted")
                merged["edited_rows"].setdefault(i, {}).update(changes)
            else:
                merged["added_rows"][i - n_rows].update(changes)
        for j, row in enumerate(add or []):
            merged["added_rows"].append(cells(row, f"added row {j}"))
        for r in delete or []:
            i = row_of(r)
            if i >= n_rows:
                raise RuntimeError_(f"row {i} of {identifier!r} is an added row; only the app's "
                                    "own rows can be deleted (reset with null to drop added rows)")
            if i not in merged["deleted_rows"]:
                merged["deleted_rows"].append(i)
                merged["edited_rows"].pop(i, None)
        merged["deleted_rows"].sort()
        return merged

    def click(self, identifier: str) -> None:
        kind, el = self._find(identifier)
        if kind != "button":
            raise RuntimeError_(f"{identifier!r} is not a button")
        self._refuse_disabled(kind, el)
        form = self._form_id(el)
        held = self._pending_forms.pop(form, {}) if form else {}
        clear_groups = []
        if held:
            # A submit sends its form's held field values in the SAME rerun as the click (see
            # _hold_for_submit). The fields are found by widget id, which is stable across reruns.
            for k, _, w in self._iter_widgets():
                wid = self._widget_id(w)
                if wid in held:
                    if k == "data_editor":
                        self._table_edits[self._state_key(w)] = held[wid]
                    else:
                        self._set(k, w, held[wid])
                        if k in BUTTON_GROUP_KINDS and held[wid] is None:
                            clear_groups.append(w)
        el.click()
        self._run_script(clear_groups=clear_groups)
        if form and self._clears_on_submit(form):
            self._clear_form(form)

    def _clears_on_submit(self, form: str) -> bool:
        """Whether ``st.form(form, clear_on_submit=True)``: read off the form's block proto."""
        stack = [n for n in (getattr(self.at, "sidebar", None), self.at.main) if n is not None]
        while stack:
            node = stack.pop()
            proto = getattr(node, "proto", None)
            try:
                if proto is not None and proto.HasField("form") and proto.form.form_id == form:
                    return bool(proto.form.clear_on_submit)
            except ValueError:  # a proto without a `form` field
                pass
            children = getattr(node, "children", None)
            if isinstance(children, dict):
                stack.extend(children.values())
        return False

    def _clear_form(self, form: str) -> None:
        """After a clear_on_submit form's submit, hold each of its fields at its default (#225).

        This is what a browser does. Streamlit's frontend sends the form's values, then fires
        `formCleared`, and each field resets to its default as a new UNSUBMITTED form value. So
        the fields read as cleared right away, session_state keeps the submitted values (the
        submit's own run already used them), and the next submit sends the defaults unless the
        fields are set again. That is exactly a held value (see _hold_for_submit). AppTest has no
        frontend, so without this the fields kept the submitted values forever. A field whose
        default can't be read is left as it is, which was the behavior before."""
        held = self._pending_forms.setdefault(form, {})
        for kind, _, w in self._iter_widgets():
            if kind == "button" or self._form_id(w) != form:
                continue
            wid = self._widget_id(w)
            if kind == "data_editor":
                held[wid] = copy.deepcopy(_EMPTY_EDITS)
                continue
            default = self._widget_default(wid)
            if default is not _NO_DEFAULT:
                held[wid] = default

    def _widget_default(self, wid: str) -> Any:
        """A widget's default value, as Streamlit itself computes it: the widget's registered
        deserializer applied to "no value from the frontend". session_state is wrapped once by
        AppTest 1.58 and twice by 1.67, so unwrap `_state` until the widget registry is found."""
        state = getattr(self.at, "session_state", None)
        for _ in range(4):
            try:
                registry = object.__getattribute__(state, "_new_widget_state")
            except AttributeError:
                try:
                    state = object.__getattribute__(state, "_state")
                except AttributeError:
                    return _NO_DEFAULT
                continue
            try:
                return registry.widget_metadata[wid].deserializer(None)
            except Exception:
                return _NO_DEFAULT
        return _NO_DEFAULT

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _validate_arity(kind: str, identifier: str, el, value: Any) -> None:
        """Reject a value whose ARITY doesn't match the widget, before it is written to AppTest.

        A slider/select_slider/date_input built with a tuple ``value=`` is a two-handle *range*
        widget holding a list; the single-handle form of each holds a scalar. AppTest normalizes an
        arity mismatch away without raising — a scalar sent to a range slider/select_slider reverts
        to the prior value, a list sent to a single one is dropped, and a scalar sent to a date
        range degrades it to a one-element range — so the rollback net never fires and the write
        silently vanishes (or half-lands) while set_widget reports success (#55). That is the arity
        sibling of the value-mismatch silent reverts closed in #12/#31/#33, and it has to be caught
        the same way: up front. Checked in both directions, since both revert silently."""
        if kind in BUTTON_GROUP_KINDS:
            # A pills/segmented_control is single- or multi-select, and its VALUE SHAPE is the
            # signal (the same signal a range widget gives): multi holds a list — [] when nothing
            # is chosen — where single holds a bare option or None. AppTest normalizes a mismatch
            # away silently, exactly like the range case: a list sent to a single-select reverts
            # with no exception, so set_widget would report success on a write that never landed.
            # (The mirror direction, a bare option sent to a multi-select, is a legitimate "select
            # just this one" and is wrapped in _coerce instead — the multiselect convention.)
            if not isinstance(getattr(el, "value", None), list) and isinstance(value, (list, tuple)):
                raise RuntimeError_(
                    f"{identifier!r} is a single-select {kind} (currently "
                    f"{_display(getattr(el, 'value', None))}), but {_display(value)} is a list — "
                    f"send one option, or rebuild the widget with selection_mode='multi'"
                )
            return
        if kind not in ("slider", "select_slider", "date_input"):
            return
        current = getattr(el, "value", None)
        is_range = isinstance(current, (list, tuple))
        given_list = isinstance(value, (list, tuple))
        if is_range and not given_list:
            raise RuntimeError_(
                f"{identifier!r} is a two-handle range {kind}: its value is a list "
                f"(currently {_display(current)}), but {_display(value)} is a single value — send "
                f"both handles as a 2-element list, e.g. [low, high]"
            )
        if given_list and not is_range:
            raise RuntimeError_(
                f"{identifier!r} is a single-value {kind} (currently {_display(current)}), but "
                f"{_display(value)} is a list — send one value, not a range"
            )
        if not is_range:
            return
        # A slider/select_slider range has exactly two handles. A date range is Streamlit's own
        # partial-selection model (it legitimately holds 0, 1, or 2 dates), so only an over-long
        # list is wrong there — a caller passing one date explicitly asked for a half-open range.
        n = len(value)
        if kind in ("slider", "select_slider") and n != 2:
            raise RuntimeError_(
                f"{identifier!r} is a two-handle range {kind}; expected 2 values, got {n}: "
                f"{_display(value)}"
            )
        if kind == "date_input" and n > 2:
            raise RuntimeError_(
                f"{identifier!r} is a date range; expected at most 2 dates, got {n}"
            )

    @staticmethod
    def _validate_choice(kind: str, el, value: Any) -> None:
        """Reject unsupported choices before writing to AppTest. Only a multiselect
        with accept_new_options can take new strings through AppTest.

        Membership is compared on the *string form* of both sides. AppTest stringifies a widget's
        options (Streamlit formats them with ``str`` for the accessor) but reports its value in the
        real type, so a widget built from non-string options — ``st.selectbox("Pick", [1, 2, 3])``,
        a very common pattern — advertises ``options ['1','2','3']`` while reading back ``value 1``.
        A literal ``value not in options`` check then rejected the natural typed value the tool had
        just advertised, breaking the list_widgets -> set_widget round-trip for that whole class of
        widget (#51). AppTest resolves either form to the real option (``set_value(2)`` and
        ``set_value("2")`` both land on the int ``2``), so both are accepted here."""
        options = list(getattr(el, "options", []) or [])
        accepts_new = kind in ("multiselect", "selectbox") and getattr(el, "accept_new_options", False)
        if kind not in CHOICE_KINDS or (not options and not accepts_new):
            return
        offered = {str(o) for o in options}
        # multiselect carries a list of values; select_slider a single value OR a (lo, hi) range;
        # selectbox/radio a single value. Check every member against the seeds — the range form
        # used to be skipped, so a bad handle silently reverted while reporting success (#33). A
        # pills/segmented_control is whichever shape its selection_mode makes it, so it follows the
        # value: a bad option reverts silently on a single-select, and is silently DROPPED from a
        # multi-select (['y','NOPE'] lands as ['y']) — a partial write reported as a success.
        many = kind in ("select_slider", "multiselect") or (
            kind in BUTTON_GROUP_KINDS and isinstance(value, (list, tuple))
        )
        values = list(value) if many and isinstance(value, (list, tuple)) else [value]
        invalid = [v for v in values if str(v) not in offered]
        if not invalid:
            return
        if accepts_new:
            if kind == "selectbox":
                raise RuntimeError_(
                    f"This selectbox accepts new options in the browser, but AppTest can only "
                    f"select existing options: {options}"
                )
            if not all(isinstance(v, str) for v in invalid):
                raise RuntimeError_("New multiselect options must be strings")
            return
        if not many:
            raise RuntimeError_(
                f"{value!r} is not a valid option for {kind}; choose one of {options}"
            )
        raise RuntimeError_(
            f"{invalid!r} are not valid options for {kind}; choose from {options}"
        )

    @classmethod
    def _validate_feedback(cls, kind: str, identifier: str, el, value: Any) -> None:
        """Reject an out-of-range or non-integer st.feedback rating before it is written.

        Feedback is the worst-behaved of the kinds added here: AppTest neither raises nor reverts
        an out-of-range index — it simply STORES it. A 5 on a 5-star widget (valid indices 0-4), a
        99, or a -1 all stick, so an agent's bad rating becomes the app's state with no signal at
        all. That is the silent-corruption family of #12/#31/#55 in its purest form, and the only
        defence is the same one: check up front. A non-integer is worse still — it raises inside
        the rerun and poisons the session (#10), so it has to be caught here too."""
        if kind != "feedback":
            return
        if isinstance(value, bool) or not isinstance(value, int):
            raise RuntimeError_(
                f"{value!r} is not a valid rating for the feedback widget {identifier!r}; send a "
                f"whole number (0 is the first option)"
            )
        hi = cls._feedback_max(el)
        if value < 0 or (hi is not None and value > hi):
            bound = f"0-{hi}" if hi is not None else "0 or greater"
            raise RuntimeError_(
                f"{value!r} is out of range for the feedback widget {identifier!r}; "
                f"valid ratings are {bound}"
            )

    @classmethod
    def _validate_range(cls, kind: str, el, value: Any) -> None:
        """Reject a number_input/slider/date_input value outside the widget's [min, max]
        before it is written. AppTest silently resets an out-of-range value to the default
        (run() does not raise), so the rollback net never fires — it must be caught up front.

        The bounds are read through _value_bound, the same accessor the advertised schema uses,
        and shown with _display. Reading el.min directly made the message say "maximum is 120.0"
        under a schema advertising the integer 120 (#182), and repr() showed a date bound as
        datetime.date(2026, 1, 31) rather than the ISO string a caller sends (#145)."""
        if kind not in ("number_input", "slider", "date_input"):
            return
        lo, hi = cls._value_bound(kind, el, "min"), cls._value_bound(kind, el, "max")
        if lo is None and hi is None:
            return
        for v in (value if isinstance(value, (list, tuple)) else (value,)):
            # Temporal sliders use the app's timezone but compare the wall-clock value.
            comparable = (v.replace(tzinfo=None) if kind == "slider"
                          and isinstance(v, (datetime.datetime, datetime.time)) else v)
            try:
                below = lo is not None and comparable < lo
                above = hi is not None and comparable > hi
            except TypeError:
                return  # value not comparable to the bounds — leave it to _coerce/AppTest
            if below:
                raise RuntimeError_(
                    f"{_display(v)} is out of range for {kind}: minimum is {_display(lo)}"
                )
            if above:
                raise RuntimeError_(
                    f"{_display(v)} is out of range for {kind}: maximum is {_display(hi)}"
                )

    @classmethod
    def _numeric_type(cls, kind: str, el) -> Optional[str]:
        """"INT" or "FLOAT" for a numeric number_input/slider, else None (a date/time slider, or
        any other kind). Falls back to the current value's type if the proto can't be read."""
        if kind not in ("number_input", "slider"):
            return None
        dtype = cls._data_type(el)
        if dtype in ("INT", "FLOAT"):
            return dtype
        if dtype is not None:
            return None  # a DATE/TIME/DATETIME slider — not a number
        current = getattr(el, "value", None)
        sample = current[0] if isinstance(current, (list, tuple)) and current else current
        if isinstance(sample, bool) or not isinstance(sample, (int, float)):
            return None
        return "INT" if isinstance(sample, int) else "FLOAT"

    @classmethod
    def _validate_number(cls, kind: str, identifier: str, el, value: Any) -> None:
        """Reject a value a numeric number_input/slider can't hold, before it is written. One guard
        for both kinds and every handle of a range, because each hole below was found on one kind
        and then again on the other:

        * a **boolean** — ``bool`` is an ``int`` subclass, so ``True`` slipped every check and was
          stored as ``1`` while ``"maybe"`` was rejected (#164 number_input, #169 slider);
        * a **non-finite** float — every comparison with NaN is False, so it passed the range check
          and AppTest silently reset the widget to its default, clobbering the prior value (#158);
        * a **fractional** value on an *integer* widget — AppTest truncates 30.5 -> 30 without
          raising (#51 number_input, #79 slider). Integer-ness comes from the proto's data type,
          not the current value, so an empty ``value=None`` integer input is covered too (#161).
          An integral float (30.0) is lossless, so it passes."""
        dtype = cls._numeric_type(kind, el)
        if dtype is None:
            return
        for v in (value if isinstance(value, (list, tuple)) else (value,)):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise RuntimeError_(
                    f"{_display(v)} is not a valid number for {kind} {identifier!r}; send a number"
                )
            if not math.isfinite(v):
                raise RuntimeError_(
                    f"{v!r} is not a valid value for {kind} {identifier!r}; send a finite number"
                )
            if dtype == "INT" and isinstance(v, float) and not v.is_integer():
                raise RuntimeError_(
                    f"{v!r} is not a valid value for the integer {kind} {identifier!r}; it "
                    f"would be truncated to {int(v)!r} — send a whole number"
                )

    # A color_picker accepts only a #RGB / #RRGGBB hex string. AppTest normalizes anything
    # else (a bad hex, a CSS name, a wrong-length string) back to the widget default without
    # raising — the same silent-revert path as an out-of-range number (#12) — so the rollback
    # net never fires. Catch it up front (#31). Verified against AppTest: only 3- or 6-digit
    # hex sticks; "#12345", "#gggggg", "red", "notacolor" all revert.
    _COLOR_RE = re.compile(COLOR_PATTERN)

    @classmethod
    def _validate_color(cls, kind: str, value: Any) -> None:
        if kind != "color_picker":
            return
        if not (isinstance(value, str) and cls._COLOR_RE.fullmatch(value)):
            raise RuntimeError_(
                f"{value!r} is not a valid color for color_picker; expected a hex string "
                "like '#ff0000' or '#f00'"
            )

    def _rollback(self, identifier: str, prior: Any) -> None:
        """Best-effort restore of a widget's prior value + re-run, so one failed set doesn't
        brick the session. Restore failures are swallowed — the original error still raises."""
        try:
            kind, el = self._find(identifier)
            self._set(kind, el, prior)
            self._run_script()
        except Exception:
            pass

    def _find(self, identifier: str):
        self._ensure()
        is_string = isinstance(identifier, str)
        available = []
        # An advertised identifier always means the widget it was advertised for: match each
        # widget against its OWN advertised handle (key, else label, else ``kind[index]``), via the
        # same document-order walk and the same rule snapshot() uses, so list_widgets -> set_widget
        # round-trips (#41). Before, a keyed widget was also matched by its label, so a keyed
        # text_input labelled "Search" shadowed a button advertised as "Search" (#186).
        for kind, idx, el in self._iter_widgets():
            handle = advertised_identifier(kind, idx, getattr(el, "key", None),
                                           getattr(el, "label", None))
            if is_string and handle == identifier:
                return kind, el
            available.append(handle)
        # Otherwise a key, then a label, still reaches a widget no handle was advertised for
        # under that name — the long-standing convenience of naming a keyed widget by its label.
        # Never let None match a missing key or label.
        if is_string:
            for by in ("key", "label"):
                for kind in SUPPORTED_KINDS:
                    for el in getattr(self.at, kind, []):
                        if getattr(el, by, None) == identifier:
                            return kind, el
        raise WidgetNotFound.for_identifier(identifier, available)

    @staticmethod
    def _to_date(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        try:
            return datetime.date.fromisoformat(value)
        except ValueError:
            raise RuntimeError_(
                f"{value!r} is not a valid date for date_input; use ISO format like '2026-01-31'"
            ) from None

    @staticmethod
    def _to_time(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        try:
            return datetime.time.fromisoformat(value)
        except ValueError:
            raise RuntimeError_(
                f"{value!r} is not a valid time for time_input; use 24-hour 'HH:MM' like '09:30'"
            ) from None

    @staticmethod
    def _to_slider_temporal(data_type: str, value: Any) -> Any:
        expected = _SLIDER_TEMPORAL_TYPES[data_type]
        if type(value) is expected:
            return value
        if isinstance(value, str):
            try:
                return expected.fromisoformat(value)
            except ValueError:
                pass
        raise RuntimeError_(f"{value!r} is not a valid ISO {data_type.lower()} for slider")

    @staticmethod
    def _to_number(kind: str, value: Any) -> Any:
        if not isinstance(value, str):
            return value  # a non-number is left for _validate_number to reject with a useful message
        try:
            return int(value)
        except ValueError:
            try:
                return float(value)
            except ValueError:
                raise RuntimeError_(f"{value!r} is not a valid number for {kind}") from None

    # accepted string spellings of a boolean, for checkbox/toggle set from the CLI
    _BOOL_STRINGS = {"true": True, "false": False, "1": True, "0": False,
                     "yes": True, "no": False, "on": True, "off": False}

    @classmethod
    def _to_bool(cls, kind: str, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):  # from a JSON number; 2 isn't one (#119)
            return bool(value)
        if isinstance(value, str):
            v = cls._BOOL_STRINGS.get(value.strip().lower())
            if v is not None:
                return v
        raise RuntimeError_(f"{value!r} is not a valid boolean for {kind}; use true or false")

    @classmethod
    def _coerce(cls, kind: str, value: Any, el: Any = None) -> Any:
        # A clean, actionable error on a bad value beats a raw Python ValueError leaking to the
        # CLI/MCP boundary; coercing every element of a *range* (list/tuple) keeps the value
        # typed so _validate_range can bounds-check it instead of bailing on a str<date compare
        # (the date-range sibling of the #33 select_slider gap).
        if kind == "date_input":
            if isinstance(value, (list, tuple)):
                return [cls._to_date(v) for v in value]
            return cls._to_date(value)
        if kind == "time_input":
            return cls._to_time(value)
        if kind == "slider" and (data_type := cls._data_type(el)) in _SLIDER_TEMPORAL_TYPES:
            if isinstance(value, (list, tuple)):
                return [cls._to_slider_temporal(data_type, v) for v in value]
            return cls._to_slider_temporal(data_type, value)
        if kind in BUTTON_GROUP_KINDS:
            # A multi-select holds a list; a bare option means "select just this one" — the same
            # convention multiselect uses below. Single-select is left alone, so a list sent to one
            # still reaches _validate_arity and is rejected rather than quietly wrapped.
            if isinstance(getattr(el, "value", None), list) and not isinstance(value, (list, tuple)):
                return [value]
            return value
        if kind == "feedback" and isinstance(value, str):
            try:  # a rating arrives as a string over the CLI (--set stars=3)
                return int(value)
            except ValueError:
                return value  # left for _validate_feedback to reject with a useful message
        if cls._numeric_type(kind, el) is not None:
            # A number arrives as a string over the CLI (--set vol=55). A slider used to skip this
            # and hand the raw string to AppTest, which raised inside the rerun ("could not convert
            # string to float") — caught by the rollback, but as a leaked Python error rather than
            # the clean message number_input gives. Both handles of a range are converted.
            if isinstance(value, (list, tuple)):
                return [cls._to_number(kind, v) for v in value]
            return cls._to_number(kind, value)
        if kind in ("checkbox", "toggle"):
            return cls._to_bool(kind, value)
        if kind == "multiselect" and not isinstance(value, (list, tuple)):
            # a multiselect holds a list; a bare option ("a", or the int 1 for an int-option
            # widget) means "select just this one" — wrap it rather than handing AppTest a scalar
            # it would choke on iterating
            return [value]
        if kind in ("text_input", "text_area") and isinstance(value, (dict, list, tuple)):
            # Unlike a number, this has no one text form: str() stored Python's repr of it (#292).
            raise RuntimeError_(f"{kind} takes text, got {type(value).__name__} {value!r}; to "
                                f"enter JSON, send it as a string")
        if kind in ("text_input", "text_area") and value is not None and not isinstance(value, str):
            # a JSON-typed value (True/41) bound for a text field becomes its string (#43). But
            # None is the field's own no-value sentinel (a value=None placeholder reports it), not a
            # value to stringify: str(None) -> "None" silently stored a wrong value at isError=False
            # (#60). None passes through to the shared null path (set_widget -> _clear_to_none).
            return str(value)
        return value

    @staticmethod
    def _as_labels(kind: str, value: Any) -> Any:
        """A validated choice as the label(s) it names; see _Label. Other kinds are unchanged."""
        if kind not in CHOICE_KINDS or value is None:
            return value
        if isinstance(value, (list, tuple)):
            return [_Label(v) for v in value]
        return _Label(value)

    @staticmethod
    def _reported(kind: str, el, value: Any) -> Any:
        """A choice widget's value in the same terms as its ``options``, so it can be sent back.

        AppTest reports the raw option but the options as labels. Without a format_func those match
        by string form and the typed value is kept (``2`` for "2"). With one, the raw option is
        neither a member of the options nor accepted by set_widget, so report its label (#107)."""
        if kind not in CHOICE_KINDS or value is None:
            return value
        options = list(getattr(el, "options", []) or [])

        def one(v: Any) -> Any:
            if isinstance(v, _Label):
                return v.sent
            try:
                label = str(el.format_func(v))
            except Exception:  # the app's own code, or no function recorded for this widget
                return v
            return label if label in options and label != str(v) else v

        return type(value)(one(v) for v in value) if isinstance(value, (list, tuple)) else one(value)

    def _keep_new_options(self) -> None:
        """Resend a multiselect's user-added options as they are. Every rerun resends every widget,
        and AppTest runs format_func on added options too, so an added "new" became "Week new" on
        the next unrelated interaction. A browser resends the text the user typed."""
        for el in getattr(self.at, "multiselect", None) or []:
            if not getattr(el, "accept_new_options", False):
                continue
            try:
                labels = [v if isinstance(v, _Label) else str(el.format_func(v)) for v in el.value]
            except Exception:  # the app's own code; leave the widget as it was
                continue
            if any(label not in el.options for label in labels):
                self._set("multiselect", el, [
                    _Label(label if label in el.options else v)
                    for label, v in zip(labels, el.value)])

    @staticmethod
    def _set(kind: str, el, value: Any) -> None:
        if any(isinstance(v, _Label) for v in (value if isinstance(value, list) else [value])):
            # Swap in, for this widget and this run, a formatter that leaves labels alone. The app
            # records its own again when it reruns.
            from streamlit.runtime.state.common import TESTING_KEY
            formatters = el.root.session_state[TESTING_KEY]
            own = formatters[el.id]
            formatters[el.id] = lambda v: str(v) if isinstance(v, _Label) else own(v)
        try:
            el.set_value(value)
        except AttributeError:
            if kind in ("selectbox", "radio"):
                el.select(value)
            elif kind == "multiselect":
                for v in value:
                    el.select(v)
            elif kind == "checkbox":
                el.check() if value else el.uncheck()
            else:
                raise
