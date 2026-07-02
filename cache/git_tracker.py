"""
cache/git_tracker.py – Git-aware change tracking with GitPython.

Tracks what has changed since the last scan using git diff.
Enables delta-only re-indexing: only re-parse files that actually
changed, making incremental updates near-instant.

Features:
    - Detect modified/added/deleted files since last commit or ref
    - Track uncommitted changes (working tree + staged)
    - Provide change summaries for document generation
    - Branch-aware: knows current branch, recent commits
    - Blame info: who last modified key files

All operations are local git commands – zero network calls.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Set

logger = logging.getLogger(__name__)

# Lazy import to handle missing git gracefully
_git_available = False
try:
    from git import Repo
    _git_available = True
except ImportError:
    logger.warning("GitPython not installed. Git tracking disabled.")


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class FileChange:
    """A single file change detected by git."""
    file_path: str
    change_type: str        # "added", "modified", "deleted", "renamed"
    old_path: Optional[str] = None  # For renames
    lines_added: int = 0
    lines_removed: int = 0


@dataclass
class GitStatus:
    """Current git status of the workspace."""
    is_git_repo: bool = False
    branch: str = ""
    has_uncommitted: bool = False
    staged_files: List[str] = field(default_factory=list)
    modified_files: List[str] = field(default_factory=list)
    untracked_files: List[str] = field(default_factory=list)
    total_changes: int = 0


@dataclass
class CommitInfo:
    """Information about a git commit."""
    hash: str
    short_hash: str
    author: str
    date: datetime
    message: str
    files_changed: int = 0


@dataclass
class ChangeReport:
    """Summary of changes for document generation."""
    changes_since: str = ""         # Reference point (commit hash or "last scan")
    files_added: List[str] = field(default_factory=list)
    files_modified: List[str] = field(default_factory=list)
    files_deleted: List[str] = field(default_factory=list)
    total_lines_added: int = 0
    total_lines_removed: int = 0
    recent_commits: List[CommitInfo] = field(default_factory=list)


# ══════════════════════════════════════════════════════════════════════════════
# GIT TRACKER
# ══════════════════════════════════════════════════════════════════════════════

class GitTracker:
    """
    Git-aware change tracker for incremental workspace indexing.

    Provides:
    - List of files changed since a reference point
    - Current working tree status
    - Recent commit history
    - Change summaries for document metadata
    """

    def __init__(self, workspace_path: str) -> None:
        self._workspace_path = workspace_path
        self._repo: Optional[Any] = None
        self._is_git_repo = False
        self._last_indexed_commit: Optional[str] = None

        if _git_available:
            try:
                self._repo = Repo(workspace_path)
                self._is_git_repo = not self._repo.bare
            except Exception:
                self._is_git_repo = False

    @property
    def is_git_repo(self) -> bool:
        return self._is_git_repo

    # ──────────────────────────────────────────────────────────────────────────
    # STATUS
    # ──────────────────────────────────────────────────────────────────────────

    def get_status(self) -> GitStatus:
        """Get current git status of the workspace."""
        status = GitStatus(is_git_repo=self._is_git_repo)

        if not self._is_git_repo or not self._repo:
            return status

        try:
            status.branch = self._repo.active_branch.name
        except (TypeError, ValueError):
            status.branch = "detached HEAD"

        try:
            # Staged changes
            staged = self._repo.index.diff("HEAD")
            status.staged_files = [d.a_path for d in staged]

            # Unstaged changes
            unstaged = self._repo.index.diff(None)
            status.modified_files = [d.a_path for d in unstaged]

            # Untracked files
            status.untracked_files = self._repo.untracked_files[:50]  # Cap

            status.has_uncommitted = bool(
                status.staged_files or status.modified_files or status.untracked_files
            )
            status.total_changes = (
                len(status.staged_files) + len(status.modified_files) + len(status.untracked_files)
            )
        except Exception as e:
            logger.warning(f"Git status error: {e}")

        return status

    # ──────────────────────────────────────────────────────────────────────────
    # CHANGE DETECTION
    # ──────────────────────────────────────────────────────────────────────────

    def get_changed_files_since(self, ref: Optional[str] = None) -> List[FileChange]:
        """
        Get files that changed since a git reference (commit hash, branch, tag).

        If ref is None, returns uncommitted changes (working tree vs HEAD).
        """
        if not self._is_git_repo or not self._repo:
            return []

        changes: List[FileChange] = []

        try:
            if ref is None:
                # Working tree changes (uncommitted)
                # Staged
                for diff in self._repo.index.diff("HEAD"):
                    changes.append(FileChange(
                        file_path=self._abs_path(diff.a_path),
                        change_type=self._diff_change_type(diff),
                    ))
                # Unstaged
                for diff in self._repo.index.diff(None):
                    changes.append(FileChange(
                        file_path=self._abs_path(diff.a_path),
                        change_type="modified",
                    ))
                # Untracked (new files)
                for path in self._repo.untracked_files[:100]:
                    changes.append(FileChange(
                        file_path=self._abs_path(path),
                        change_type="added",
                    ))
            else:
                # Changes between ref and HEAD
                commit = self._repo.commit(ref)
                diffs = commit.diff("HEAD")
                for diff in diffs:
                    change = FileChange(
                        file_path=self._abs_path(diff.b_path or diff.a_path),
                        change_type=self._diff_change_type(diff),
                    )
                    if diff.renamed:
                        change.old_path = self._abs_path(diff.a_path)
                    changes.append(change)

        except Exception as e:
            logger.warning(f"Git diff error: {e}")

        return changes

    def get_files_needing_reindex(self) -> Set[str]:
        """
        Get absolute paths of files that need re-parsing.

        This is the key function for incremental indexing:
        returns only files that changed since last indexed commit.
        """
        if not self._is_git_repo:
            return set()

        changes = self.get_changed_files_since(self._last_indexed_commit)
        files = set()

        for change in changes:
            if change.change_type != "deleted":
                # Only include files that still exist and are supported
                from .language_grammars import is_supported
                if os.path.exists(change.file_path) and is_supported(change.file_path):
                    files.add(change.file_path)

        return files

    def mark_indexed(self) -> None:
        """Mark current HEAD as the last indexed point."""
        if self._is_git_repo and self._repo:
            try:
                self._last_indexed_commit = self._repo.head.commit.hexsha
            except Exception:
                pass

    # ──────────────────────────────────────────────────────────────────────────
    # HISTORY
    # ──────────────────────────────────────────────────────────────────────────

    def get_recent_commits(self, max_count: int = 10) -> List[CommitInfo]:
        """Get recent commit history."""
        if not self._is_git_repo or not self._repo:
            return []

        commits: List[CommitInfo] = []
        try:
            for commit in self._repo.iter_commits(max_count=max_count):
                commits.append(CommitInfo(
                    hash=commit.hexsha,
                    short_hash=commit.hexsha[:7],
                    author=str(commit.author),
                    date=commit.committed_datetime,
                    message=commit.message.strip().split("\n")[0],  # First line only
                    files_changed=commit.stats.total.get("files", 0),
                ))
        except Exception as e:
            logger.warning(f"Git log error: {e}")

        return commits

    def get_file_last_modified(self, file_path: str) -> Optional[CommitInfo]:
        """Get the last commit that touched a specific file."""
        if not self._is_git_repo or not self._repo:
            return None

        try:
            rel_path = os.path.relpath(file_path, self._workspace_path).replace("\\", "/")
            commits = list(self._repo.iter_commits(paths=rel_path, max_count=1))
            if commits:
                c = commits[0]
                return CommitInfo(
                    hash=c.hexsha,
                    short_hash=c.hexsha[:7],
                    author=str(c.author),
                    date=c.committed_datetime,
                    message=c.message.strip().split("\n")[0],
                )
        except Exception as e:
            logger.debug(f"Git file history error for {file_path}: {e}")

        return None

    # ──────────────────────────────────────────────────────────────────────────
    # CHANGE REPORT (for document generation)
    # ──────────────────────────────────────────────────────────────────────────

    def generate_change_report(self, since_ref: Optional[str] = None) -> ChangeReport:
        """
        Generate a change report suitable for document sections.

        Provides structured data about what changed, for use in
        status reports, release notes, etc.
        """
        report = ChangeReport()

        if not self._is_git_repo:
            report.changes_since = "N/A (not a git repository)"
            return report

        changes = self.get_changed_files_since(since_ref)
        report.changes_since = since_ref or "HEAD (uncommitted)"

        for change in changes:
            file_name = Path(change.file_path).name
            if change.change_type == "added":
                report.files_added.append(file_name)
            elif change.change_type == "modified":
                report.files_modified.append(file_name)
            elif change.change_type == "deleted":
                report.files_deleted.append(file_name)
            report.total_lines_added += change.lines_added
            report.total_lines_removed += change.lines_removed

        report.recent_commits = self.get_recent_commits(5)
        return report

    # ──────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ──────────────────────────────────────────────────────────────────────────

    def _abs_path(self, rel_path: str) -> str:
        """Convert relative git path to absolute."""
        return os.path.join(self._workspace_path, rel_path.replace("/", os.sep))

    @staticmethod
    def _diff_change_type(diff) -> str:
        """Convert git diff type to our change type."""
        if diff.new_file:
            return "added"
        elif diff.deleted_file:
            return "deleted"
        elif diff.renamed:
            return "renamed"
        else:
            return "modified"


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON ACCESS
# ══════════════════════════════════════════════════════════════════════════════

_tracker: Optional[GitTracker] = None


def get_git_tracker(workspace_path: Optional[str] = None) -> GitTracker:
    """Get or create the git tracker singleton."""
    global _tracker

    if _tracker is None:
        if workspace_path:
            _tracker = GitTracker(workspace_path)
        else:
            _tracker = GitTracker(".")
    return _tracker
