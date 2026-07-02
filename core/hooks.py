"""
core/hooks.py – Lightweight event hook system for pipeline extensibility.

Provides a singleton HookRegistry that allows registering callbacks at
named lifecycle points (render pipeline, document lifecycle, tool
execution, quality gate).

Usage:
    from core.hooks import get_hook_registry

    hooks = get_hook_registry()

    # Register a callback
    hooks.register("before_render", my_callback)

    # Register with priority (lower = runs first, default=100)
    hooks.register("after_render", my_urgent_callback, priority=10)

    # Emit an event (sync callbacks called directly, async awaited)
    await hooks.emit("before_render", spec=spec, app_type="word")

    # Sync-only emit (for use inside COM STA threads where no event loop)
    hooks.emit_sync("before_render", spec=spec, app_type="word")

    # Remove a callback
    hooks.unregister("before_render", my_callback)

Defined hook points:

  Render pipeline:
    - before_render(spec, app_type, output_path)
    - after_render(spec, app_type, output_path, result_path)
    - on_render_error(spec, app_type, output_path, error)

  Document lifecycle:
    - on_preview_created(spec, temp_path, doc_type)
    - on_preview_revised(old_spec, new_spec, diff, doc_type)
    - on_document_approved(output_path, filename, doc_type)

  Quality gate:
    - before_quality_gate(sections, doc_type)
    - after_quality_gate(sections, report, doc_type)

  Tool middleware:
    - before_tool(tool_name, kwargs)
    - after_tool(tool_name, kwargs, result)
    - on_tool_error(tool_name, kwargs, error)
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


@dataclass(order=True)
class _HookEntry:
    """A registered callback with priority ordering."""
    priority: int
    callback: Callable = field(compare=False)
    name: str = field(default="", compare=False)


class HookRegistry:
    """
    Central registry for lifecycle hooks.

    Thread-safe for registration; emission should happen on a single
    logical flow (the STA thread for render hooks, the asyncio loop
    for tool/lifecycle hooks).
    """

    def __init__(self) -> None:
        self._hooks: dict[str, list[_HookEntry]] = defaultdict(list)

    # ── Registration ──────────────────────────────────────────────────────────

    def register(
        self,
        event: str,
        callback: Callable,
        priority: int = 100,
        name: str = "",
    ) -> None:
        """
        Register *callback* to be invoked when *event* is emitted.

        Args:
            event:    Hook point name (e.g. "before_render").
            callback: Sync or async callable.  Receives **kwargs from emit().
            priority: Lower values run first.  Default 100.
            name:     Optional human-readable label for logging/debugging.
        """
        label = name or getattr(callback, "__name__", repr(callback))
        entry = _HookEntry(priority=priority, callback=callback, name=label)
        self._hooks[event].append(entry)
        self._hooks[event].sort()  # maintain priority order
        logger.debug("Hook registered: %s → %s (priority=%d)", event, label, priority)

    def unregister(self, event: str, callback: Callable) -> bool:
        """
        Remove *callback* from *event*.  Returns True if found and removed.
        """
        entries = self._hooks.get(event, [])
        for i, entry in enumerate(entries):
            if entry.callback is callback:
                entries.pop(i)
                logger.debug("Hook unregistered: %s → %s", event, entry.name)
                return True
        return False

    def clear(self, event: Optional[str] = None) -> None:
        """
        Clear all hooks for *event*, or all hooks if event is None.
        """
        if event is None:
            self._hooks.clear()
            logger.debug("All hooks cleared")
        else:
            self._hooks.pop(event, None)
            logger.debug("Hooks cleared for event: %s", event)

    # ── Emission ──────────────────────────────────────────────────────────────

    async def emit(self, event: str, **kwargs: Any) -> list[Any]:
        """
        Emit *event* asynchronously.  Calls all registered callbacks in
        priority order.  Async callbacks are awaited; sync callbacks are
        called directly.

        Returns list of return values (one per callback).
        Exceptions in callbacks are logged but do not stop other callbacks.
        """
        entries = self._hooks.get(event, [])
        if not entries:
            return []

        results: list[Any] = []
        for entry in entries:
            try:
                if asyncio.iscoroutinefunction(entry.callback):
                    result = await entry.callback(**kwargs)
                else:
                    result = entry.callback(**kwargs)
                results.append(result)
            except Exception as exc:
                logger.warning(
                    "Hook %s:%s raised %s: %s",
                    event, entry.name, type(exc).__name__, exc,
                )
                results.append(None)
        return results

    def emit_sync(self, event: str, **kwargs: Any) -> list[Any]:
        """
        Emit *event* synchronously.  Only calls sync callbacks; async
        callbacks are skipped with a warning.

        Use this inside COM STA threads where no asyncio event loop is
        available.

        Returns list of return values from sync callbacks.
        """
        entries = self._hooks.get(event, [])
        if not entries:
            return []

        results: list[Any] = []
        for entry in entries:
            if asyncio.iscoroutinefunction(entry.callback):
                logger.warning(
                    "Skipping async hook %s:%s in sync emit (no event loop on STA thread)",
                    event, entry.name,
                )
                results.append(None)
                continue
            try:
                result = entry.callback(**kwargs)
                results.append(result)
            except Exception as exc:
                logger.warning(
                    "Hook %s:%s raised %s: %s",
                    event, entry.name, type(exc).__name__, exc,
                )
                results.append(None)
        return results

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_hooks(self, event: Optional[str] = None) -> dict[str, list[str]]:
        """
        Return registered hook names, optionally filtered to one event.

        Returns:
            Dict mapping event name → list of callback labels.
        """
        if event is not None:
            entries = self._hooks.get(event, [])
            return {event: [e.name for e in entries]}
        return {
            ev: [e.name for e in entries]
            for ev, entries in self._hooks.items()
            if entries
        }

    @property
    def registered_events(self) -> list[str]:
        """Return list of events that have at least one hook registered."""
        return [ev for ev, entries in self._hooks.items() if entries]


# ── Module-level singleton ────────────────────────────────────────────────────

_registry: Optional[HookRegistry] = None


def get_hook_registry() -> HookRegistry:
    """Return the global HookRegistry singleton."""
    global _registry
    if _registry is None:
        _registry = HookRegistry()
    return _registry
