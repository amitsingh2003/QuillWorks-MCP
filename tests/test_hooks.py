"""
tests/test_hooks.py – Tests for core/hooks.py HookRegistry.
"""

from __future__ import annotations

import asyncio

import pytest

from core.hooks import HookRegistry


@pytest.fixture
def registry():
    """Fresh HookRegistry per test."""
    return HookRegistry()


# ── Registration & emission ───────────────────────────────────────────────────

def test_sync_callback_fires(registry: HookRegistry):
    results = []
    registry.register("before_render", lambda **kw: results.append(kw))
    registry.emit_sync("before_render", app_type="word")
    assert len(results) == 1
    assert results[0]["app_type"] == "word"


@pytest.mark.asyncio
async def test_async_callback_fires(registry: HookRegistry):
    results = []

    async def cb(**kw):
        results.append(kw)

    registry.register("after_render", cb)
    await registry.emit("after_render", app_type="excel")
    assert len(results) == 1
    assert results[0]["app_type"] == "excel"


def test_priority_ordering(registry: HookRegistry):
    order = []
    registry.register("test_event", lambda **kw: order.append("B"), priority=200)
    registry.register("test_event", lambda **kw: order.append("A"), priority=10)
    registry.register("test_event", lambda **kw: order.append("C"), priority=500)
    registry.emit_sync("test_event")
    assert order == ["A", "B", "C"]


# ── Unregister & clear ────────────────────────────────────────────────────────

def test_unregister(registry: HookRegistry):
    calls = []
    cb = lambda **kw: calls.append(1)
    registry.register("evt", cb)
    assert registry.unregister("evt", cb) is True
    registry.emit_sync("evt")
    assert calls == []


def test_unregister_missing_returns_false(registry: HookRegistry):
    assert registry.unregister("evt", lambda **kw: None) is False


def test_clear_single_event(registry: HookRegistry):
    registry.register("a", lambda **kw: None)
    registry.register("b", lambda **kw: None)
    registry.clear("a")
    # "a" cleared, "b" still there
    assert registry._hooks.get("a") is None or len(registry._hooks["a"]) == 0
    assert len(registry._hooks["b"]) == 1


def test_clear_all(registry: HookRegistry):
    registry.register("a", lambda **kw: None)
    registry.register("b", lambda **kw: None)
    registry.clear()
    assert len(registry._hooks) == 0


# ── Error isolation ───────────────────────────────────────────────────────────

def test_exception_in_callback_does_not_block_others(registry: HookRegistry):
    results = []

    def bad(**kw):
        raise ValueError("boom")

    def good(**kw):
        results.append("ok")

    registry.register("evt", bad, priority=1)
    registry.register("evt", good, priority=2)
    ret = registry.emit_sync("evt")
    assert results == ["ok"]
    # bad callback returns None in results
    assert ret[0] is None
    # good callback returns None (no explicit return)
    assert ret[1] is None


# ── Edge cases ────────────────────────────────────────────────────────────────

def test_emit_with_no_listeners(registry: HookRegistry):
    results = registry.emit_sync("nonexistent_event")
    assert results == []


@pytest.mark.asyncio
async def test_async_emit_skips_sync_in_mixed(registry: HookRegistry):
    """Both sync and async callbacks work when using async emit."""
    results = []

    def sync_cb(**kw):
        results.append("sync")

    async def async_cb(**kw):
        results.append("async")

    registry.register("mixed", sync_cb, priority=1)
    registry.register("mixed", async_cb, priority=2)
    await registry.emit("mixed")
    assert results == ["sync", "async"]


def test_sync_emit_warns_on_async_callback(registry: HookRegistry):
    """emit_sync should skip async callbacks gracefully."""
    results = []

    async def async_cb(**kw):
        results.append("should not appear")

    registry.register("evt", async_cb)
    registry.emit_sync("evt")
    assert results == []
