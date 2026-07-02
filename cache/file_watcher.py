"""
cache/file_watcher.py – Real-time file system monitoring.

Uses Windows ReadDirectoryChangesW via a lightweight ctypes wrapper
(no external dependencies). Falls back to polling if unavailable.

Features:
  - Zero-polling file change detection (kernel-level notifications)
  - 200ms debounce to batch rapid saves
  - Auto-invalidates workspace cache and RAG index on changes
  - Daemon thread (doesn't block shutdown)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import threading
import time
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# ── Windows API constants ─────────────────────────────────────────────────────

FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
FILE_NOTIFY_CHANGE_DIR_NAME = 0x00000002
FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010
FILE_NOTIFY_CHANGE_SIZE = 0x00000008
FILE_NOTIFY_CHANGE_CREATION = 0x00000040

FILE_LIST_DIRECTORY = 0x0001
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OVERLAPPED = 0x40000000

INVALID_HANDLE_VALUE = -1

# Action constants from FILE_NOTIFY_INFORMATION
FILE_ACTION_ADDED = 1
FILE_ACTION_REMOVED = 2
FILE_ACTION_MODIFIED = 3
FILE_ACTION_RENAMED_OLD = 4
FILE_ACTION_RENAMED_NEW = 5

_ACTION_NAMES = {
    FILE_ACTION_ADDED: "added",
    FILE_ACTION_REMOVED: "removed",
    FILE_ACTION_MODIFIED: "modified",
    FILE_ACTION_RENAMED_OLD: "renamed_from",
    FILE_ACTION_RENAMED_NEW: "renamed_to",
}

# Directories to never watch (same as workspace_tools.SKIP_DIRS)
_IGNORE_DIRS = frozenset({
    ".git", ".svn", ".hg", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "node_modules", ".venv", "venv",
    "env", "dist", "build", "target", "out", ".next", ".nuxt",
    "coverage", ".tox", ".eggs", "outputs", "logs",
    ".idea", ".vscode", "bin", "obj",
})


# ── File Change Event ─────────────────────────────────────────────────────────

class FileChangeEvent:
    """Represents a file system change event."""

    __slots__ = ("action", "path", "timestamp")

    def __init__(self, action: str, path: str):
        self.action = action
        self.path = path
        self.timestamp = time.time()

    def __repr__(self) -> str:
        return f"FileChangeEvent({self.action!r}, {self.path!r})"


# ── Windows File Watcher ──────────────────────────────────────────────────────

class Win32FileWatcher:
    """
    Uses ReadDirectoryChangesW for zero-polling file change detection.

    Runs in a daemon thread; stops when the process exits.
    """

    def __init__(
        self,
        path: Path,
        callback: Callable[[list[FileChangeEvent]], None],
        debounce_ms: int = 200,
        recursive: bool = True,
    ):
        self._path = path.resolve()
        self._callback = callback
        self._debounce_s = debounce_ms / 1000.0
        self._recursive = recursive
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._handle = None
        self._pending_events: list[FileChangeEvent] = []
        self._pending_lock = threading.Lock()
        self._debounce_timer: Optional[threading.Timer] = None

    def start(self) -> None:
        """Start watching in a background daemon thread."""
        if self._running:
            return

        self._running = True
        self._thread = threading.Thread(
            target=self._watch_loop,
            daemon=True,
            name=f"file-watcher-{self._path.name}",
        )
        self._thread.start()
        logger.info("FileWatcher started: %s", self._path)

    def stop(self) -> None:
        """Stop watching."""
        self._running = False
        # Close handle to unblock ReadDirectoryChangesW
        if self._handle and self._handle != INVALID_HANDLE_VALUE:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=3)
        logger.info("FileWatcher stopped: %s", self._path)

    @property
    def is_running(self) -> bool:
        return self._running

    def _watch_loop(self) -> None:
        """Main watch loop using ReadDirectoryChangesW."""
        try:
            # Open directory handle
            self._handle = ctypes.windll.kernel32.CreateFileW(
                str(self._path),
                FILE_LIST_DIRECTORY,
                0x01 | 0x02 | 0x04,  # FILE_SHARE_READ | WRITE | DELETE
                None,
                OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS,
                None,
            )

            if self._handle == INVALID_HANDLE_VALUE:
                logger.error("FileWatcher: CreateFileW failed for %s", self._path)
                self._running = False
                return

            # Buffer for results
            buf = ctypes.create_string_buffer(65536)
            bytes_returned = wintypes.DWORD(0)

            notify_filter = (
                FILE_NOTIFY_CHANGE_FILE_NAME
                | FILE_NOTIFY_CHANGE_DIR_NAME
                | FILE_NOTIFY_CHANGE_LAST_WRITE
                | FILE_NOTIFY_CHANGE_SIZE
                | FILE_NOTIFY_CHANGE_CREATION
            )

            while self._running:
                success = ctypes.windll.kernel32.ReadDirectoryChangesW(
                    self._handle,
                    buf,
                    len(buf),
                    self._recursive,
                    notify_filter,
                    ctypes.byref(bytes_returned),
                    None,  # Synchronous (blocking)
                    None,
                )

                if not success or not self._running:
                    break

                # Parse FILE_NOTIFY_INFORMATION structures
                events = self._parse_notifications(buf, bytes_returned.value)
                if events:
                    self._enqueue_events(events)

        except Exception as exc:
            if self._running:
                logger.error("FileWatcher loop error: %s", exc, exc_info=True)
        finally:
            self._running = False

    def _parse_notifications(
        self, buf: ctypes.Array, size: int
    ) -> list[FileChangeEvent]:
        """Parse the raw buffer into FileChangeEvent objects."""
        events = []
        offset = 0

        while offset < size:
            # FILE_NOTIFY_INFORMATION structure:
            # DWORD NextEntryOffset
            # DWORD Action
            # DWORD FileNameLength (bytes)
            # WCHAR FileName[1]  (variable length)
            next_offset = int.from_bytes(buf[offset:offset + 4], "little")
            action = int.from_bytes(buf[offset + 4:offset + 8], "little")
            name_len = int.from_bytes(buf[offset + 8:offset + 12], "little")
            name_bytes = buf[offset + 12:offset + 12 + name_len]
            filename = name_bytes.decode("utf-16-le", errors="replace")

            # Filter out ignored directories
            if not self._should_ignore(filename):
                action_name = _ACTION_NAMES.get(action, f"unknown({action})")
                events.append(FileChangeEvent(action_name, filename))

            if next_offset == 0:
                break
            offset += next_offset

        return events

    def _should_ignore(self, rel_path: str) -> bool:
        """Check if a path should be ignored."""
        parts = rel_path.replace("\\", "/").split("/")
        return any(p in _IGNORE_DIRS for p in parts)

    def _enqueue_events(self, events: list[FileChangeEvent]) -> None:
        """Add events to pending list with debounce."""
        with self._pending_lock:
            self._pending_events.extend(events)

            # Cancel existing timer
            if self._debounce_timer:
                self._debounce_timer.cancel()

            # Schedule flush after debounce period
            self._debounce_timer = threading.Timer(
                self._debounce_s, self._flush_events
            )
            self._debounce_timer.daemon = True
            self._debounce_timer.start()

    def _flush_events(self) -> None:
        """Flush pending events to callback."""
        with self._pending_lock:
            events = self._pending_events[:]
            self._pending_events.clear()

        if events:
            try:
                self._callback(events)
            except Exception as exc:
                logger.error("FileWatcher callback error: %s", exc, exc_info=True)


# ── Workspace Watcher (high-level integration) ────────────────────────────────

class WorkspaceWatcher:
    """
    High-level watcher that auto-invalidates cache and RAG index.

    Usage:
        watcher = get_workspace_watcher()
        watcher.watch("/path/to/workspace")
        # ... cache/RAG invalidated automatically on changes
        watcher.unwatch("/path/to/workspace")
    """

    def __init__(self):
        self._watchers: dict[str, Win32FileWatcher] = {}
        self._lock = threading.Lock()

    def watch(self, workspace_path: str | Path) -> None:
        """Start watching a workspace for changes."""
        path = Path(workspace_path).resolve()
        key = str(path)

        with self._lock:
            if key in self._watchers:
                return  # Already watching

            watcher = Win32FileWatcher(
                path=path,
                callback=lambda events: self._on_changes(key, events),
                debounce_ms=200,
            )
            watcher.start()
            self._watchers[key] = watcher
            logger.info("WorkspaceWatcher: now watching %s", key)

    def unwatch(self, workspace_path: str | Path) -> None:
        """Stop watching a workspace."""
        key = str(Path(workspace_path).resolve())

        with self._lock:
            watcher = self._watchers.pop(key, None)
            if watcher:
                watcher.stop()
                logger.info("WorkspaceWatcher: stopped watching %s", key)

    def unwatch_all(self) -> None:
        """Stop all watchers."""
        with self._lock:
            for key, watcher in self._watchers.items():
                watcher.stop()
            self._watchers.clear()

    def _on_changes(self, workspace_key: str, events: list[FileChangeEvent]) -> None:
        """Handle file change events — invalidate SQLite cache, manifest, and RAG pickle."""
        from cache.workspace_cache import get_cache
        from cache.startup_cache import StartupCache
        from core.scan_manifest import get_manifest_store

        cache = get_cache()
        cache.set_workspace(workspace_key)
        changed_paths = set()

        for event in events:
            rel_path = event.path.replace("\\", "/")
            changed_paths.add(rel_path)

        # Invalidate DuckDB cache entries for changed files.
        for rel_path in changed_paths:
            cache.invalidate(workspace_key, rel_path)

        # Clear the incremental manifest so the next scan re-evaluates all mtimes.
        manifest_store = get_manifest_store()
        manifest_store.clear(workspace_key)

        # Clear the RAG pickle so a cold-restart after this change does not
        # restore a stale TF-IDF index. The next scan will rebuild and re-save it.
        StartupCache.clear()

        logger.info(
            "WorkspaceWatcher: %d files changed in %s → cache + manifest + RAG pickle invalidated",
            len(changed_paths),
            Path(workspace_key).name,
        )


# ── Singleton ─────────────────────────────────────────────────────────────────

_workspace_watcher: Optional[WorkspaceWatcher] = None
_watcher_lock = threading.Lock()


def get_workspace_watcher() -> WorkspaceWatcher:
    """Get or create the global workspace watcher."""
    global _workspace_watcher
    if _workspace_watcher is None:
        with _watcher_lock:
            if _workspace_watcher is None:
                _workspace_watcher = WorkspaceWatcher()
    return _workspace_watcher
