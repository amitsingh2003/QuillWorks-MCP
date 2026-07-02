"""
core/scan_manifest.py – Incremental scan tracking.

Tracks what was indexed in the last scan to enable delta-based updates.
Instead of re-scanning the entire workspace every call, only process
files that actually changed (added/modified/removed).

Usage:
    from core.scan_manifest import get_manifest_store

    store = get_manifest_store()
    manifest = store.load(workspace_path)
    if manifest:
        delta = manifest.compute_delta(current_files)
        # Only process delta.added + delta.modified
    store.save(workspace_path, current_manifest)
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Set

logger = logging.getLogger(__name__)

# Store manifests in user home — NOT inside site-packages — so multiple
# MCP server processes (one per VS Code window) don't conflict on the same files.
_MANIFEST_DIR = Path.home() / ".ms-word-mcp" / "cache" / "manifests"


@dataclass
class ScanDelta:
    """Changes detected between last scan and current state."""
    added: Set[str] = field(default_factory=set)      # New files
    modified: Set[str] = field(default_factory=set)    # Changed files (mtime differs)
    removed: Set[str] = field(default_factory=set)     # Deleted files
    unchanged: Set[str] = field(default_factory=set)   # Same files

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.modified or self.removed)

    @property
    def changed_paths(self) -> Set[str]:
        """All paths that need re-processing."""
        return self.added | self.modified

    def __repr__(self) -> str:
        return (
            f"ScanDelta(+{len(self.added)} ~{len(self.modified)} "
            f"-{len(self.removed)} ={len(self.unchanged)})"
        )


@dataclass
class ScanManifest:
    """
    Snapshot of a workspace at scan time.

    Stores rel_path → (mtime, size) for each included file.
    """
    workspace: str
    scan_time: float
    # rel_path → (mtime, size_bytes)
    file_entries: Dict[str, tuple[float, int]] = field(default_factory=dict)

    def compute_delta(self, current_files: Dict[str, tuple[float, int]]) -> ScanDelta:
        """
        Compare this manifest against current file state.

        Args:
            current_files: Dict mapping rel_path → (mtime, size_bytes)
                           for all currently-included files.

        Returns:
            ScanDelta describing what changed.
        """
        old_paths = set(self.file_entries.keys())
        new_paths = set(current_files.keys())

        added = new_paths - old_paths
        removed = old_paths - new_paths
        common = old_paths & new_paths

        modified = set()
        unchanged = set()

        for path in common:
            old_mtime, old_size = self.file_entries[path]
            new_mtime, new_size = current_files[path]
            # Consider modified if mtime or size changed
            if abs(old_mtime - new_mtime) > 0.001 or old_size != new_size:
                modified.add(path)
            else:
                unchanged.add(path)

        return ScanDelta(
            added=added,
            modified=modified,
            removed=removed,
            unchanged=unchanged,
        )

    def to_dict(self) -> dict:
        """Serialize to dict for JSON storage."""
        return {
            "workspace": self.workspace,
            "scan_time": self.scan_time,
            "file_entries": {
                path: [mtime, size]
                for path, (mtime, size) in self.file_entries.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ScanManifest":
        """Deserialize from dict."""
        entries = {
            path: (entry[0], entry[1])
            for path, entry in data.get("file_entries", {}).items()
        }
        return cls(
            workspace=data["workspace"],
            scan_time=data["scan_time"],
            file_entries=entries,
        )


class ManifestStore:
    """Persists scan manifests to disk for cross-session delta tracking."""

    def __init__(self) -> None:
        _MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _manifest_path(self, workspace: str) -> Path:
        """Get the manifest file path for a workspace."""
        # Use a hash of the workspace path as filename
        import hashlib
        key = hashlib.sha256(workspace.encode()).hexdigest()[:16]
        return _MANIFEST_DIR / f"{key}.json"

    def load(self, workspace: str) -> Optional[ScanManifest]:
        """Load the last scan manifest for a workspace (or None if not found)."""
        path = self._manifest_path(workspace)
        if not path.exists():
            return None

        try:
            with self._lock:
                data = json.loads(path.read_text(encoding="utf-8"))
            return ScanManifest.from_dict(data)
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            logger.debug("Failed to load manifest for %s: %s", workspace, exc)
            return None

    def save(self, workspace: str, manifest: ScanManifest) -> None:
        """Persist a scan manifest to disk."""
        path = self._manifest_path(workspace)
        try:
            with self._lock:
                path.write_text(
                    json.dumps(manifest.to_dict()),
                    encoding="utf-8",
                )
        except OSError as exc:
            logger.warning("Failed to save manifest: %s", exc)

    def delete(self, workspace: str) -> None:
        """Delete a manifest (forces full re-scan next time)."""
        path = self._manifest_path(workspace)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def clear(self, workspace: str) -> None:
        """Alias for delete — clears cached manifest for a workspace."""
        self.delete(workspace)


# ── Singleton ─────────────────────────────────────────────────────────────────

_store_instance: Optional[ManifestStore] = None
_store_lock = threading.Lock()


def get_manifest_store() -> ManifestStore:
    """Get the global manifest store singleton."""
    global _store_instance
    if _store_instance is None:
        with _store_lock:
            if _store_instance is None:
                _store_instance = ManifestStore()
    return _store_instance
