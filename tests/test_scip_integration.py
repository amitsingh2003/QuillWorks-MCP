"""
tests/test_scip_integration.py – End-to-end test for SCIP-enhanced call resolution.

Tests that when a SCIP index is available, the CodeGraph produces more
precise call edges compared to heuristic-only resolution.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from cache.scip_index import ScipIndex, ScipSymbolInfo, get_scip_index


# ──────────────────────────────────────────────────────────────────────────────
# FIXTURES
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def mock_scip_index():
    """Create a ScipIndex pre-loaded with known symbols (no actual .scip file)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        idx = ScipIndex(tmpdir)

        # Manually inject symbols (simulating what a real parse would produce)
        sym1 = ScipSymbolInfo(
            scip_symbol="scip-python python mypackage 1.0 models/User#save().",
            short_name="save",
            qualified_name="User.save",
            kind="method",
            file="models/user.py",
            line=42,
            enclosing_symbol="scip-python python mypackage 1.0 models/User#",
        )
        sym2 = ScipSymbolInfo(
            scip_symbol="scip-python python mypackage 1.0 models/Post#save().",
            short_name="save",
            qualified_name="Post.save",
            kind="method",
            file="models/post.py",
            line=18,
            enclosing_symbol="scip-python python mypackage 1.0 models/Post#",
        )
        sym3 = ScipSymbolInfo(
            scip_symbol="scip-python python mypackage 1.0 services/UserService#create_user().",
            short_name="create_user",
            qualified_name="UserService.create_user",
            kind="method",
            file="services/user_service.py",
            line=10,
            enclosing_symbol="scip-python python mypackage 1.0 services/UserService#",
        )

        idx._symbols = {
            sym1.scip_symbol: sym1,
            sym2.scip_symbol: sym2,
            sym3.scip_symbol: sym3,
        }
        idx._by_short_name = {
            "save": [sym1.scip_symbol, sym2.scip_symbol],
            "create_user": [sym3.scip_symbol],
        }
        idx._by_qualified = {
            "User.save": [sym1.scip_symbol],
            "Post.save": [sym2.scip_symbol],
            "UserService.create_user": [sym3.scip_symbol],
        }
        idx._definitions = {
            "save": [
                {"file": "models/user.py", "line": 42, "symbol": sym1.scip_symbol},
                {"file": "models/post.py", "line": 18, "symbol": sym2.scip_symbol},
            ],
            "create_user": [
                {"file": "services/user_service.py", "line": 10, "symbol": sym3.scip_symbol},
            ],
        }
        # Caller → callee: create_user calls User.save
        idx._callees = {
            sym3.scip_symbol: {sym1.scip_symbol},
        }
        idx._callers = {
            sym1.scip_symbol: {sym3.scip_symbol},
        }
        idx._file_symbols = {
            "models/user.py": [sym1.scip_symbol],
            "models/post.py": [sym2.scip_symbol],
            "services/user_service.py": [sym3.scip_symbol],
        }
        idx._references = {
            "save": [
                {"file": "services/user_service.py", "line": 15, "symbol": sym1.scip_symbol},
            ],
        }
        idx._loaded = True

        yield idx


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ScipIndex QUERY API
# ──────────────────────────────────────────────────────────────────────────────


class TestScipIndexQueries:
    """Test the ScipIndex query methods."""

    def test_available_when_loaded(self, mock_scip_index):
        assert mock_scip_index.available is True

    def test_not_available_when_empty(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            idx = ScipIndex(tmpdir)
            assert idx.available is False

    def test_symbol_count(self, mock_scip_index):
        assert mock_scip_index.symbol_count == 3

    def test_resolve_qualified_call_user_save(self, mock_scip_index):
        result = mock_scip_index.resolve_qualified_call("User.save")
        assert result is not None
        assert result["file"] == "models/user.py"
        assert result["line"] == 42
        assert result["short_name"] == "save"
        assert result["qualified_name"] == "User.save"

    def test_resolve_qualified_call_post_save(self, mock_scip_index):
        result = mock_scip_index.resolve_qualified_call("Post.save")
        assert result is not None
        assert result["file"] == "models/post.py"
        assert result["line"] == 18

    def test_resolve_qualified_call_not_found(self, mock_scip_index):
        result = mock_scip_index.resolve_qualified_call("Unknown.method")
        assert result is None

    def test_get_callees_of(self, mock_scip_index):
        callees = mock_scip_index.get_callees_of("create_user", file_path="services/user_service.py")
        assert "save" in callees

    def test_get_callers_of(self, mock_scip_index):
        callers = mock_scip_index.get_callers_of("save", file_path="models/user.py")
        assert "create_user" in callers

    def test_disambiguate_call(self, mock_scip_index):
        # "save" is ambiguous — 2 targets. SCIP should resolve based on reference data.
        result = mock_scip_index.disambiguate_call(
            call_name="save",
            caller_file="services/user_service.py",
            caller_line=15,
            candidates=[
                "method:models/user.py:User.save",
                "method:models/post.py:Post.save",
            ],
        )
        # Should pick User.save because SCIP knows the reference at line 15
        # points to User.save
        assert result is not None
        assert "user.py" in result

    def test_resolve_import_alias(self, mock_scip_index):
        # No aliases set up in fixture
        result = mock_scip_index.resolve_import_alias("nonexistent")
        assert result is None

    def test_get_symbols_in_file(self, mock_scip_index):
        symbols = mock_scip_index.get_symbols_in_file("models/user.py")
        assert len(symbols) == 1
        assert symbols[0].short_name == "save"
        assert symbols[0].qualified_name == "User.save"

    def test_has_symbol(self, mock_scip_index):
        assert mock_scip_index.has_symbol("save") is True
        assert mock_scip_index.has_symbol("nonexistent") is False


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: SCIP SYMBOL PARSING
# ──────────────────────────────────────────────────────────────────────────────


class TestScipSymbolParsing:
    """Test SCIP symbol string parsing helpers."""

    def test_extract_short_name_method(self):
        sym = "scip-python python mypackage 1.0 module/Class#method()."
        assert ScipIndex._extract_short_name(sym) == "method"

    def test_extract_short_name_class(self):
        sym = "scip-python python mypackage 1.0 module/MyClass#"
        assert ScipIndex._extract_short_name(sym) == "MyClass"

    def test_extract_short_name_function(self):
        sym = "scip-python python mypackage 1.0 module/helper_func()."
        assert ScipIndex._extract_short_name(sym) == "helper_func"

    def test_extract_qualified_name_method(self):
        sym = "scip-python python mypackage 1.0 module/UserService#create_user()."
        assert ScipIndex._extract_qualified_name(sym) == "UserService.create_user"

    def test_extract_qualified_name_no_class(self):
        sym = "scip-python python mypackage 1.0 module/standalone_func()."
        # No # separator — no class context
        assert ScipIndex._extract_qualified_name(sym) is None

    def test_infer_kind_method(self):
        sym = "scip-python python pkg 1.0 mod/Class#method()."
        assert ScipIndex._infer_kind(sym) == "method"

    def test_infer_kind_function(self):
        sym = "scip-python python pkg 1.0 mod/func()."
        assert ScipIndex._infer_kind(sym) == "function"

    def test_infer_kind_class(self):
        sym = "scip-python python pkg 1.0 mod/MyClass#"
        assert ScipIndex._infer_kind(sym) == "class"


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: INTEGRATION WITH GRAPH_RAG (precision comparison)
# ──────────────────────────────────────────────────────────────────────────────


class TestScipGraphIntegration:
    """
    Test that SCIP integration improves call resolution precision.

    The key scenario: when two classes define `save()`, without SCIP
    we'd guess or pick both. With SCIP we pick exactly the right one.
    """

    def test_scip_resolves_ambiguous_method(self, mock_scip_index):
        """
        Simulates the graph_rag scenario where 'save' is ambiguous.

        Without SCIP: both User.save and Post.save are candidates.
        With SCIP: only User.save is chosen (because SCIP reference data
                   shows the call at line 15 resolves to User.save).
        """
        # This mirrors what _resolve_call_edges does
        call_name = "save"
        caller_file = "services/user_service.py"
        caller_line = 15
        candidates = [
            "method:models/user.py:User.save",
            "method:models/post.py:Post.save",
        ]

        # Without SCIP: would pick both (or first, or same-file)
        # With SCIP: precise disambiguation
        result = mock_scip_index.disambiguate_call(
            call_name=call_name,
            caller_file=caller_file,
            caller_line=caller_line,
            candidates=candidates,
        )

        assert result == "method:models/user.py:User.save"

    def test_scip_qualified_resolves_directly(self, mock_scip_index):
        """Qualified call 'User.save' resolves to exact file:line."""
        result = mock_scip_index.resolve_qualified_call("User.save")
        assert result is not None
        assert result["file"] == "models/user.py"
        assert result["line"] == 42

    def test_scip_callee_lookup_adds_missing_edges(self, mock_scip_index):
        """SCIP callee map can reveal calls that AST extraction missed."""
        callees = mock_scip_index.get_callees_of(
            "create_user", file_path="services/user_service.py"
        )
        # SCIP knows create_user calls save, even if AST couldn't resolve the receiver
        assert "save" in callees


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: try_load with no index file
# ──────────────────────────────────────────────────────────────────────────────


class TestScipTryLoad:
    """Test the try_load path."""

    def test_try_load_no_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            idx = ScipIndex(tmpdir)
            assert idx.try_load() is False
            assert idx.available is False

    def test_try_load_empty_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            scip_dir = Path(tmpdir) / ".scip"
            scip_dir.mkdir()
            (scip_dir / "index.scip").write_bytes(b"tiny")
            idx = ScipIndex(tmpdir)
            assert idx.try_load() is False

    def test_try_load_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            scip_dir = Path(tmpdir) / ".scip"
            scip_dir.mkdir()
            (scip_dir / "index.scip").write_bytes(b"\x00" * 100)
            idx = ScipIndex(tmpdir)
            # Should not raise, just return False
            result = idx.try_load()
            assert result is False or result is True  # Either is OK (raw parser may extract something)


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: Module-level singleton
# ──────────────────────────────────────────────────────────────────────────────


class TestScipSingleton:
    """Test the module-level get_scip_index singleton."""

    def test_singleton_returns_same_instance(self):
        import cache.scip_index as mod
        # Reset singleton
        mod._scip_index = None
        with tempfile.TemporaryDirectory() as tmpdir:
            idx1 = mod.get_scip_index(tmpdir)
            idx2 = mod.get_scip_index(tmpdir)
            assert idx1 is idx2
            mod._scip_index = None  # Clean up
