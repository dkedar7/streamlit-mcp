"""Element model: normalize runtime snapshots into agent-readable, JSON-safe shapes
and generate per-widget MCP tool schemas. Also detects unsupported elements explicitly.

This layer depends only on the Runtime's snapshot dataclasses, never on AppTest directly,
so a different Runtime implementation produces the same models.
"""

from __future__ import annotations

import ast
import datetime
import os
import re
from typing import Any

from .runtime import (BUTTON_GROUP_KINDS, COLOR_PATTERN, _SLIDER_TEMPORAL_TYPES, _TEMPORAL_FORMATS, RuntimeSnapshot,
                      WidgetSnapshot, advertised_identifier)

# Widgets that take a value via set_widget vs. the action-only button.
ACTION_KINDS = ("button",)

# Streamlit input/interactive elements we do NOT drive — reported explicitly, never silently
# dropped (origin R10 / AE3; completed for the full input-widget set in #29). Kept in sync with
# Streamlit's "Input widgets" category minus the supported kinds; anything here is surfaced in
# `unsupported` so an agent/human at least learns it exists.
#
# pills / segmented_control / feedback were here until they were found to be drivable after all:
# AppTest exposes each under its own typed accessor with a working set_value, even though pills and
# segmented_control share the `button_group` protobuf name in the element tree. They are supported
# kinds now (see runtime.BUTTON_GROUP_KINDS); what remains below genuinely cannot be driven —
# file/camera/audio input need a binary upload, and
# download/link/page_link are navigation with no state to set.
#
# form_submit_button is deliberately NOT here: AppTest renders it as a `button`-typed node, so the
# runtime already surfaces it as a supported, clickable widget and clicking it genuinely submits
# the form. Listing it here too reported the same element as supported AND unsupported, with a
# "drive it another way" reason that was simply false — steering agents away from the ubiquitous
# st.form flow they can in fact drive (#53). Forms are driven by setting the fields, then clicking
# the submit button.
UNSUPPORTED_ELEMENTS = (
    "file_uploader",
    "camera_input",
    "audio_input",
    "chat_input",
    "chat_message",
    "download_button",
    "link_button",
    "page_link",
)

# Fallback for source that doesn't parse (see _unsupported_names).
_UNSUPPORTED_RE = re.compile(
    r"\bst\.(" + "|".join(re.escape(n) for n in UNSUPPORTED_ELEMENTS) + r")\s*\("
)


def serialize_value(value: Any) -> Any:
    """Make a value JSON-safe (dates -> ISO strings, tuples -> lists, dicts recursed,
    unknown objects -> str). Used for both widget values and session_state."""
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [serialize_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): serialize_value(v) for k, v in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _identifier(w: WidgetSnapshot) -> str:
    return advertised_identifier(w.kind, w.index, w.key, w.label)


def _constraints(w: WidgetSnapshot) -> dict:
    c: dict = {}
    if w.accept_new_options:
        c["accept_new_options"] = True
    if w.options is not None:
        c["options"] = list(w.options)
    if w.max_selections:
        c["max_selections"] = w.max_selections
    if w.max_chars:
        c["max_chars"] = w.max_chars
    # A select_slider's proto min/max/step/INT type count option INDICES, but set_widget takes the
    # options themselves, so they advertised bounds the write refuses (#125). Its options are its
    # whole domain.
    by_index = w.kind == "select_slider"
    for name in ("min", "max", "step"):
        val = getattr(w, name)
        if val is not None and not by_index:
            c[name] = serialize_value(val)
    if w.kind == "slider" and w.data_type in _SLIDER_TEMPORAL_TYPES:
        c["temporal"] = w.data_type.lower()
        if "step" in c:
            c["step_microseconds"] = c.pop("step")
    if w.data_type == "INT" and not by_index:
        c["integer"] = True  # the proto's declared type, not the current value's (see #161)
    if w.kind == "data_editor":
        c["columns"] = list(w.columns or [])
        c["dynamic"] = bool(w.dynamic)  # whether rows can be added/deleted
        if w.column_types:  # what each type-checked column's cells take (#218)
            c["column_types"] = dict(w.column_types)
        if w.column_rules:  # the app's column_config options / bounds, enforced on write (#220)
            c["column_rules"] = {k: dict(r) for k, r in w.column_rules.items()}
        if w.disabled_columns:  # read-only columns, rejected on write (#223)
            c["disabled_columns"] = list(w.disabled_columns)
    return c


def widget_to_model(w: WidgetSnapshot) -> dict:
    return {
        "kind": w.kind,
        "identifier": _identifier(w),
        "key": w.key,
        "label": w.label,
        "value": serialize_value(w.value),
        "constraints": _constraints(w),
        "action": w.kind in ACTION_KINDS,
        "supported": True,
        # A disabled widget rejects every write, as it does for a browser user — advertised so an
        # agent can tell "locked right now" from "my value is wrong" without spending a call (#160).
        "disabled": w.disabled,
        # The st.form a field or submit button belongs to (null outside a form). A form field's
        # write is held until the button with the same ``form`` is clicked (#189).
        "form": w.form,
    }


def widgets_to_models(snapshot: RuntimeSnapshot) -> list[dict]:
    return [widget_to_model(w) for w in snapshot.widgets]


def outputs_to_list(snapshot: RuntimeSnapshot) -> list[dict]:
    return [_output_to_dict(o) for o in snapshot.outputs]


def _output_to_dict(o) -> dict:
    # `data` appears only on outputs that carry records (a chart), so every other output keeps
    # its {"kind", "text"} shape.
    out = {"kind": o.kind, "text": o.text}
    if o.data is not None:
        out["data"] = o.data
    if getattr(o, "fields", None) is not None:
        out["fields"] = o.fields
    return out


# A slider/select_slider/date_input built with a tuple `value=` is a TWO-HANDLE RANGE widget whose
# value is a list, not a scalar; the single-handle form of each holds a scalar. The value's own
# shape is the signal, and it's a reliable one — Streamlit hands back a tuple for a range widget and
# a bare scalar for a single one (even an untouched `st.date_input(value=[])` range is `()`).
RANGE_KINDS = ("slider", "select_slider", "date_input")


def is_range_widget(model: dict) -> bool:
    return model["kind"] in RANGE_KINDS and isinstance(model.get("value"), list)


def is_multi_choice(model: dict) -> bool:
    """Whether a pills/segmented_control was built with ``selection_mode='multi'``.

    Streamlit exposes no selection_mode flag, but the value's own shape is a reliable signal — the
    same one that distinguishes a range widget: a multi-select holds a list (``[]`` when nothing is
    chosen) where a single-select holds a bare option or ``None``."""
    return model["kind"] in BUTTON_GROUP_KINDS and isinstance(model.get("value"), list)


def _recover_typed(sample: Any, text: str) -> Any:
    """Parse a stringified option back into ``sample``'s type, or None if it can't be recovered
    exactly. The ``str(recovered) == text`` round-trip check is what keeps this honest: we only ever
    advertise a typed form that stringifies back to the very option it came from, so the typed and
    string members of an enum always denote the same option. An option that doesn't survive the
    round-trip (``'two'`` among int options) is simply left in its string form."""
    kind = type(sample)
    try:
        if kind is bool:  # bool(str) is truthy for any non-empty string, so map the two forms
            return {"True": True, "False": False}.get(text)
        recovered = kind(text)
    except (TypeError, ValueError):
        return None
    return recovered if str(recovered) == text else None


def _choice_value_schema(model: dict, options: list) -> dict:
    """The value-schema for an options widget (selectbox/radio/select_slider/multiselect).

    AppTest reports a widget's options **stringified** but its value in the **real type**, so a
    widget built from non-string options — ``st.selectbox('Year', [2023, 2024, 2025])``, ubiquitous
    — advertised ``enum: ['2023','2024','2025']`` while reporting ``value: 2023``: a value that is
    neither a member of nor the type of the schema the same call advertises (#62). #51 fixed only
    the *write* path (set_widget matches on string form); the advertised model stayed
    self-inconsistent.

    The runtime cannot tell us the true option types — the widget protobuf carries options already
    stringified (``options: "2023"``), so the current value's type is the only evidence there is.
    We use it to recover the typed form of **every** option, not just the selected one: an agent
    must be able to construct *any* valid set from what's advertised, not merely echo back the
    selection it was handed. Both forms are advertised because set_widget accepts both (#51), and
    the strict ``type: "string"`` is dropped since a mixed enum has no single type.

    Known limitation: a widget with **no** current selection (``st.multiselect('Nums', [1,2,3])``,
    default empty) offers no type evidence, so its enum stays the string form. That is still
    correct and usable — the string form is always settable — just less informative, and the
    self-consistency invariant holds trivially (there is no value to contradict it)."""
    value = model.get("value")
    selected = value if isinstance(value, list) else [value]
    typed = [v for v in selected if v is not None and not isinstance(v, str)]
    if not typed:
        return {"type": "string", "enum": list(options)}
    sample = typed[0]
    recovered: list = []
    for opt in options:
        rec = _recover_typed(sample, opt)
        if rec is not None and rec not in recovered:
            recovered.append(rec)
    enum = recovered + [o for o in options if o not in recovered]
    for v in typed:  # the reported value is a member by construction, even if it didn't round-trip
        if v not in enum:
            enum.append(v)
    return {"enum": enum}


def _make_nullable(value_schema: dict) -> dict:
    """Widen a value-schema to also permit null. A widget built with ``value=None`` / ``index=None``
    (a text/number/date/time placeholder, or a 'please select…' selectbox/radio) reports
    ``value: null``, so its own schema must allow null — else the reported value contradicts the
    schema it advertises and a schema-validating agent balks at a value the tool itself emitted.
    Applied uniformly by value (not per-kind) so the fix can't re-open for the next placeholder-
    capable widget (#57 fixed only selectbox/radio; #60 hit text_input/text_area/number_input)."""
    s = dict(value_schema)
    t = s.get("type")
    if isinstance(t, str):
        s["type"] = [t, "null"]
    elif isinstance(t, list) and "null" not in t:
        s["type"] = [*t, "null"]
    if "enum" in s and None not in s["enum"]:
        s["enum"] = [*s["enum"], None]
    return s


def _cell_schema(typ: str) -> dict:
    """A data_editor cell's schema from its column type; a date/time cell is an ISO string (#250)."""
    if typ in _TEMPORAL_FORMATS:
        return {"type": ["string", "null"], "format": _TEMPORAL_FORMATS[typ]}
    return {"type": [typ, "null"]}


def tool_schema_for(model: dict) -> dict:
    """A JSON-schema-ish input schema for setting/invoking this widget."""
    kind = model["kind"]
    c = model.get("constraints", {})
    if kind in ("text_input", "text_area"):
        value = {"type": "string"}
        if "max_chars" in c:
            value["maxLength"] = c["max_chars"]
    elif kind == "slider" and "temporal" in c:
        temporal = c["temporal"]
        value = {"type": "string", "description": f"ISO {temporal} in the slider's local time"}
        if temporal == "date":
            value["format"] = "date"
    elif kind in ("number_input", "slider"):
        # An integer widget truncates a fractional value, and set_widget rejects one (#51/#79) —
        # so it must advertise "integer", or a schema-following agent constructs 30.5 by
        # construction and is refused (#98).
        value = {"type": "integer" if c.get("integer") else "number"}
        if "min" in c:
            value["minimum"] = c["min"]
        if "max" in c:
            value["maximum"] = c["max"]
    elif kind in ("selectbox", "radio", "select_slider"):
        value = _choice_value_schema(model, list(c.get("options", [])))
    elif kind == "multiselect":
        items = _choice_value_schema(model, list(c.get("options", [])))
        if c.get("accept_new_options"):
            # Keep typed seed values alongside arbitrary new strings.
            typed = [v for v in items["enum"] if not isinstance(v, str)]
            items = {"type": "string"}
            if typed:
                items = {"anyOf": [items, {"enum": typed}]}
        value = {"type": "array", "items": items, "uniqueItems": True}
        if "max_selections" in c:
            value["maxItems"] = c["max_selections"]
    elif kind in BUTTON_GROUP_KINDS:
        # Same option semantics as a selectbox/multiselect; which of the two it is depends on the
        # widget's selection_mode, and the value's shape is the signal for that (see
        # is_multi_choice) — so a single-select advertises the option itself and a multi-select
        # advertises an array of them, matching what set_widget will accept.
        value = _choice_value_schema(model, list(c.get("options", [])))
        if is_multi_choice(model):
            value = {"type": "array", "items": value, "uniqueItems": True}
    elif kind == "feedback":
        # A rating is an index into a fixed scale (thumbs 0-1, faces/stars 0-4). Advertising the
        # bound is what stops an agent sending a 5 to a 5-star widget — which AppTest stores rather
        # than rejecting.
        value = {"type": "integer", "minimum": c.get("min", 0)}
        if c.get("max") is not None:
            value["maximum"] = c["max"]
    elif kind in ("checkbox", "toggle"):
        value = {"type": "boolean"}
    elif kind == "date_input":
        value = {"type": "string", "format": "date"}
    elif kind == "time_input":
        value = {"type": "string", "format": "time"}
    elif kind == "color_picker":
        value = {"type": "string", "pattern": COLOR_PATTERN}  # what the write enforces (#102)
    elif kind == "button":
        return {"type": "object", "properties": {}, "description": "click action; no value"}
    elif kind == "data_editor":
        # Edits in Streamlit's own protocol; row numbers are positions in the app's original data.
        locked = set(c.get("disabled_columns") or [])  # read-only columns aren't writable (#223)
        cols = [k for k in c.get("columns", []) if k not in locked]
        types, rules = c.get("column_types") or {}, c.get("column_rules") or {}
        props: dict = {k: _cell_schema(t) for k, t in types.items() if k not in locked}
        for k, r in rules.items():  # column_config options / bounds (#220)
            if k in locked:
                continue
            p = props.setdefault(k, {})
            if "options" in r:
                p["enum"] = list(r["options"]) + [None]
            if "min" in r:
                p["minimum"] = r["min"]
            if "max" in r:
                p["maximum"] = r["max"]
        cell = {"type": "object", "propertyNames": {"enum": cols}, "properties": props}
        ops: dict = {"edit": {"type": "object", "additionalProperties": cell,
                              "description": "row number -> {column: new value}"}}
        if c.get("dynamic"):
            ops["add"] = {"type": "array", "items": cell, "description": "rows to append"}
            ops["delete"] = {"type": "array", "items": {"type": "integer", "minimum": 0},
                             "description": "original row numbers to delete"}
        # The value the editor reports, {rows, edits}, is accepted back as a write that replaces
        # the edits, so the reported value is valid against this schema too (#227, as #57).
        state: dict = {
            "edited_rows": {"type": "object", "additionalProperties": cell},
            "added_rows": {"type": "array", "items": cell},
            "deleted_rows": {"type": "array", "items": {"type": "integer", "minimum": 0}},
        }
        if not c.get("dynamic"):
            state["added_rows"]["maxItems"] = state["deleted_rows"]["maxItems"] = 0
        ops["rows"] = {"type": "array", "items": {"type": "object"},
                       "description": "the app's data, as read; read-only, so send it unchanged"}
        ops["table"] = {"type": "array", "items": {"type": "object"},
                        "description": "the rows as the grid shows them, edits applied, as read; "
                                       "read-only, so send it unchanged or leave it out"}
        ops["edits"] = {"type": ["object", "null"], "properties": state,
                        "additionalProperties": False,
                        "description": "the whole edit state, as read; replaces the current edits"}
        value = {"type": ["object", "null"], "properties": ops, "additionalProperties": False,
                 "description": "edit/add/delete accumulate; the value as read ({rows, edits, "
                                "table}) "
                                "replaces the edits; null resets the table to the app's data"}
        return {"type": "object", "properties": {"value": value}, "required": ["value"]}
    else:
        value = {}
    if is_range_widget(model):
        # Advertising the scalar shape for a range widget told a schema-following agent to send a
        # number/string — which AppTest then silently discarded (or, for a date range, degraded to
        # a one-element range) while set_widget reported success (#55). Advertise what the widget
        # actually holds: both handles, so a valid set can be constructed from what's advertised.
        value = {"type": "array", "items": value, "minItems": 2, "maxItems": 2}
        if kind == "date_input":  # holds 0 or 1 dates until the user picks both (#78)
            value["minItems"] = 0
    elif model.get("value") is None:
        value = _make_nullable(value)  # a value=None / index=None placeholder — see _make_nullable
    return {
        "type": "object",
        "properties": {"value": value},
        "required": ["value"],
    }


def _unsupported_names(source: str) -> list[str]:
    """Names of unsupported elements the app *calls*, found by parsing the source.

    This is the only detector for unsupported widgets — the runtime element tree can't serve as
    one, because AppTest names nodes after their protobuf type, which is lossy in exactly the wrong
    way: st.data_editor arrives as `dataframe` (indistinguishable from a plain st.dataframe output,
    which is perfectly fine), and pills/segmented_control/feedback all collapse into `button_group`.
    Deriving `unsupported` from the tree would therefore flag every st.dataframe as undrivable.

    So we read the source — but as an AST, not as text. The old regex anchored on the literal
    `st.<name>(` form, which silently dropped every unsupported widget placed through a container
    accessor — st.sidebar.file_uploader(...), col.camera_input(...), tab.data_editor(...) — i.e.
    the ubiquitous sidebar/columns idioms, breaking the "never silently dropped" guarantee exactly
    where real apps live (#52). Matching the *call node's attribute* instead catches any receiver
    (st, st.sidebar, a column, a tab, an aliased `import streamlit as sl`), and, being an AST,
    ignores occurrences in comments and strings that the text scan used to report.

    Detection stays static, so an unsupported widget behind a branch that didn't run this time is
    still reported. That over-approximates (a call under `if False:` is reported too) — the safe
    direction for a guarantee whose whole point is that a widget is never silently missing.
    """
    try:
        tree = ast.parse(source or "")
    except SyntaxError:
        # An app that doesn't parse can't run either (AppTest surfaces that as an `exception`);
        # still, fall back to the text scan rather than reporting nothing at all.
        return sorted(set(_UNSUPPORTED_RE.findall(source or "")))
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):  # st.file_uploader(), st.sidebar.file_uploader(), col.x()
            name = func.attr
        elif isinstance(func, ast.Name):  # from streamlit import file_uploader
            name = func.id
        else:
            continue
        if name in UNSUPPORTED_ELEMENTS:
            names.add(name)
    return sorted(names)


def detect_unsupported_source(source: str) -> list[dict]:
    """Report the known-unsupported elements an app calls (deterministic; see _unsupported_names)."""
    return [
        {"element": name, "supported": False,
         "reason": f"st.{name} is not supported in v1; drive it another way or extend coverage"}
        for name in _unsupported_names(source)
    ]


def other_pages(app_path: str) -> bool:
    """Whether the app has pages beyond the landing one, which is all AppTest opens (#115)."""
    pages = os.path.join(os.path.dirname(os.path.abspath(app_path)), "pages")
    try:
        with open(app_path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "navigation" for n in ast.walk(tree)):
            return True
        return any(name.endswith(".py") and name != "__init__.py" for name in os.listdir(pages))
    except (OSError, SyntaxError, ValueError):
        return False


def detect_unsupported(app_path: str) -> list[dict]:
    try:
        with open(app_path, "r", encoding="utf-8") as fh:
            return detect_unsupported_source(fh.read())
    except OSError:
        return []  # missing/unreadable app file -> no unsupported report, not a crash
