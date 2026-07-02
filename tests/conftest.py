"""
tests/conftest.py – Shared pytest fixtures and MockCOMRenderer.

MockCOMRenderer lets every test run on any OS (including Linux/macOS CI)
without requiring Microsoft Office or pywin32. The mock:
  - Accepts the same (spec, output_path, template) signature as the real renderers
  - Writes a minimal stub file so Path.exists() checks pass
  - Records every render call so tests can assert on it
  - Raises COMRenderError on demand via the `should_fail` flag
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional

import pytest

# ── COMRenderError (mirrors what real renderers raise) ────────────────────────

class COMRenderError(Exception):
    """Raised by MockCOMRenderer when should_fail is True."""


# ── Call record ───────────────────────────────────────────────────────────────

@dataclass
class RenderCall:
    spec: Any
    output_path: Path
    template: Optional[Path]


# ── MockCOMRenderer ───────────────────────────────────────────────────────────

class MockCOMRenderer:
    """
    Drop-in replacement for WordRenderer / PptRenderer / ExcelRenderer.

    Usage in tests:
        renderer = MockCOMRenderer()
        renderer.render(spec, output_path)
        assert len(renderer.calls) == 1
        assert renderer.calls[0].output_path == output_path
    """

    def __init__(self, should_fail: bool = False, failure_message: str = "Simulated COM error") -> None:
        self.should_fail = should_fail
        self.failure_message = failure_message
        self.calls: List[RenderCall] = []
        self._lock = threading.Lock()

    def render(self, spec: Any, output_path: Path, template: Optional[Path] = None) -> Path:
        """Fake render: record call, write stub file (unless should_fail)."""
        if self.should_fail:
            raise COMRenderError(self.failure_message)

        with self._lock:
            self.calls.append(RenderCall(spec=spec, output_path=output_path, template=template))

        # Write a stub file so downstream Path.exists() checks succeed
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"MOCK_OFFICE_DOCUMENT")
        return output_path

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def reset(self) -> None:
        with self._lock:
            self.calls.clear()


# ── pytest fixtures ───────────────────────────────────────────────────────────

@pytest.fixture()
def mock_renderer() -> MockCOMRenderer:
    """A fresh MockCOMRenderer (succeeds by default)."""
    return MockCOMRenderer()


@pytest.fixture()
def failing_renderer() -> MockCOMRenderer:
    """A MockCOMRenderer that always raises COMRenderError."""
    return MockCOMRenderer(should_fail=True)


@pytest.fixture()
def tmp_output_dir(tmp_path: Path) -> Path:
    """Temporary directory to use as output_dir."""
    out = tmp_path / "output"
    out.mkdir()
    return out


@pytest.fixture()
def tmp_registry_db(tmp_path: Path) -> Path:
    """Isolated registry SQLite path (overrides _REGISTRY_DB in tests)."""
    return tmp_path / "registry" / "test_registry.db"


@pytest.fixture()
def registry_db(tmp_registry_db: Path) -> Path:
    """Create a fresh registry DB and yield its path."""
    tmp_registry_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(tmp_registry_db))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            filename    TEXT    NOT NULL,
            file_path   TEXT    NOT NULL UNIQUE,
            file_type   TEXT    NOT NULL DEFAULT '',
            title       TEXT    NOT NULL DEFAULT '',
            doc_type    TEXT    NOT NULL DEFAULT '',
            tags        TEXT    NOT NULL DEFAULT '',
            summary     TEXT    NOT NULL DEFAULT '',
            file_size_kb REAL   NOT NULL DEFAULT 0,
            created_at  TEXT    NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
            filename, title, doc_type, tags, summary,
            content='documents', content_rowid='id'
        );
        CREATE TRIGGER IF NOT EXISTS _docs_ai AFTER INSERT ON documents BEGIN
            INSERT INTO documents_fts(rowid, filename, title, doc_type, tags, summary)
            VALUES (new.id, new.filename, new.title, new.doc_type, new.tags, new.summary);
        END;
        CREATE TRIGGER IF NOT EXISTS _docs_ad AFTER DELETE ON documents BEGIN
            INSERT INTO documents_fts(documents_fts, rowid, filename, title, doc_type, tags, summary)
            VALUES ('delete', old.id, old.filename, old.title, old.doc_type, old.tags, old.summary);
        END;
        CREATE TRIGGER IF NOT EXISTS _docs_au AFTER UPDATE ON documents BEGIN
            INSERT INTO documents_fts(documents_fts, rowid, filename, title, doc_type, tags, summary)
            VALUES ('delete', old.id, old.filename, old.title, old.doc_type, old.tags, old.summary);
            INSERT INTO documents_fts(rowid, filename, title, doc_type, tags, summary)
            VALUES (new.id, new.filename, new.title, new.doc_type, new.tags, new.summary);
        END;
    """)
    conn.commit()
    conn.close()
    return tmp_registry_db


@pytest.fixture()
def sample_docx(tmp_path: Path) -> Path:
    """Write a stub .docx file and return its path."""
    p = tmp_path / "sample.docx"
    p.write_bytes(b"STUB_DOCX")
    return p


@pytest.fixture()
def sample_pptx(tmp_path: Path) -> Path:
    p = tmp_path / "sample.pptx"
    p.write_bytes(b"STUB_PPTX")
    return p


@pytest.fixture()
def sample_xlsx(tmp_path: Path) -> Path:
    p = tmp_path / "sample.xlsx"
    p.write_bytes(b"STUB_XLSX")
    return p
