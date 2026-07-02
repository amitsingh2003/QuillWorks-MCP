"""
tests/test_registry.py – Unit tests for the document registry.

All tests use an isolated SQLite DB (via the registry_db fixture) so they
never touch the real ~/.ms-word-mcp/registry/document_registry.db.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

# We patch _REGISTRY_DB before importing functions so they use the test DB.
# The patch is applied per-test via the `isolated_registry` fixture.


@pytest.fixture()
def isolated_registry(registry_db: Path):
    """Patch _REGISTRY_DB to point at the per-test temp DB.

    Also resets the module-level cached connection singleton (`_conn_instance`)
    before and after each test so that the patched path is actually used.
    Without this, the first test to call `_get_conn()` caches a connection
    bound to the real registry path and subsequent isolated tests leak into it.
    """
    import cache.document_registry as _reg

    # Close + clear any pre-existing cached connection.
    if _reg._conn_instance is not None:
        try:
            _reg._conn_instance.close()
        except Exception:
            pass
        _reg._conn_instance = None

    with patch("cache.document_registry._REGISTRY_DB", registry_db):
        with patch("cache.document_registry._REGISTRY_DIR", registry_db.parent):
            yield registry_db

    # Tear down: close the test-bound connection so the next test starts clean.
    if _reg._conn_instance is not None:
        try:
            _reg._conn_instance.close()
        except Exception:
            pass
        _reg._conn_instance = None


# ── auto_register ─────────────────────────────────────────────────────────────

class TestAutoRegister:
    def test_register_new_file(self, isolated_registry, sample_docx):
        from cache.document_registry import auto_register

        auto_register(sample_docx, title="Test Doc", doc_type="Status Report")

        conn = sqlite3.connect(str(isolated_registry))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM documents WHERE filename = ?", (sample_docx.name,)).fetchone()
        conn.close()

        assert row is not None
        assert row["title"] == "Test Doc"
        assert row["doc_type"] == "Status Report"
        assert row["file_type"] == "docx"

    def test_upsert_updates_title(self, isolated_registry, sample_docx):
        from cache.document_registry import auto_register

        auto_register(sample_docx, title="First Title")
        auto_register(sample_docx, title="Updated Title")

        conn = sqlite3.connect(str(isolated_registry))
        row = conn.execute("SELECT title FROM documents WHERE filename = ?", (sample_docx.name,)).fetchone()
        conn.close()

        assert row[0] == "Updated Title"

    def test_upsert_keeps_existing_title_when_empty(self, isolated_registry, sample_docx):
        from cache.document_registry import auto_register

        auto_register(sample_docx, title="Keep Me")
        auto_register(sample_docx, title="")  # empty → should keep "Keep Me"

        conn = sqlite3.connect(str(isolated_registry))
        row = conn.execute("SELECT title FROM documents WHERE filename = ?", (sample_docx.name,)).fetchone()
        conn.close()

        assert row[0] == "Keep Me"

    def test_nonexistent_file_registers_zero_size(self, isolated_registry, tmp_path):
        from cache.document_registry import auto_register

        ghost = tmp_path / "ghost.docx"  # does not exist
        auto_register(ghost)  # must not raise

        conn = sqlite3.connect(str(isolated_registry))
        row = conn.execute("SELECT file_size_kb FROM documents WHERE filename = 'ghost.docx'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == 0


# ── search_documents_impl ────────────────────────────────────────────────────

class TestSearchDocuments:
    @pytest.fixture(autouse=True)
    def seed_registry(self, isolated_registry, tmp_path):
        from cache.document_registry import auto_register

        for name, title, doc_type in [
            ("report_q3.docx",       "Q3 Status Report",   "Status Report"),
            ("architecture.pptx",    "System Architecture", "Technical Spec"),
            ("budget_2026.xlsx",     "2026 Budget",         "Finance"),
        ]:
            p = tmp_path / name
            p.write_bytes(b"STUB")
            auto_register(p, title=title, doc_type=doc_type)

    @pytest.mark.asyncio
    async def test_search_returns_match(self, isolated_registry):
        from cache.document_registry import search_documents_impl

        result = json.loads(await search_documents_impl("status report"))
        assert result["total_found"] >= 1
        titles = [r["title"] for r in result["results"]]
        assert any("Status" in t for t in titles)

    @pytest.mark.asyncio
    async def test_search_file_type_filter(self, isolated_registry):
        from cache.document_registry import search_documents_impl

        result = json.loads(await search_documents_impl("budget", file_type="xlsx"))
        for r in result["results"]:
            assert r["file_type"] == "xlsx"

    @pytest.mark.asyncio
    async def test_search_empty_query_returns_error(self, isolated_registry):
        from cache.document_registry import search_documents_impl

        result = json.loads(await search_documents_impl(""))
        assert "error" in result

    @pytest.mark.asyncio
    async def test_search_file_exists_flag(self, isolated_registry, tmp_path):
        from cache.document_registry import search_documents_impl

        # Register a ghost (deleted) file
        ghost = tmp_path / "deleted.docx"
        ghost.write_bytes(b"X")
        from cache.document_registry import auto_register
        auto_register(ghost, title="Deleted Ghost Report")
        ghost.unlink()

        result = json.loads(await search_documents_impl("deleted ghost"))
        for r in result["results"]:
            if r["filename"] == "deleted.docx":
                assert r["file_exists"] is False


# ── list_all_documents_impl ──────────────────────────────────────────────────

class TestListAllDocuments:
    @pytest.fixture(autouse=True)
    def seed(self, isolated_registry, tmp_path):
        from cache.document_registry import auto_register
        for name in ["a.docx", "b.pptx", "c.xlsx"]:
            p = tmp_path / name
            p.write_bytes(b"X")
            auto_register(p)

    @pytest.mark.asyncio
    async def test_list_all_returns_all(self, isolated_registry):
        from cache.document_registry import list_all_documents_impl

        result = json.loads(await list_all_documents_impl())
        assert len(result["documents"]) == 3

    @pytest.mark.asyncio
    async def test_list_filter_by_type(self, isolated_registry):
        from cache.document_registry import list_all_documents_impl

        result = json.loads(await list_all_documents_impl(file_type="docx"))
        assert all(d["file_type"] == "docx" for d in result["documents"])

    @pytest.mark.asyncio
    async def test_statistics_correct(self, isolated_registry):
        from cache.document_registry import list_all_documents_impl

        result = json.loads(await list_all_documents_impl())
        stats = result["statistics"]
        assert stats["total"] == 3
        assert stats["by_type"]["docx"] == 1
        assert stats["by_type"]["pptx"] == 1
        assert stats["by_type"]["xlsx"] == 1


# ── prune_stale_entries ──────────────────────────────────────────────────────

class TestPruneStale:
    @pytest.mark.asyncio
    async def test_prune_removes_deleted_files(self, isolated_registry, tmp_path):
        from cache.document_registry import auto_register, prune_stale_entries

        alive = tmp_path / "alive.docx"
        dead = tmp_path / "dead.docx"
        alive.write_bytes(b"X")
        dead.write_bytes(b"X")
        auto_register(alive, title="Alive")
        auto_register(dead, title="Dead")
        dead.unlink()

        removed = prune_stale_entries()
        assert removed == 1

        conn = sqlite3.connect(str(isolated_registry))
        rows = conn.execute("SELECT filename FROM documents").fetchall()
        conn.close()
        filenames = [r[0] for r in rows]
        assert "alive.docx" in filenames
        assert "dead.docx" not in filenames
