"""
core/health.py – Health monitoring and self-diagnostics.

Provides periodic health checks for critical subsystems:
  - SQLite cache connectivity
  - COM pool responsiveness
  - Disk space availability
  - Memory usage

Usage:
    from core.health import HealthStatus

    status = HealthStatus.check_all()
    print(status.status)  # "healthy", "degraded", "unhealthy"
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Dict

logger = logging.getLogger(__name__)

_START_TIME = time.time()


@dataclass
class HealthStatus:
    """Result of a health check."""

    status: str  # "healthy", "degraded", "unhealthy"
    checks: Dict[str, bool] = field(default_factory=dict)
    uptime_seconds: float = 0.0
    memory_mb: float = 0.0
    details: Dict[str, str] = field(default_factory=dict)

    @classmethod
    def check_all(cls) -> "HealthStatus":
        """Run all health checks and return aggregate status."""
        checks: Dict[str, bool] = {}
        details: Dict[str, str] = {}
        _t0 = time.time()

        def _ck(label: str) -> None:
            logger.info("health_check [timing] %s: %.2fs", label, time.time() - _t0)

        # Check 1: DuckDB workspace cache writable
        checks["duckdb_accessible"] = cls._check_duckdb()
        _ck("duckdb")

        # Check 2: COM pool status + per-app thread status
        checks["com_pool_ok"] = cls._check_com_pool()
        thread_stats = cls._check_com_threads()
        details["com_threads"] = str(thread_stats)
        _ck("com")

        # Check 3: Disk space
        checks["disk_space_ok"], disk_detail = cls._check_disk_space()
        details["disk"] = disk_detail
        _ck("disk")

        # Check 4: Memory usage
        checks["memory_ok"], mem_mb = cls._check_memory()
        details["memory_mb"] = f"{mem_mb:.1f}"
        _ck("memory")

        # Check 5: Log directory writable
        checks["logs_writable"] = cls._check_logs()
        _ck("logs")

        # Check 5b: Ignore-pattern regex compiles (catches fnmatch/Python version regressions)
        ignore_ok, ignore_detail = cls._check_ignore_patterns()
        checks["ignore_patterns_ok"] = ignore_ok
        if ignore_detail:
            details["ignore_patterns"] = ignore_detail
        _ck("ignore_patterns")

        # Check 6: Optional backends (informational — never mark unhealthy)
        embed_backend, faiss_ok, tantivy_ok = cls._check_optional_backends()
        details["embedding_backend"] = embed_backend
        details["faiss"] = "available" if faiss_ok else "not installed"
        details["tantivy"] = "available" if tantivy_ok else "not installed"
        _ck("optional_backends")

        # Determine overall status
        if all(checks.values()):
            status = "healthy"
        elif checks.get("duckdb_accessible") and checks.get("memory_ok"):
            status = "degraded"
        else:
            status = "unhealthy"

        return cls(
            status=status,
            checks=checks,
            uptime_seconds=round(time.time() - _START_TIME, 1),
            memory_mb=mem_mb,
            details=details,
        )

    @staticmethod
    def _check_duckdb() -> bool:
        """
        Check DuckDB workspace cache state without triggering initialization.

        Calling get_cache() + get_stats() cold-opens a new DuckDB connection and
        runs 'INSTALL fts' (a network download) on first call — 30-90s.
        Health check must never cause that side effect. Only report if the
        connection is already open.
        """
        try:
            from cache import workspace_cache as _wc_mod
            cache = _wc_mod._cache_instance   # None if never initialized
            if cache is None or cache._conn is None:
                return True  # not yet used — that's fine, not a failure
            _ = cache.get_stats()
            return True
        except Exception:
            return False

    @staticmethod
    def _check_com_pool() -> bool:
        """
        Check COM pool state using sys.modules — never imports the module.

        The previous approach used 'from renderers import com_pool' which runs
        the module-level 'import pythoncom; import win32com.client' even when
        just peeking at _pool_instance. On Windows those COM DLL loads can hang
        for minutes. sys.modules lookup is instant and import-free.
        """
        import sys
        mod = sys.modules.get("renderers.com_pool")
        if mod is None:
            return True  # module never loaded = COM never used = fine
        pool = getattr(mod, "_pool_instance", None)
        if pool is None:
            return True  # module loaded but pool not started yet = fine
        try:
            stats = pool.stats()
            return isinstance(stats, dict)
        except Exception:
            return False

    @staticmethod
    def _check_com_threads() -> dict:
        """Return alive/pending status using sys.modules — never imports the module."""
        import sys
        mod = sys.modules.get("core.com_thread")
        if mod is None:
            return {"status": "not_yet_initialized"}
        threads = getattr(mod, "_com_threads", None)
        if not threads:
            return {"status": "not_yet_initialized"}
        try:
            from core.com_thread import get_all_com_thread_stats
            return get_all_com_thread_stats()
        except Exception:
            return {}

    @staticmethod
    def _check_disk_space() -> tuple[bool, str]:
        """Check available disk space (warn below 500MB)."""
        try:
            from config import settings
            stat = os.statvfs(str(settings.output_dir)) if hasattr(os, 'statvfs') else None
            if stat is None:
                # Windows: use ctypes
                import ctypes
                free_bytes = ctypes.c_ulonglong(0)
                ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                    str(settings.output_dir),
                    None,
                    None,
                    ctypes.pointer(free_bytes),
                )
                free_mb = free_bytes.value / (1024 * 1024)
            else:
                free_mb = (stat.f_frsize * stat.f_bavail) / (1024 * 1024)

            ok = free_mb > 500  # Warn below 500MB
            return ok, f"{free_mb:.0f}MB free"
        except Exception as exc:
            return True, f"check failed: {exc}"

    @staticmethod
    def _check_memory() -> tuple[bool, float]:
        """Check process memory usage (warn above 500MB)."""
        try:
            import psutil
            process = psutil.Process()
            mem_mb = process.memory_info().rss / (1024 * 1024)
            return mem_mb < 500, mem_mb
        except ImportError:
            # psutil not available — estimate via resource module or skip
            try:
                import resource
                mem_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                mem_mb = mem_kb / 1024
                return mem_mb < 500, mem_mb
            except (ImportError, AttributeError):
                return True, 0.0

    @staticmethod
    def _check_logs() -> bool:
        """Check if log directory is writable."""
        try:
            from config import settings
            log_dir = settings.log_dir
            log_dir.mkdir(parents=True, exist_ok=True)
            test_file = log_dir / ".health_check"
            test_file.write_text("ok")
            test_file.unlink()
            return True
        except Exception:
            return False

    @staticmethod
    def _check_ignore_patterns() -> tuple[bool, str]:
        """
        Smoke-test the .gitignore/.mcpignore → regex pipeline against a
        representative pattern set. Catches regressions in fnmatch.translate
        output across Python versions (e.g. 3.14 lowercased '\\z' anchor).
        """
        try:
            from core.ignore_patterns import IgnoreRules
            sample = [
                "[Dd]ebug/", "*.[Rr]e[Ss]harper", "src/**/*.test.ts",
                "**/node_modules/**", "Saved Games/", "*.py", "build/",
            ]
            rules = IgnoreRules(sample)
            # Force the regex path (patterns containing '/')
            for p in ("a/b/c", "src/x/y/z.test.ts", "node_modules/foo"):
                rules.is_ignored(p, is_dir=False)
            return True, ""
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    @staticmethod
    def _check_optional_backends() -> tuple[str, bool, bool]:
        """
        Probe optional backends: embedding, FAISS, Tantivy.
        Returns (embedding_backend_name, faiss_ok, tantivy_ok).
        Never raises — all failures return False gracefully.
        """
        # Embedding backend
        embed_backend = "tfidf-only"
        try:
            from cache.embedding_engine import _probe_backend
            b = _probe_backend()
            if b != "none":
                embed_backend = b
        except Exception:
            pass

        # FAISS
        faiss_ok = False
        try:
            from cache.faiss_backend import is_faiss_available
            faiss_ok = is_faiss_available()
        except Exception:
            pass

        # Tantivy
        tantivy_ok = False
        try:
            from cache.tantivy_search import is_tantivy_available
            tantivy_ok = is_tantivy_available()
        except Exception:
            pass

        return embed_backend, faiss_ok, tantivy_ok
