"""
tests/test_disk_space.py – Tests for core/sandbox.check_disk_space.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
from collections import namedtuple

import pytest

from core.sandbox import check_disk_space


DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


def test_sufficient_space_passes(tmp_path: Path):
    """No error when plenty of space is available."""
    check_disk_space(tmp_path / "output.docx")  # should not raise


def test_low_space_raises():
    """RuntimeError when disk is below 50 MB."""
    low_usage = DiskUsage(total=100_000_000, used=99_000_000, free=1_000_000)
    with patch("shutil.disk_usage", return_value=low_usage):
        with pytest.raises(RuntimeError, match="Insufficient disk space"):
            check_disk_space(Path.home() / "test.docx")


def test_exactly_at_threshold_passes():
    """Exactly 50 MB should pass (not < 50 MB)."""
    exact_usage = DiskUsage(total=100_000_000, used=47_517_440, free=50 * 1024 * 1024)
    with patch("shutil.disk_usage", return_value=exact_usage):
        check_disk_space(Path.home() / "test.docx")  # should not raise


def test_os_error_is_non_fatal():
    """OSError from disk_usage is swallowed (non-fatal)."""
    with patch("shutil.disk_usage", side_effect=OSError("no such device")):
        check_disk_space(Path.home() / "test.docx")  # should not raise
