"""
tests/test_progress.py – Unit tests for core/progress.py.

Tests are isolated: each test creates a fresh ProgressTracker() instance
instead of touching the module-level singleton, so tests cannot interfere.
Module-level convenience functions (new_job, emit, …) are tested separately
via the singleton in TestModuleLevelFunctions.
"""

from __future__ import annotations

import threading
import time


from core.progress import (
    ProgressTracker,
    fail_job,
    finish_job,
    emit,
    get_progress_snapshot,
    new_job,
)


# ── Job lifecycle ─────────────────────────────────────────────────────────────

class TestJobLifecycle:
    def test_new_job_returns_string_id(self):
        t = ProgressTracker()
        jid = t.new_job("test_op", "ctx")
        assert isinstance(jid, str)
        assert len(jid) == 8

    def test_new_job_status_is_running(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        snap = t.get_snapshot(jid)
        assert snap is not None
        assert snap["status"] == "running"

    def test_emit_records_event(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "scan", "Scanning…", 20)
        snap = t.get_snapshot(jid)
        assert snap["current_percent"] == 20
        last = snap["events"][-1]
        assert last["stage"] == "scan"
        assert last["message"] == "Scanning…"
        assert last["percent"] == 20

    def test_multiple_emits_advance_percent(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        for pct in (10, 30, 60, 90):
            t.emit(jid, "s", "msg", pct)
        assert t.get_snapshot(jid)["current_percent"] == 90

    def test_finish_job_marks_completed(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "scan", "half", 50)
        t.finish_job(jid, "All done")
        snap = t.get_snapshot(jid)
        assert snap["status"] == "completed"
        assert snap["current_percent"] == 100
        assert snap["final_message"] == "All done"

    def test_fail_job_marks_failed(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "scan", "scanning", 30)
        t.fail_job(jid, "COM error")
        snap = t.get_snapshot(jid)
        assert snap["status"] == "failed"
        assert snap["final_message"] == "COM error"
        # percent stays at last emitted value
        assert snap["current_percent"] == 30

    def test_get_snapshot_unknown_returns_none(self):
        t = ProgressTracker()
        assert t.get_snapshot("nonexistent-id") is None

    def test_emit_unknown_job_is_noop(self):
        t = ProgressTracker()
        t.emit("bad-id", "stage", "msg", 10)  # must not raise

    def test_finish_unknown_job_is_noop(self):
        t = ProgressTracker()
        t.finish_job("bad-id", "done")  # must not raise

    def test_fail_unknown_job_is_noop(self):
        t = ProgressTracker()
        t.fail_job("bad-id", "error")  # must not raise


# ── to_dict structure ─────────────────────────────────────────────────────────

class TestToDict:
    _REQUIRED_KEYS = {
        "job_id", "operation", "context", "status",
        "current_percent", "elapsed_s", "final_message", "events",
    }

    def test_snapshot_has_all_keys(self):
        t = ProgressTracker()
        jid = t.new_job("scan_and_preview", "/my/workspace")
        t.emit(jid, "init", "Starting…", 5)
        snap = t.get_snapshot(jid)
        assert self._REQUIRED_KEYS.issubset(snap.keys())

    def test_operation_and_context_preserved(self):
        t = ProgressTracker()
        jid = t.new_job("my_op", "my_ctx")
        snap = t.get_snapshot(jid)
        assert snap["operation"] == "my_op"
        assert snap["context"] == "my_ctx"

    def test_elapsed_s_is_non_negative(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        time.sleep(0.01)
        snap = t.get_snapshot(jid)
        assert snap["elapsed_s"] >= 0.0

    def test_event_has_elapsed_s(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "scan", "msg", 10)
        snap = t.get_snapshot(jid)
        assert "elapsed_s" in snap["events"][-1]

    def test_job_id_in_snapshot_matches(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        snap = t.get_snapshot(jid)
        assert snap["job_id"] == jid


# ── Percent clamping ──────────────────────────────────────────────────────────

class TestPercentClamping:
    def test_above_100_clamped(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "s", "msg", 150)
        assert t.get_snapshot(jid)["current_percent"] == 100

    def test_below_0_clamped(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "s", "msg", -10)
        assert t.get_snapshot(jid)["current_percent"] == 0

    def test_exactly_100_accepted(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "s", "msg", 100)
        assert t.get_snapshot(jid)["current_percent"] == 100

    def test_exactly_0_accepted(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.emit(jid, "s", "msg", 0)
        assert t.get_snapshot(jid)["current_percent"] == 0


# ── Event buffer eviction (cap = 50) ─────────────────────────────────────────

class TestEventBufferEviction:
    def test_buffer_capped_at_50(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        for i in range(60):
            t.emit(jid, "s", f"evt {i}", i % 100)
        snap = t.get_snapshot(jid)
        assert len(snap["events"]) == 50

    def test_buffer_keeps_latest_events(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        for i in range(55):
            t.emit(jid, "s", f"evt {i}", 0)
        messages = [e["message"] for e in t.get_snapshot(jid)["events"]]
        assert "evt 54" in messages   # latest kept
        assert "evt 0" not in messages  # oldest evicted

    def test_under_50_all_kept(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        for i in range(20):
            t.emit(jid, "s", f"evt {i}", 0)
        assert len(t.get_snapshot(jid)["events"]) == 20


# ── list_jobs ─────────────────────────────────────────────────────────────────

class TestListJobs:
    def test_list_all_jobs_contains_created(self):
        t = ProgressTracker()
        jid1 = t.new_job("op1")
        jid2 = t.new_job("op2")
        ids = [j["job_id"] for j in t.list_jobs()]
        assert jid1 in ids
        assert jid2 in ids

    def test_filter_running(self):
        t = ProgressTracker()
        jid1 = t.new_job("op1")
        jid2 = t.new_job("op2")
        t.finish_job(jid2, "done")
        running = t.list_jobs(status="running")
        assert all(j["status"] == "running" for j in running)
        ids = [j["job_id"] for j in running]
        assert jid1 in ids
        assert jid2 not in ids

    def test_filter_completed(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.finish_job(jid, "done")
        completed = t.list_jobs(status="completed")
        assert any(j["job_id"] == jid for j in completed)

    def test_filter_failed(self):
        t = ProgressTracker()
        jid = t.new_job("op")
        t.fail_job(jid, "err")
        failed = t.list_jobs(status="failed")
        assert any(j["job_id"] == jid for j in failed)

    def test_filter_with_no_match_returns_empty(self):
        t = ProgressTracker()
        t.new_job("op")  # running, not completed
        assert t.list_jobs(status="completed") == []

    def test_no_filter_returns_all_statuses(self):
        t = ProgressTracker()
        jid1 = t.new_job("op1")
        jid2 = t.new_job("op2")
        t.finish_job(jid1, "done")
        t.fail_job(jid2, "err")
        all_jobs = t.list_jobs()
        statuses = {j["status"] for j in all_jobs}
        assert "completed" in statuses
        assert "failed" in statuses


# ── TTL eviction ──────────────────────────────────────────────────────────────

class TestTTLEviction:
    def test_expired_done_job_evicted_on_new_job(self):
        t = ProgressTracker()
        t._TTL_SECONDS = 0.02   # 20 ms TTL for this test instance
        jid = t.new_job("op")
        t.finish_job(jid, "done")
        time.sleep(0.05)
        t.new_job("op2")        # triggers _evict_expired
        assert t.get_snapshot(jid) is None

    def test_running_job_not_evicted_even_after_ttl(self):
        t = ProgressTracker()
        t._TTL_SECONDS = 0.02
        jid = t.new_job("op")
        t.emit(jid, "s", "still running", 50)
        time.sleep(0.05)
        t.new_job("op2")
        assert t.get_snapshot(jid) is not None  # still present


# ── Job cap eviction ──────────────────────────────────────────────────────────

class TestJobCapEviction:
    def test_cap_evicts_oldest_completed_job(self):
        t = ProgressTracker()
        t._MAX_JOBS = 4
        done_ids = []
        for i in range(4):
            jid = t.new_job(f"op{i}")
            t.finish_job(jid, "done")
            done_ids.append(jid)
        # 5th job creation triggers cap check (4 >= 4) → should evict one done job
        t.new_job("op_trigger")
        evicted = sum(1 for jid in done_ids if t.get_snapshot(jid) is None)
        assert evicted >= 1

    def test_running_jobs_not_evicted_at_cap(self):
        t = ProgressTracker()
        t._MAX_JOBS = 3
        running_ids = []
        for i in range(3):
            jid = t.new_job(f"running{i}")
            running_ids.append(jid)
        # All slots full with running jobs; new job cannot evict running ones
        # (no done jobs to remove) — new job is still added (cap is soft for running)
        t.new_job("extra")
        # All running jobs should still be present
        for jid in running_ids:
            assert t.get_snapshot(jid) is not None


# ── Thread safety ─────────────────────────────────────────────────────────────

class TestThreadSafety:
    def test_concurrent_emits_no_errors(self):
        t = ProgressTracker()
        jid = t.new_job("concurrent_op")
        errors: list = []

        def _emit_many() -> None:
            try:
                for i in range(25):
                    t.emit(jid, "s", f"msg {i}", i % 100)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_emit_many) for _ in range(4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        assert not errors
        snap = t.get_snapshot(jid)
        assert snap is not None

    def test_concurrent_new_jobs_unique_ids(self):
        t = ProgressTracker()
        ids: list = []
        lock = threading.Lock()

        def _create() -> None:
            jid = t.new_job("op")
            with lock:
                ids.append(jid)

        threads = [threading.Thread(target=_create) for _ in range(20)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        assert len(ids) == len(set(ids))  # all unique


# ── Module-level singleton functions ─────────────────────────────────────────

class TestModuleLevelFunctions:
    """Test the convenience functions that delegate to the global singleton."""

    def test_new_job_returns_string(self):
        jid = new_job("module_op", "ctx")
        assert isinstance(jid, str)

    def test_emit_then_snapshot(self):
        jid = new_job("emit_test")
        emit(jid, "scan", "scanning", 15)
        snap = get_progress_snapshot(jid)
        assert snap is not None
        assert snap["current_percent"] == 15

    def test_finish_sets_completed(self):
        jid = new_job("finish_test")
        finish_job(jid, "All good")
        snap = get_progress_snapshot(jid)
        assert snap["status"] == "completed"

    def test_fail_sets_failed(self):
        jid = new_job("fail_test")
        fail_job(jid, "something broke")
        snap = get_progress_snapshot(jid)
        assert snap["status"] == "failed"

    def test_snapshot_unknown_returns_none(self):
        assert get_progress_snapshot("totally-unknown-xyz") is None
