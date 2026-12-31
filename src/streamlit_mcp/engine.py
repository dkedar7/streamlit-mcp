"""The shared engine: the operations both the MCP server and the CLI call.

Putting the operations here is what makes human↔agent parity (origin R2) structural —
the CLI and the MCP tools dispatch to the same code, not two parallel implementations.
An optional ``guard`` (origin R11, built in U8) is consulted for read-only mode and the
allow-list; when absent, the engine is permissive.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from .elements import (
    detect_unsupported,
    outputs_to_list,
    serialize_value,
    tool_schema_for,
    widgets_to_models,
)
from .runtime import Runtime, WidgetNotFound


class PermissionDenied(Exception):
    """Raised when a guard blocks a write or a disallowed widget."""


def guard_semantic_tool(guard: Optional[Any], name: str, *, read_only: bool = False) -> None:
    """Read-only / allow-list gate for ``@mcp_tool`` semantic tools, so guardrails cover the
    higher-level action surface too (origin: dogfood #26). Fail closed: since we can't know
    whether a tool mutates, read-only blocks any tool its author didn't declare
    ``read_only=True`` (#268), and an allow-list blocks a tool whose name isn't listed
    (``--allow <tool-name>`` opts one back in), read-only or not."""
    if guard is None:
        return
    if not read_only and hasattr(guard, "can_write") and not guard.can_write():
        raise PermissionDenied("server is in read-only mode")
    if hasattr(guard, "is_allowed") and not guard.is_allowed(name):
        raise PermissionDenied(f"tool {name!r} is not in the allow-list")


class Engine:
    def __init__(self, runtime: Runtime, guard: Optional[Any] = None,
                 app_path: Optional[str] = None):
        self.rt = runtime
        self.guard = guard
        self.app_path = app_path

    # --------------------------------------------------------------- reads
    def list_widgets(self) -> dict:
        snap = self.rt.snapshot()
        return self._with_exception(
            {"widgets": self._visible_widgets(snap, with_schema=True)}, snap.exception)

    def get_layout(self) -> dict:
        snap = self.rt.snapshot()
        out: dict = {
            "widgets": self._visible_widgets(snap, with_schema=True),
            "outputs": outputs_to_list(snap),
            "session_state": self._visible_state(snap),
        }
        if self.app_path:
            out["unsupported"] = detect_unsupported(self.app_path)
        if snap.exception:
            out["exception"] = snap.exception
        return out

    def read_output(self) -> dict:
        snap = self.rt.snapshot()
        return {
            "outputs": outputs_to_list(snap),
            "session_state": self._visible_state(snap),
            "exception": snap.exception,
        }

    def get_state(self) -> dict:
        snap = self.rt.snapshot()
        return self._with_exception(self._visible_state(snap), snap.exception)

    @staticmethod
    def _with_exception(payload: dict, exception: Optional[str]) -> dict:
        if exception is not None and "exception" not in payload:
            return {**payload, "exception": exception}
        return payload

    # --------------------------------------------------------------- writes
    def set_widget(self, identifier: str, value: Any) -> dict:
        return self._write(self.rt.set_widget, identifier, value)

    def click(self, identifier: str) -> dict:
        return self._write(self.rt.click, identifier)

    def _write(self, action: Callable[..., None], identifier: str, *args: Any) -> dict:
        self._guard_write()
        self._guard_allowed(identifier)
        try:
            action(identifier, *args)
        except WidgetNotFound:
            if not hasattr(self.guard, "filter_widgets"):
                raise
            # A name allowed on another page can be absent here. Keep hidden widgets
            # out of both the list and the suggestion, just as in list_widgets.
            visible = [w["identifier"] for w in self._visible_widgets()]
            raise WidgetNotFound.for_identifier(identifier, visible) from None
        return self.read_output()

    # --------------------------------------------------------------- guards
    def _visible_widgets(self, snapshot=None, *, with_schema: bool = False) -> list[dict]:
        snap = snapshot if snapshot is not None else self.rt.snapshot()
        models = widgets_to_models(snap)
        if self.guard is not None and hasattr(self.guard, "filter_widgets"):
            models = self.guard.filter_widgets(models)
        if with_schema:
            # Before redaction: the schema reads the value's shape (nullable, range pair,
            # multi-select), and a withheld value must not change what a write accepts (#193).
            for m in models:
                m["schema"] = tool_schema_for(m)
        # A widget keyed by a redacted name is still listed and drivable, but its current value
        # is withheld, like the session_state entry it mirrors (#191).
        for m in models:
            if self._redacted(m.get("key")):
                del m["value"]
                m["redacted"] = True
        return models

    def _redacted(self, key) -> bool:
        return self.guard is not None and getattr(self.guard, "is_redacted", lambda k: False)(key)

    def _visible_state(self, snapshot) -> dict:
        """session_state with the values of allow-list-hidden widgets removed. Without this the
        allow-list hides a widget from ``list_widgets`` but its value still leaks through every
        session_state-bearing read (``get_state``/``read_output``/``get_layout`` and the dict a
        write returns) — the allow-list would guard the widgets surface but not the state surface.
        Only keys that belong to a NON-allow-listed *widget* are dropped; non-widget app state
        (counters, flags an app stashes in session_state) is kept, so this doesn't over-hide."""
        # --redact drops named keys outright, widget-backed or not (#191): the allow-list below
        # deliberately keeps non-widget app state, which is exactly where a login token lives.
        state = {k: v for k, v in serialize_value(snapshot.session_state).items()
                 if not self._redacted(k)}
        if self.guard is None or getattr(self.guard, "allow_list", None) is None:
            return state
        hidden: set[str] = set()
        for w in widgets_to_models(snapshot):  # unfiltered, so we can see what to hide
            key = w.get("key")
            if not key:
                continue
            allowed = self.guard.is_allowed(w["identifier"]) or (
                w["label"] and self.guard.is_allowed(w["label"])
            )
            if not allowed:
                hidden.add(key)
        return {k: v for k, v in state.items() if k not in hidden}

    def _guard_write(self) -> None:
        if self.guard is not None and not self.guard.can_write():
            raise PermissionDenied("server is in read-only mode")

    def _guard_allowed(self, identifier: str) -> None:
        if self.guard is None or self.guard.is_allowed(identifier):
            return
        # The caller may pass a key or a label; allow if the resolved widget's identifier
        # OR label is allow-listed (consistent with filter_widgets, which matches both).
        for m in widgets_to_models(self.rt.snapshot()):
            if identifier in (m["identifier"], m["label"]):
                if self.guard.is_allowed(m["identifier"]) or (
                    m["label"] and self.guard.is_allowed(m["label"])
                ):
                    return
                break
        raise PermissionDenied(f"widget {identifier!r} is not in the allow-list")
