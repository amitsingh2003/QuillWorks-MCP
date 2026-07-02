"""
tools/remote_repo_tools.py – Remote GitHub repository scanning.

Lets the AI generate documents for any public GitHub URL, not just the
current workspace.

Pipeline:
    1. Validate URL (GitHub HTTPS only).
    2. Try Repomix CLI first (`npx repomix --remote <url> --compress`).
       Repomix performs AST folding + secret scrubbing locally and emits
       a single packed file we can feed to the existing scan pipeline.
    3. If Repomix is unavailable, fall back to `git clone --depth=1`
       into a temp dir and reuse the local `scan_workspace_impl`.
    4. Apply the same Headroom-BM25 compression + offload pipeline as
       local scans so token usage stays bounded.

The cloned/packed data lives under:
    ~/.ms-word-mcp/remote/<sha1(url)>/
and is reused (mtime-checked) on repeat calls within REMOTE_CACHE_TTL_HOURS.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

REMOTE_CACHE_DIR = Path.home() / ".ms-word-mcp" / "remote"
REMOTE_CACHE_TTL_HOURS = 24

# Permissive GitHub URL pattern. Also accepts owner/repo shorthand.
_GH_URL_RE = re.compile(
    r"^https?://(www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_GH_SHORT_RE = re.compile(r"^([\w.-]+)/([\w.-]+)$")

# ── SSRF / DNS-rebinding guard ────────────────────────────────────────────────

def _is_private_ip(addr: str) -> bool:
    """Return True if *addr* is a loopback, private, link-local, or reserved address."""
    try:
        ip = ipaddress.ip_address(addr)
        return (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        return True  # Unparseable → treat as unsafe


def _assert_github_resolves_to_public_ip(hostname: str = "github.com") -> Optional[str]:
    """
    Resolve *hostname* and verify every returned address is a public IP.

    Returns an error string if the check fails, or None if the hostname is safe.
    This prevents DNS-rebinding attacks where a local resolver maps github.com
    to a private/internal IP so that the git/Repomix call reaches internal infra.
    """
    try:
        results = socket.getaddrinfo(hostname, 443, proto=socket.IPPROTO_TCP)
        addrs = {r[4][0] for r in results}
        for addr in addrs:
            if _is_private_ip(addr):
                return (
                    f"DNS-rebinding detected: {hostname!r} resolved to "
                    f"{addr!r} which is a private/reserved address. "
                    "Request blocked to prevent SSRF."
                )
    except OSError as exc:
        return f"DNS resolution failed for {hostname!r}: {exc}"
    return None


def _normalize_repo_url(url: str) -> Optional[str]:
    """Return canonical https://github.com/owner/repo URL, or None if invalid."""
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    m = _GH_URL_RE.match(url)
    if m:
        owner, repo = m.group(2), m.group(3)
        return f"https://github.com/{owner}/{repo}"
    m2 = _GH_SHORT_RE.match(url)
    if m2:
        return f"https://github.com/{m2.group(1)}/{m2.group(2)}"
    return None


def _cache_key(url: str) -> str:
    return hashlib.sha1(url.lower().encode("utf-8")).hexdigest()[:16]


def _cache_dir_for(url: str) -> Path:
    d = REMOTE_CACHE_DIR / _cache_key(url)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _is_fresh(path: Path, ttl_hours: int = REMOTE_CACHE_TTL_HOURS) -> bool:
    if not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < (ttl_hours * 3600)


# ── Repomix detection ─────────────────────────────────────────────────────────

def _which(cmd: str) -> Optional[str]:
    """Locate an executable on PATH; respects .cmd/.exe on Windows."""
    return shutil.which(cmd)


def _has_repomix() -> bool:
    return _which("repomix") is not None or _which("npx") is not None


def _has_git() -> bool:
    return _which("git") is not None


# ── Repomix execution ─────────────────────────────────────────────────────────

def _run_repomix_remote(url: str, out_path: Path) -> Tuple[bool, str]:
    """
    Pack a remote repo with Repomix.

    Returns (success, message_or_stderr).
    """
    return _run_repomix(["--remote", url], out_path)


def _run_repomix_local(local_path: Path, out_path: Path) -> Tuple[bool, str]:
    """Pack a local directory with Repomix (used by P2a opt-in mode)."""
    return _run_repomix([str(local_path)], out_path)


def _run_repomix(target_args: list[str], out_path: Path) -> Tuple[bool, str]:
    """Shared Repomix runner — `target_args` is either a path or [--remote, url]."""
    cmd_base = _which("repomix")
    if cmd_base:
        cmd = [cmd_base]
    else:
        npx = _which("npx")
        if not npx:
            return False, "neither repomix nor npx is on PATH"
        cmd = [npx, "--yes", "repomix"]

    cmd += list(target_args) + [
        "--style", "json",
        "--compress",
        "--remove-comments",
        "--output", str(out_path),
    ]

    logger.info("running repomix: %s", " ".join(cmd))
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "repomix timed out after 180s"
    except FileNotFoundError as exc:
        return False, f"repomix launch failed: {exc}"

    if res.returncode != 0:
        tail = (res.stderr or res.stdout or "").strip().splitlines()[-10:]
        return False, "repomix exited %d: %s" % (res.returncode, " | ".join(tail))

    if not out_path.exists() or out_path.stat().st_size == 0:
        return False, "repomix produced no output file"
    return True, "ok"


def _git_clone_shallow(url: str, dest: Path) -> Tuple[bool, str]:
    """git clone --depth=1 --single-branch <url> <dest>."""
    git = _which("git")
    if not git:
        return False, "git is not on PATH"
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    cmd = [git, "clone", "--depth=1", "--single-branch", url, str(dest)]
    logger.info("running %s", " ".join(cmd))
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=180, check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "git clone timed out after 180s"
    if res.returncode != 0:
        tail = (res.stderr or res.stdout or "").strip().splitlines()[-10:]
        return False, "git exited %d: %s" % (res.returncode, " | ".join(tail))
    return True, "ok"


# ── Repomix output → WorkspaceData ────────────────────────────────────────────

def _repomix_json_to_workspace(packed_path: Path, repo_url: str) -> str:
    """
    Convert Repomix --style json output into the same JSON shape that
    `scan_workspace` produces, so all downstream tools work unchanged.
    """
    try:
        data = json.loads(packed_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        return json.dumps({"error": f"repomix output unreadable: {exc}"})

    files_raw = data.get("files") or {}
    # Repomix v1 schema: {"files": {"path/a.py": "content...", ...}}
    if isinstance(files_raw, list):
        # Some versions emit a list of {path, content}
        iter_items = ((it.get("path", ""), it.get("content", "")) for it in files_raw)
    elif isinstance(files_raw, dict):
        iter_items = files_raw.items()
    else:
        iter_items = []

    files_out = []
    for path, content in iter_items:
        if not path:
            continue
        norm = path.replace("\\", "/")
        name = norm.rsplit("/", 1)[-1]
        ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        files_out.append({
            "path": norm,
            "name": name,
            "extension": ext,
            "size": len(content or ""),
            "content": content or "",
        })

    project = repo_url.rstrip("/").rsplit("/", 1)[-1]
    workspace_blob = {
        "workspace_path": f"remote://{repo_url}",
        "project_name": project,
        "total_files": len(files_out),
        "scanned_files": len(files_out),
        "files": files_out,
        "_source": {
            "type": "remote",
            "url": repo_url,
            "packer": "repomix",
        },
    }
    return json.dumps(workspace_blob, indent=2)


# ── Public impl ───────────────────────────────────────────────────────────────

async def scan_remote_repo_impl(
    repo_url: str,
    query: str = "",
    refresh: bool = False,
) -> str:
    """
    Scan a remote GitHub repository and return WorkspaceData JSON.

    Args:
        repo_url:  GitHub URL ("https://github.com/owner/repo") or
                   shorthand ("owner/repo"). Only public github.com URLs
                   are accepted.
        query:     Optional topic for BM25 scoring during compression.
        refresh:   If True, ignore on-disk cache and re-fetch.

    Returns:
        WorkspaceData JSON, optionally compressed + offloaded by the
        same pipeline used for local scans.
    """
    url = _normalize_repo_url(repo_url)
    if not url:
        return json.dumps({
            "error": "invalid repo_url",
            "hint": "expected 'https://github.com/<owner>/<repo>' or '<owner>/<repo>'",
        })

    # SSRF / DNS-rebinding guard: resolve github.com and reject if it maps to
    # a private/internal IP.  This prevents a compromised local DNS resolver
    # from redirecting the clone/Repomix call to internal infrastructure.
    ssrf_err = _assert_github_resolves_to_public_ip("github.com")
    if ssrf_err:
        logger.warning("scan_remote_repo: SSRF guard triggered — %s", ssrf_err)
        return json.dumps({"error": ssrf_err})

    cache = _cache_dir_for(url)
    packed = cache / "repomix.json"
    workspace_json_cache = cache / "workspace.json"

    raw_workspace_json: Optional[str] = None
    used_backend = "unknown"

    # Use cached workspace JSON if fresh
    if not refresh and _is_fresh(workspace_json_cache):
        try:
            raw_workspace_json = workspace_json_cache.read_text(encoding="utf-8")
            used_backend = "cache"
        except OSError:
            raw_workspace_json = None

    if raw_workspace_json is None:
        loop = asyncio.get_running_loop()

        # Strategy 1: Repomix
        if _has_repomix():
            ok, msg = await loop.run_in_executor(
                None, _run_repomix_remote, url, packed
            )
            if ok:
                raw_workspace_json = _repomix_json_to_workspace(packed, url)
                used_backend = "repomix"
            else:
                logger.info("repomix failed (%s); falling back to git clone", msg)

        # Strategy 2: git clone + local scan
        if raw_workspace_json is None:
            if not _has_git():
                return json.dumps({
                    "error": "neither Repomix nor git is installed",
                    "hint": (
                        "install Repomix (`npm i -g repomix`) for fast remote "
                        "packing, or install git for the fallback path."
                    ),
                })
            clone_dir = cache / "clone"
            ok, msg = await loop.run_in_executor(
                None, _git_clone_shallow, url, clone_dir
            )
            if not ok:
                return json.dumps({"error": f"clone failed: {msg}"})

            # Reuse local scanner; disable its own compress/offload so we
            # apply the pipeline once at the end.
            from tools.workspace_tools import _scan_workspace_internal
            raw_workspace_json = await _scan_workspace_internal(str(clone_dir))
            used_backend = "git+local-scan"

        # Persist for reuse
        try:
            workspace_json_cache.write_text(raw_workspace_json, encoding="utf-8")
        except OSError as exc:
            logger.debug("could not persist workspace cache: %s", exc)

    # Apply unified compression + offload
    try:
        from cache.scan_compression import compress_scan_response
        raw_workspace_json = compress_scan_response(
            raw_workspace_json, query=query or None
        )
    except Exception as exc:
        logger.debug("remote-scan compression skipped: %s", exc)

    # Stamp backend metadata onto compressed payload (best-effort)
    try:
        obj = json.loads(raw_workspace_json)
        if isinstance(obj, dict):
            obj.setdefault("_source", {})
            obj["_source"].update({
                "type": "remote",
                "url": url,
                "backend": used_backend,
                "cached_at": time.time(),
            })
            raw_workspace_json = json.dumps(obj, indent=2)
    except (ValueError, TypeError):
        pass

    try:
        from core.offload import offload_payload
        raw_workspace_json = offload_payload(
            raw_workspace_json, tool_name="scan_remote_repo"
        )
    except Exception as exc:
        logger.debug("remote-scan offload skipped: %s", exc)

    return raw_workspace_json


# ── Diagnostics ───────────────────────────────────────────────────────────────

def remote_scan_status() -> dict:
    """Return availability + cache stats. Useful for health_check."""
    files = list(REMOTE_CACHE_DIR.glob("*/workspace.json")) if REMOTE_CACHE_DIR.exists() else []
    total = sum(f.stat().st_size for f in files)
    return {
        "repomix_available": _has_repomix(),
        "git_available": _has_git(),
        "cached_repos": len(files),
        "cache_total_kb": round(total / 1024, 1),
        "cache_dir": str(REMOTE_CACHE_DIR),
        "ttl_hours": REMOTE_CACHE_TTL_HOURS,
    }
