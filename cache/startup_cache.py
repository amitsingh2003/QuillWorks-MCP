"""
cache/startup_cache.py – Fast startup state restoration.

Persists the RAG index to disk on shutdown and restores on startup,
avoiding full re-computation on cold starts.

Storage backend:
  - Primary: LMDB (memory-mapped, ACID, no Windows file-locking issues)
  - Fallback: pickle files (if LMDB unavailable)

Each RAG field is stored as a separate LMDB key for partial/lazy loading.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import pickle
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

_DATA_HOME = Path.home() / ".ms-word-mcp"
_LMDB_BASE_DIR = _DATA_HOME / ".cache" / "lmdb_state"
_LEGACY_CACHE_DIR = _DATA_HOME / ".cache" / "state"
_MAX_AGE_HOURS = 24  # State older than this is discarded
_MAP_SIZE = 256 * 1024 * 1024  # 256 MB max LMDB size (grows lazily)

# LMDB keys for each stored field
_KEY_FORMAT    = b"format"     # format version marker — absent → legacy pickle
_KEY_CHECKSUM  = b"checksum"   # SHA-256 of all field bytes (hex string)
_KEY_TIMESTAMP = b"timestamp"
_KEY_N_DOCS    = b"n_docs"
_KEY_CHUNKS    = b"chunks"
_KEY_VOCAB     = b"vocab"
_KEY_IDF       = b"idf"
_KEY_VECTORS   = b"vectors"
_KEY_DF        = b"df"

# Current serialisation format.  Bump this whenever the schema changes so that
# old entries are automatically discarded rather than partially loaded.
_FORMAT_JSON_V1 = b"json_v1"

# ── Safe JSON helpers ─────────────────────────────────────────────────────────

def _json_default(obj: Any) -> Any:
    """Encode dataclass instances as plain dicts for JSON serialisation."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        d = dataclasses.asdict(obj)
        d["__dataclass__"] = type(obj).__name__
        return d
    raise TypeError(f"Object of type {type(obj).__name__!r} is not JSON serialisable")


def _json_object_hook(obj: dict) -> Any:
    """Decode dataclass dicts back into typed objects."""
    marker = obj.get("__dataclass__")
    if marker == "Chunk":
        from cache.rag_engine import Chunk
        obj = {k: v for k, v in obj.items() if k != "__dataclass__"}
        return Chunk(**obj)
    return obj


def _encode(value: Any) -> bytes:
    """Serialise *value* to UTF-8 JSON bytes (safe; no code execution on load)."""
    return json.dumps(value, default=_json_default, separators=(",", ":")).encode("utf-8")


def _decode(data: bytes) -> Any:
    """Deserialise UTF-8 JSON bytes back to a Python value."""
    return json.loads(data.decode("utf-8"), object_hook=_json_object_hook)


def _vectors_to_json(vectors: list) -> bytes:
    """Serialise List[Dict[int, float]] — JSON requires string keys, so convert."""
    encoded = [{str(k): v for k, v in d.items()} for d in vectors]
    return _encode(encoded)


def _vectors_from_json(data: bytes) -> list:
    """Deserialise List[Dict[int, float]] — convert string keys back to int."""
    raw = _decode(data)
    return [{int(k): v for k, v in d.items()} for d in raw]


def _lmdb_dir_for_workspace(workspace_path: str = "") -> Path:
    """Return a workspace-specific LMDB directory to avoid multi-process conflicts."""
    import hashlib
    if not workspace_path:
        return _LMDB_BASE_DIR / "default"
    path_hash = hashlib.md5(workspace_path.encode()).hexdigest()[:12]
    return _LMDB_BASE_DIR / f"ws_{path_hash}"


def _open_lmdb_env(workspace_path: str = ""):
    """
    Open (or create) the LMDB environment with a 3-second timeout.

    lmdb.open(lock=True) blocks indefinitely when another process holds the lock.
    Running it on a daemon thread lets us abort after 3 s and fall back to None
    (startup cache simply skipped) rather than hanging the entire server.
    """
    try:
        import lmdb
        import threading as _threading

        lmdb_dir = _lmdb_dir_for_workspace(workspace_path)
        lmdb_dir.mkdir(parents=True, exist_ok=True)

        result: list = []
        exc_holder: list = []

        def _do_open() -> None:
            try:
                env = lmdb.open(
                    str(lmdb_dir),
                    map_size=_MAP_SIZE,
                    max_dbs=0,
                    subdir=True,
                    lock=True,
                    readahead=False,
                    meminit=False,
                )
                result.append(env)
            except Exception as e:
                exc_holder.append(e)

        t = _threading.Thread(target=_do_open, daemon=True)
        t.start()
        t.join(3.0)

        if result:
            return result[0]
        if exc_holder:
            raise exc_holder[0]
        # Timed out — another process holds the lock; skip startup cache this session
        logger.warning("LMDB open timed out (lock held by another process) — startup cache skipped")
        return None
    except Exception as exc:
        logger.debug("LMDB unavailable: %s", exc)
        return None


class StartupCache:
    """
    Persist and restore RAG index state for instant cold starts.

    On shutdown: serialize RAG index chunks + vectors to LMDB.
    On startup: restore from LMDB instead of re-computing from files.
    """

    @classmethod
    def save_rag_state(cls, rag_engine) -> bool:
        """
        Persist current RAG engine state to LMDB.

        Returns:
            True if saved successfully, False otherwise.
        """
        try:
            idx = rag_engine._index
            if not idx or idx.n_docs == 0:
                logger.debug("StartupCache: no RAG state to save (empty index)")
                return False

            workspace_path = getattr(rag_engine, '_workspace_path', '') or ''
            env = _open_lmdb_env(workspace_path)
            if env is None:
                return cls._save_pickle_fallback(rag_engine)

            # Serialise each field as JSON (never pickle — eliminates code-execution
            # risk if the cache directory is written to by another process).
            field_bytes = {
                _KEY_TIMESTAMP: _encode(time.time()),
                _KEY_N_DOCS:    _encode(idx.n_docs),
                _KEY_CHUNKS:    _encode(idx.chunks),
                _KEY_VOCAB:     _encode(idx.vocab),
                _KEY_IDF:       _encode(dict(idx.idf)),
                _KEY_VECTORS:   _vectors_to_json(idx.vectors),
                _KEY_DF:        _encode(dict(idx.df)),
            }

            # Compute a SHA-256 over all field bytes so we can detect tampering
            # or corruption on load without deserialising anything first.
            digest_input = b"".join(field_bytes[k] for k in sorted(field_bytes))
            checksum = hashlib.sha256(digest_input).hexdigest().encode("ascii")

            total_bytes = 0
            with env.begin(write=True) as txn:
                txn.put(_KEY_FORMAT, _FORMAT_JSON_V1)
                txn.put(_KEY_CHECKSUM, checksum)
                for key, value in field_bytes.items():
                    txn.put(key, value)
                    total_bytes += len(value)

            env.close()

            size_kb = total_bytes / 1024
            logger.info(
                "StartupCache: saved RAG state to LMDB (%d chunks, %.1f KB)",
                idx.n_docs,
                size_kb,
            )
            return True

        except Exception as exc:
            logger.warning("StartupCache: LMDB save failed: %s", exc)
            return cls._save_pickle_fallback(rag_engine)

    @classmethod
    def _save_pickle_fallback(cls, rag_engine) -> bool:
        """JSON-based fallback serialisation when LMDB is unavailable.

        Despite the legacy name (kept for call-site compatibility), this method
        now writes JSON, never pickle.  The old .pkl file is not written;
        any pre-existing .pkl is left on disk but will be discarded on load.
        """
        try:
            idx = rag_engine._index
            if not idx or idx.n_docs == 0:
                return False

            _LEGACY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            state_file     = _LEGACY_CACHE_DIR / "rag_state.json"
            checksum_file  = _LEGACY_CACHE_DIR / "rag_state.json.sha256"

            # Serialise every field as JSON (no code execution on load).
            # vectors has int keys — _vectors_to_json converts them to strings.
            state_bytes = _encode({
                "timestamp": time.time(),
                "n_docs":    idx.n_docs,
                "chunks":    idx.chunks,          # Chunk dataclasses → dicts via _json_default
                "vocab":     idx.vocab,
                "idf":       dict(idx.idf),
                # vectors stored separately to handle int-keyed dicts
            })
            vectors_bytes = _vectors_to_json(idx.vectors)
            df_bytes      = _encode(dict(idx.df))

            # Single checksum over all three blobs so any tampering is detected.
            digest_input = state_bytes + vectors_bytes + df_bytes
            checksum = hashlib.sha256(digest_input).hexdigest()

            # Write atomically: checksum first so a partial write is detectable.
            checksum_file.write_text(checksum, encoding="utf-8")
            state_file.write_bytes(state_bytes + b"\n" + vectors_bytes + b"\n" + df_bytes)

            logger.info("StartupCache: saved RAG state via JSON fallback")
            return True
        except Exception as exc:
            logger.warning("StartupCache: JSON fallback save failed: %s", exc)
            return False

    @classmethod
    def load_rag_state(cls, rag_engine) -> bool:
        """
        Restore RAG engine state from LMDB (or pickle fallback).

        Returns:
            True if restored successfully, False if cache is missing/stale/corrupt.
        """
        workspace_path = getattr(rag_engine, '_workspace_path', '') or ''
        env = _open_lmdb_env(workspace_path)
        if env is not None:
            result = cls._load_from_lmdb(env, rag_engine)
            env.close()
            if result:
                return True

        # Fallback to legacy pickle
        return cls._load_pickle_fallback(rag_engine)

    @classmethod
    def _load_from_lmdb(cls, env, rag_engine) -> bool:
        """Load state from LMDB environment (JSON format only; rejects legacy pickle)."""
        try:
            with env.begin(write=False) as txn:
                # ── Format guard: reject entries written by older pickle code ──
                fmt = txn.get(_KEY_FORMAT)
                if fmt != _FORMAT_JSON_V1:
                    logger.info(
                        "StartupCache: LMDB entry has unknown/missing format %r — "
                        "discarding (will rebuild on next scan)",
                        fmt,
                    )
                    cls._clear_lmdb(env)
                    return False

                # ── Checksum verification before deserialising anything ────────
                stored_checksum = txn.get(_KEY_CHECKSUM)
                data_keys = [
                    _KEY_TIMESTAMP, _KEY_N_DOCS, _KEY_CHUNKS,
                    _KEY_VOCAB, _KEY_IDF, _KEY_VECTORS, _KEY_DF,
                ]
                field_values = {k: txn.get(k) for k in data_keys}
                if any(v is None for v in field_values.values()):
                    logger.info("StartupCache: incomplete LMDB state — discarding")
                    cls._clear_lmdb(env)
                    return False

                digest_input = b"".join(field_values[k] for k in sorted(data_keys))
                actual_checksum = hashlib.sha256(digest_input).hexdigest().encode("ascii")
                if actual_checksum != stored_checksum:
                    logger.warning(
                        "StartupCache: LMDB checksum mismatch — discarding "
                        "(possible corruption or tampering)"
                    )
                    cls._clear_lmdb(env)
                    return False

                # ── Safe JSON deserialisation ─────────────────────────────────
                timestamp = _decode(field_values[_KEY_TIMESTAMP])
                age_hours = (time.time() - timestamp) / 3600

                if age_hours > _MAX_AGE_HOURS:
                    logger.info(
                        "StartupCache: stale LMDB state (%.1f hours old), discarding",
                        age_hours,
                    )
                    cls._clear_lmdb(env)
                    return False

                n_docs  = _decode(field_values[_KEY_N_DOCS])
                chunks  = _decode(field_values[_KEY_CHUNKS])
                vocab   = _decode(field_values[_KEY_VOCAB])
                idf     = _decode(field_values[_KEY_IDF])
                vectors = _vectors_from_json(field_values[_KEY_VECTORS])
                df_raw  = _decode(field_values[_KEY_DF])

            # ── Restore index ─────────────────────────────────────────────────
            from cache.rag_engine import RAGIndex
            from collections import defaultdict

            idx = RAGIndex()
            idx.chunks  = chunks
            idx.n_docs  = n_docs
            idx.vocab   = vocab
            idx.idf     = idf
            idx.vectors = vectors
            idx.df      = defaultdict(int, df_raw)

            rag_engine._index = idx

            logger.info(
                "StartupCache: restored RAG state from LMDB (%d chunks, %.1f hours old)",
                idx.n_docs,
                age_hours,
            )
            return True

        except Exception as exc:
            logger.warning("StartupCache: LMDB load failed: %s", exc)
            return False

    @classmethod
    def _load_pickle_fallback(cls, rag_engine) -> bool:
        """Load RAG state from the JSON fallback file.

        Despite the legacy name (kept for call-site compatibility), this method
        reads the JSON file written by the updated _save_pickle_fallback.

        Migration path for old installs:
          - If rag_state.json exists  → load it safely via JSON.
          - If only rag_state.pkl exists → delete it; return False so the index
            is rebuilt from scratch.  We will never call pickle.loads on it.
        """
        json_state_file    = _LEGACY_CACHE_DIR / "rag_state.json"
        json_checksum_file = _LEGACY_CACHE_DIR / "rag_state.json.sha256"
        legacy_pkl         = _LEGACY_CACHE_DIR / "rag_state.pkl"

        # ── Migration: discard any legacy pickle file silently ────────────────
        if legacy_pkl.exists():
            try:
                legacy_pkl.unlink()
                (_LEGACY_CACHE_DIR / "rag_state.sha256").unlink(missing_ok=True)
                logger.info(
                    "StartupCache: deleted legacy pickle cache — "
                    "index will rebuild from source files"
                )
            except OSError:
                pass

        if not json_state_file.exists():
            logger.debug("StartupCache: no JSON fallback state found")
            return False

        try:
            if not json_checksum_file.exists():
                logger.info("StartupCache: missing JSON checksum — discarding")
                cls.clear()
                return False

            # ── Checksum verification before deserialising anything ───────────
            raw = json_state_file.read_bytes()
            parts = raw.split(b"\n", 2)
            if len(parts) != 3:
                logger.warning("StartupCache: malformed JSON fallback file — discarding")
                cls.clear()
                return False
            state_bytes, vectors_bytes, df_bytes = parts

            expected  = json_checksum_file.read_text(encoding="utf-8").strip()
            actual    = hashlib.sha256(state_bytes + vectors_bytes + df_bytes).hexdigest()
            if actual != expected:
                logger.warning("StartupCache: JSON checksum mismatch — discarding")
                cls.clear()
                return False

            # ── Safe JSON deserialisation ────────────────────────────────────
            state   = _decode(state_bytes)
            vectors = _vectors_from_json(vectors_bytes)
            df_raw  = _decode(df_bytes)

            age_hours = (time.time() - state["timestamp"]) / 3600
            if age_hours > _MAX_AGE_HOURS:
                logger.info("StartupCache: stale JSON state (%.1f hours old)", age_hours)
                cls.clear()
                return False

            from cache.rag_engine import RAGIndex
            from collections import defaultdict

            idx         = RAGIndex()
            idx.chunks  = state["chunks"]
            idx.n_docs  = state["n_docs"]
            idx.vocab   = state["vocab"]
            idx.idf     = state["idf"]
            idx.vectors = vectors
            idx.df      = defaultdict(int, df_raw)

            rag_engine._index = idx

            logger.info(
                "StartupCache: restored from JSON fallback (%d chunks, %.1f hours old)",
                idx.n_docs,
                age_hours,
            )
            return True
        except Exception as exc:
            logger.warning("StartupCache: JSON fallback load failed: %s", exc)
            cls.clear()
            return False

    @classmethod
    def _clear_lmdb(cls, env) -> None:
        """Clear all keys in the LMDB environment."""
        try:
            with env.begin(write=True) as txn:
                cursor = txn.cursor()
                while cursor.first():
                    cursor.delete()
        except Exception:
            pass

    @classmethod
    def clear(cls) -> None:
        """Remove all cached state (LMDB + JSON fallback + legacy pickle)."""
        # Clear LMDB
        env = _open_lmdb_env()
        if env is not None:
            cls._clear_lmdb(env)
            env.close()

        # Clear all fallback cache files (JSON and legacy pickle)
        for name in (
            "rag_state.json",
            "rag_state.json.sha256",
            "rag_state.pkl",
            "rag_state.sha256",
        ):
            try:
                p = _LEGACY_CACHE_DIR / name
                if p.exists():
                    p.unlink()
            except Exception:
                pass

    @classmethod
    def get_info(cls) -> Optional[dict]:
        """Get info about cached state (for diagnostics)."""
        # Try LMDB first
        env = _open_lmdb_env()
        if env is not None:
            try:
                with env.begin(write=False) as txn:
                    raw_ts = txn.get(_KEY_TIMESTAMP)
                    if raw_ts is not None:
                        timestamp = _decode(raw_ts)
                        age_hours = (time.time() - timestamp) / 3600
                        entries = txn.stat()["entries"]
                env.close()
                if raw_ts is not None:
                    return {
                        "backend": "lmdb",
                        "path": str(_LMDB_BASE_DIR),
                        "entries": entries,
                        "age_hours": round(age_hours, 1),
                        "stale": age_hours > _MAX_AGE_HOURS,
                    }
            except Exception:
                try:
                    env.close()
                except Exception:
                    pass
                env.close()

        # Fallback to pickle info
        state_file = _LEGACY_CACHE_DIR / "rag_state.pkl"
        if not state_file.exists():
            return None

        try:
            stat = state_file.stat()
            age_hours = (time.time() - stat.st_mtime) / 3600
            return {
                "backend": "pickle",
                "path": str(state_file),
                "size_kb": round(stat.st_size / 1024, 1),
                "age_hours": round(age_hours, 1),
                "stale": age_hours > _MAX_AGE_HOURS,
            }
        except Exception:
            return None
