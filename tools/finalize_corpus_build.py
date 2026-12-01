"""Wait for both initial corpus jobs, retry unfinished charts once, then audit.

This supervisor owns an independent OS lock and writes progress for the expanded
level 17-20 manifest. It never changes source rasters or weakens extraction
checks. The common worker has four bounded network attempts per URL. A retained
retry checkpoint prevents an accidental second retry pass on normal restarts.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.database_paths import database_path

PROJECT = Path(__file__).resolve().parents[1]
CORPUS = PROJECT / "corpus"
LOGS = CORPUS / "logs"
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
TERMINAL = {"complete", "completed", "complete_with_failures", "finished", "finished_with_failures", "failed", "supervisor_failed", "worker_failed", "runner_failed", "limited", "interrupted"}


def now() -> str:
    return datetime.now(timezone(timedelta(hours=9))).isoformat()


def read(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        if default is not None:
            return default
        raise


def save(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp-{os.getpid()}")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for attempt in range(8):
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ByteLock:
    """Nonblocking OS lock; no stale-file deletion or PID-based lock override."""
    def __init__(self, path: Path):
        self.path, self.handle = path, None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.handle = handle
        return True

    def close(self) -> None:
        if self.handle is None:
            return
        self.handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self.handle.close()
            self.handle = None


def lock_available(path: Path) -> bool:
    lock = ByteLock(path)
    available = lock.acquire()
    lock.close()
    return available


def process_state(pid: Any, expected_started: str | None = None) -> dict[str, Any]:
    """Read-only Windows API probe. Never uses os.kill(pid, 0) on Windows."""
    if type(pid) is not int or pid <= 0:
        return {"pid": pid, "alive": False, "reason": "no_valid_pid"}
    if os.name != "nt":
        return {"pid": pid, "alive": Path(f"/proc/{pid}").exists(), "method": "procfs"}
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        error = ctypes.get_last_error()
        return {"pid": pid, "alive": False if error == 87 else None, "winerror": error}
    try:
        exit_code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return {"pid": pid, "alive": None, "winerror": ctypes.get_last_error()}
        result: dict[str, Any] = {"pid": pid, "alive": exit_code.value == 259, "exit_code": exit_code.value, "method": "Windows GetExitCodeProcess"}
        if expected_started:
            created, ended, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
            kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME))
            if kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(ended), ctypes.byref(kernel_time), ctypes.byref(user_time)):
                created_unix = ((created.dwHighDateTime << 32) + created.dwLowDateTime) / 10_000_000 - 11_644_473_600
                try:
                    expected_unix = datetime.fromisoformat(expected_started).timestamp()
                except ValueError:
                    expected_unix = None
                if expected_unix is not None and created_unix > expected_unix + 60:
                    result.update({"alive": False, "reason": "pid_reused_after_expected_job"})
        return result
    finally:
        kernel.CloseHandle(handle)


def manifest_snapshot() -> dict[str, Any]:
    manifest = read(CORPUS / "manifest.json")
    rows = manifest.get("charts", [])
    counts: Counter[str] = Counter()
    by_level: dict[str, Counter[str]] = defaultdict(Counter)
    unfinished: list[dict[str, Any]] = []
    for row in rows:
        key = row["chart_key"]
        if not key or Path(key).name != key or "/" in key or "\\" in key:
            raise ValueError("Unsafe chart key in manifest")
        path = CORPUS / "status" / (key + ".json")
        try:
            marker = read(path)
            status = marker.get("status", "unknown")
        except FileNotFoundError:
            marker, status = {}, "pending"
        except (OSError, ValueError):
            marker, status = {}, "unreadable_status"
        counts[status] += 1
        by_level[str(row["integer_level"])][status] += 1
        if status != "success":
            unfinished.append({"chart_key": key, "integer_level": row["integer_level"], "shard": row["shard"], "status": status, "status_record": marker})
    return {"manifest_sha256": sha256(CORPUS / "manifest.json"), "total_charts": len(rows), "counts": dict(counts), "counts_by_level": {level: dict(found) for level, found in sorted(by_level.items())}, "recorded_success": counts["success"], "recorded_incomplete": len(rows) - counts["success"], "counts_are_recorded_status_not_deep_verification": True, "unfinished": unfinished}


class Supervisor:
    def __init__(self, args: argparse.Namespace):
        self.args, self.started = args, time.monotonic()
        self.state: dict[str, Any] = {"schema_version": "1.0.0", "status": "running", "phase": "waiting_for_initial_jobs", "pid": os.getpid(), "started_at_kst": now(), "python": sys.executable, "scope": "All manifest chart difficulties with integer source levels 17, 18, 19 or 20", "retry_policy": "One additional common-worker pass over the expanded manifest; existing successful hashes are skipped; common fetch retries are bounded to four attempts per URL.", "human_review_completed": False, "difficulty_prediction_validated": False}
        self.last_snapshot: dict[str, Any] = {}
        self.children: list[subprocess.Popen] = []

    def publish(self, phase: str | None = None) -> dict[str, Any]:
        if phase is not None and phase != self.state["phase"]:
            print(json.dumps({"phase": phase, "at_kst": now()}, ensure_ascii=True), flush=True)
            self.state["phase"] = phase
        snapshot = manifest_snapshot()
        self.last_snapshot = snapshot
        self.state.update({key: value for key, value in snapshot.items() if key != "unfinished"})
        self.state.update({"updated_at_kst": now(), "elapsed_seconds": round(time.monotonic() - self.started, 3)})
        save(CORPUS / "progress-all.json", self.state)
        return snapshot

    def pause(self) -> None:
        time.sleep(self.args.interval)

    def initial_jobs_finished(self) -> bool:
        progress = read(CORPUS / "progress.json", {})
        summary = read(CORPUS / "build-summary.json", {})
        main_pid = summary.get("pid", progress.get("pid", self.args.main_supervisor_pid))
        main = process_state(main_pid, summary.get("started_at_kst", progress.get("started_at_kst")))
        summary_terminal = summary.get("status") in TERMINAL
        main_finished = main["alive"] is False or summary_terminal
        main_lock_free = lock_available(CORPUS / "supervisor.lock")
        original_workers = progress.get("workers", summary.get("workers", []))
        worker_states = [process_state(worker.get("pid"), progress.get("started_at_kst")) for worker in original_workers]
        workers_gone = all(worker["alive"] is False for worker in worker_states)
        worker_locks_free = all(lock_available(CORPUS / f"worker-{shard}.lock") for shard in range(3))
        level20 = read(CORPUS / "status/level20-summary.json", {})
        level20_terminal = level20.get("status") in TERMINAL
        level20_process = process_state(level20.get("pid"), level20.get("started_at_kst"))
        level20_workers = [process_state(worker.get("pid"), level20.get("started_at_kst")) for worker in level20.get("workers", [])]
        level20_lock_free = lock_available(CORPUS / "level20.lock")
        level20_gone = level20_process["alive"] is False and all(worker["alive"] is False for worker in level20_workers)
        self.state["initial_jobs"] = {"main_supervisor": main, "main_summary_status": summary.get("status"), "main_lock_free": main_lock_free, "original_workers": worker_states, "worker_locks_free": worker_locks_free, "level20_status": level20.get("status"), "level20_process": level20_process, "level20_workers": level20_workers, "level20_lock_free": level20_lock_free}
        return main_finished and main_lock_free and workers_gone and worker_locks_free and level20_terminal and level20_gone and level20_lock_free

    def wait_initial(self) -> None:
        while True:
            finished = self.initial_jobs_finished()
            self.publish("waiting_for_initial_jobs")
            if finished:
                return
            self.pause()

    def retry_pass(self) -> None:
        checkpoint_path = CORPUS / "finalize-retry-state.json"
        checkpoint = read(checkpoint_path, {})
        manifest_hash = sha256(CORPUS / "manifest.json")
        if checkpoint and checkpoint.get("manifest_sha256") != manifest_hash:
            raise ValueError("Retry checkpoint belongs to a different manifest; it is preserved for review")
        if checkpoint.get("status") == "finished":
            self.state["retry_pass"] = checkpoint
            return
        if not checkpoint:
            snapshot = self.publish("retrying_unfinished_once")
            save(CORPUS / "retry-before.json", {"captured_at_kst": now(), **snapshot})
            checkpoint = {"schema_version": "1.0.0", "status": "running", "started_at_kst": now(), "manifest_sha256": manifest_hash, "workers": []}
            save(checkpoint_path, checkpoint)
        handles = []
        processes: dict[int, subprocess.Popen] = {}
        try:
            for shard in range(3):
                worker = next((worker for worker in checkpoint["workers"] if worker["shard"] == shard), None)
                if worker:
                    # A retained record means that shard was launched once.
                    # Wait on a surviving child; never automatically relaunch it.
                    if not worker.get("pid"):
                        raise RuntimeError(f"Retry shard {shard} has an ambiguous launch checkpoint; refusing a duplicate pass")
                    continue
                worker = {"shard": shard, "status": "launching", "started_at_kst": now()}
                checkpoint["workers"].append(worker)
                save(checkpoint_path, checkpoint)
                stdout = (LOGS / f"retry-worker-{shard}.out.log").open("a", encoding="utf-8")
                stderr = (LOGS / f"retry-worker-{shard}.err.log").open("a", encoding="utf-8")
                handles.extend([stdout, stderr])
                command = [sys.executable, "-u", str(PROJECT / "tools/build_corpus.py"), "worker", "--shard", str(shard)]
                process = subprocess.Popen(command, cwd=PROJECT, stdout=stdout, stderr=stderr, creationflags=FLAGS)
                self.children.append(process)
                processes[shard] = process
                worker.update({"pid": process.pid, "status": "running", "stdout": str(stdout.name), "stderr": str(stderr.name), "command": command})
                save(checkpoint_path, checkpoint)
            while True:
                all_finished = True
                for worker in checkpoint["workers"]:
                    process = processes.get(worker["shard"])
                    if process is not None:
                        exit_code = process.poll()
                        alive = exit_code is None
                        worker["exit_code"] = exit_code
                    else:
                        alive = process_state(worker["pid"], worker["started_at_kst"])["alive"] is not False
                    if alive:
                        all_finished = False
                    else:
                        worker["status"] = "exited"
                        worker.setdefault("finished_at_kst", now())
                checkpoint["updated_at_kst"] = now()
                save(checkpoint_path, checkpoint)
                self.state["retry_pass"] = checkpoint
                self.publish("retrying_unfinished_once")
                if all_finished and all(lock_available(CORPUS / f"worker-{shard}.lock") for shard in range(3)):
                    break
                self.pause()
            checkpoint.update({"status": "finished", "finished_at_kst": now()})
            save(checkpoint_path, checkpoint)
            self.state["retry_pass"] = checkpoint
        finally:
            for handle in handles:
                handle.close()

    def run_stage(self, script: str, arguments: list[str], phase: str) -> dict[str, Any]:
        log_path = LOGS / ("all-" + script + ".log")
        command = [sys.executable, "-u", str(PROJECT / "tools" / script), *arguments]
        stage: dict[str, Any] = {"status": "running", "started_at_kst": now(), "command": command, "log": str(log_path)}
        self.state.setdefault("finalization", {})[script] = stage
        with log_path.open("a", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=PROJECT, stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS)
            self.children.append(process)
            stage["pid"] = process.pid
            while True:
                exit_code = process.poll()
                stage["exit_code"] = exit_code
                self.publish(phase)
                if exit_code is not None:
                    break
                self.pause()
        stage.update({"status": "passed" if stage["exit_code"] == 0 else "failed", "finished_at_kst": now()})
        return stage

    def finish(self) -> None:
        merge_lock = database_path(CORPUS / "corpus.sqlite").with_suffix(".merge.lock")
        while not lock_available(merge_lock):
            self.publish("waiting_for_other_merge")
            self.pause()
        self.run_stage("merge_corpus_db.py", [], "merging_final_snapshot")
        self.run_stage("verify_corpus.py", ["--deep", "--verify-source-hashes", "--require-complete"], "verifying_final_snapshot")
        snapshot = self.publish("finalizing_summary")
        verification = read(CORPUS / "verification.json", {})
        merge = read(CORPUS / "build-report.json", {})
        expected_hash = snapshot["manifest_sha256"]
        verification_fresh = verification.get("manifest_sha256") == expected_hash
        merge_fresh = merge.get("manifest_sha256") == expected_hash
        self.state["verification"] = {"fresh_manifest": verification_fresh, "summary": verification.get("summary"), "manifest_error_count": verification.get("manifest_error_count"), "path": "corpus/verification.json"}
        self.state["database"] = {"fresh_manifest": merge_fresh, "included": merge.get("included"), "rejected": merge.get("excluded"), "sqlite_integrity": merge.get("sqlite_integrity"), "path": "corpus/corpus.sqlite"}
        unresolved = {record["chart_key"]: record for record in snapshot["unfinished"]}
        if verification_fresh:
            for record in verification.get("charts", []):
                if record.get("verification_status") != "verified":
                    unresolved.setdefault(record["chart_key"], {"chart_key": record["chart_key"]})["verification"] = record
        if merge_fresh:
            for record in merge.get("excluded", []):
                unresolved.setdefault(record["chart_key"], {"chart_key": record["chart_key"]})["database_rejection"] = record
        save(CORPUS / "failure-queue.json", {"schema_version": "1.0.0", "captured_at_kst": now(), "manifest_sha256": expected_hash, "unresolved_count": len(unresolved), "records": list(unresolved.values()), "prior_failures": "corpus/retry-before.json", "automatic_retry_passes": 1})
        complete = (verification_fresh and merge_fresh and verification.get("summary", {}).get("complete") is True and merge.get("included") == snapshot["total_charts"] and snapshot["recorded_success"] == snapshot["total_charts"] and not unresolved and all(stage["exit_code"] == 0 for stage in self.state["finalization"].values()))
        self.state.update({"status": "complete" if complete else "finished_with_failures", "phase": "finished", "finished_at_kst": now(), "unresolved_count": len(unresolved), "failure_queue": "corpus/failure-queue.json"})
        self.publish()
        save(CORPUS / "build-summary-all.json", self.state)

    def run(self) -> int:
        snapshot = self.publish()
        if snapshot["total_charts"] != self.args.expected_total:
            raise ValueError(f"Expected expanded manifest with {self.args.expected_total} charts, found {snapshot['total_charts']}")
        from verify_corpus import validate_manifest
        audit, _ = validate_manifest(read(CORPUS / "manifest.json"))
        if audit.error_count:
            raise ValueError("Expanded manifest validation failed: " + json.dumps(audit.errors[:5]))
        if self.args.once:
            self.initial_jobs_finished()
            self.state["status"] = "snapshot_only"
            self.publish("snapshot_only")
            print(json.dumps({"status": "snapshot_only", "total_charts": self.state["total_charts"], "counts": self.state["counts"], "initial_jobs": self.state["initial_jobs"]}, ensure_ascii=True), flush=True)
            return 0
        if not (CORPUS / "finalize-retry-state.json").exists():
            self.wait_initial()
        self.retry_pass()
        self.finish()
        return 0 if self.state["status"] == "complete" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-supervisor-pid", type=int, default=39532)
    parser.add_argument("--expected-total", type=int, default=1922)
    parser.add_argument("--interval", type=int, default=25, choices=range(20, 31))
    parser.add_argument("--once", action="store_true", help="Validate manifest and write one progress snapshot; do not wait, retry, merge or verify.")
    args = parser.parse_args()
    LOGS.mkdir(parents=True, exist_ok=True)
    lock = ByteLock(CORPUS / "finalizer-all.lock")
    if not lock.acquire():
        raise SystemExit("An expanded-corpus finalizer already holds the OS lock")
    supervisor = Supervisor(args)
    try:
        return supervisor.run()
    except BaseException:
        supervisor.state.update({"status": "supervisor_failed", "phase": "failed", "finished_at_kst": now(), "error": traceback.format_exc()})
        try:
            supervisor.publish()
        except Exception:
            supervisor.state["progress_snapshot_error"] = traceback.format_exc()
        save(CORPUS / "build-summary-all.json", supervisor.state)
        raise
    finally:
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
