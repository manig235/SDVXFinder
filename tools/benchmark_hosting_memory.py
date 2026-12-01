"""Read-only search benchmark under a Windows Job Object memory ceiling.

The ceiling applies to process committed memory, not to a whole 2 GiB VM.
SQLite mmap is disabled and its page cache is bounded; OS file cache is external.
No dependencies outside the Python standard library are required.
"""
import argparse
import ctypes
from ctypes import wintypes as w
from datetime import datetime, timezone
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIB = 1024 * 1024


class MemoryCounters(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
            "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
            "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]


class BasicLimit(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong), ("LimitFlags", w.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD),
                ("SchedulingClass", w.DWORD)]


class IOCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class ExtendedLimit(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", BasicLimit), ("IoInfo", IOCounters)] + [
        (name, ctypes.c_size_t) for name in (
            "ProcessMemoryLimit", "JobMemoryLimit", "PeakProcessMemoryUsed", "PeakJobMemoryUsed")]


def win_api():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    kernel.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                w.DWORD, ctypes.c_void_p]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
    return kernel, psapi


def checked(value):
    if not value:
        raise ctypes.WinError(ctypes.get_last_error())
    return value


def memory(handle=None):
    kernel, psapi = win_api()
    counters = MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    checked(psapi.GetProcessMemoryInfo(handle or kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb))
    return {"working_set": counters.WorkingSetSize, "private_commit": counters.PrivateUsage,
            "lifetime_peak_working_set": counters.PeakWorkingSetSize,
            "lifetime_peak_private_commit": counters.PeakPagefileUsage}


class Sampler:
    def __init__(self):
        self.stop = threading.Event()
        self.peak = memory()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def sample(self):
        for key, value in memory().items():
            self.peak[key] = max(value, self.peak[key])

    def run(self):
        while not self.stop.wait(0.01):
            self.sample()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join()
        self.sample()


def emit(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def worker(args):
    # Parent attaches the hard memory limit before releasing this gate.
    if sys.stdin.readline().strip() != "start":
        raise RuntimeError("missing parent start gate")
    if args.probe:
        try:
            bytearray(128 * MIB)
        except MemoryError:
            emit({"event": "probe", "allocation_rejected": True})
            return
        raise AssertionError("64 MiB job limit did not reject a 128 MiB allocation")
    from search_index.index import connect, load_chart, stats
    from search_index.features import feature_status
    from search_index.model import digest, explicit_chart
    from search_index.search import search

    db = connect(args.db, readonly=True)
    db.execute("PRAGMA cache_size=-16384")
    db.execute("PRAGMA mmap_size=0")
    db.execute("PRAGMA temp_store=FILE")
    db.execute("BEGIN")
    source = load_chart(db, "1177-mxm")
    explicit, end = explicit_chart("R34R34", step=1 / 3, bpm=252, duration=2)
    cases = [
        ("source-3beats", source, 16, 19, {"slower": True}),
        ("source-2beats-mirror", source, 16, 18, {"slower": True, "mirror": True}),
        ("explicit-6inputs", explicit, 0, end, {"slower": True}),
    ]
    for name, sequence, options in (
        ("stairs-4inputs", "A B C D", {"mirror": True}),
        ("repeat-4inputs-relaxed", "A B A B", {"mirror": True, "hold_mode": "relaxed"}),
        ("pair-2inputs-relaxed", "A B", {"mirror": True, "hold_mode": "relaxed"}),
        ("single-input-speed-filter", "A", {"mirror": True, "slower": True}),
        ("single-input-relaxed", "A", {"mirror": True, "hold_mode": "relaxed"}),
    ):
        chart, finish = explicit_chart(sequence, step=0.25, bpm=240)
        cases.append((name, chart, 0, finish, options))
    cases = cases[:3] if args.case == "typical" else [c for c in cases if c[0] == args.case]
    emit({"event": "environment", "python": sys.version, "platform": platform.platform(),
          "sqlite": sqlite3.sqlite_version, "stats": stats(db), "features": feature_status(db),
          "catalog_sha256": digest([list(r) for r in db.execute(
              "SELECT chart_key,sha256 FROM charts ORDER BY chart_key")]),
          "cache_kib": db.execute("PRAGMA cache_size").fetchone()[0],
          "mmap_bytes": db.execute("PRAGMA mmap_size").fetchone()[0],
          "memory_bytes": memory()})
    try:
        for cycle in range(args.cycles):
            for name, chart, start, finish, options in cases:
                # Common short searches run once; repeats assess retention on normal queries.
                if cycle and name not in ("source-3beats", "source-2beats-mirror", "explicit-6inputs"):
                    continue
                gc.collect()
                before = memory()
                emit({"event": "start", "case": name, "cycle": cycle})
                began = time.perf_counter()
                try:
                    with Sampler() as sample:
                        result = search(db, chart, start, finish, limit=20,
                                        beat_tolerance=1e-5, **options)
                        # Include UTF-8 JSON encoding in measured peak, as an API must do this.
                        body = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                        result_hash = digest(result["results"])
                        response_bytes = len(body)
                        metrics = result["metrics"]
                        del body, result
                    gc.collect()
                    emit({"event": "case", "case": name, "cycle": cycle,
                          "elapsed_including_serialization_seconds": time.perf_counter() - began,
                          "metrics": metrics, "results_sha256": result_hash,
                          "response_bytes": response_bytes, "before_bytes": before,
                          "sampled_peak_bytes": sample.peak, "after_gc_bytes": memory()})
                except MemoryError:
                    emit({"event": "case_failed", "case": name, "cycle": cycle, "reason": "MemoryError"})
                    raise
        emit({"event": "complete", "memory_bytes": memory()})
    finally:
        db.close()


def launch(args, label, budget_mib, cycles=1, probe=False, case="typical"):
    kernel, _ = win_api()
    job = checked(kernel.CreateJobObjectW(None, None))
    limits = ExtendedLimit()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    if budget_mib:
        limits.BasicLimitInformation.LimitFlags |= 0x100  # PROCESS_MEMORY
        limits.ProcessMemoryLimit = budget_mib * MIB
    checked(kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
    verified = ExtendedLimit()
    checked(kernel.QueryInformationJobObject(job, 9, ctypes.byref(verified), ctypes.sizeof(verified), None))
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", "--db", str(args.db),
               "--cycles", str(cycles), "--case", case] + (["--probe"] if probe else [])
    log_path = args.output / (label + ".jsonl")
    error_path = args.output / (label + ".stderr.txt")
    started = time.monotonic()
    timed_out = False
    monitored_peak = {}
    try:
        with log_path.open("w", encoding="utf-8") as log, error_path.open("w", encoding="utf-8") as err:
            child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=err,
                                     cwd=str(ROOT), text=True)
            try:
                checked(kernel.AssignProcessToJobObject(job, w.HANDLE(int(child._handle))))
                child.stdin.write("start\n")
                child.stdin.close()
                while child.poll() is None:
                    try:
                        for key, value in memory(w.HANDLE(int(child._handle))).items():
                            monitored_peak[key] = max(value, monitored_peak.get(key, 0))
                    except OSError:
                        pass  # Process may finish between poll and counter read.
                    if time.monotonic() - started > args.timeout:
                        child.kill()
                        timed_out = True
                        break
                    time.sleep(0.1)
                code = child.wait()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    finally:
        kernel.CloseHandle(job)
    events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line]
    record = {"label": label, "process_commit_limit_bytes": verified.ProcessMemoryLimit,
              "exit_code": code, "timed_out": timed_out,
              "elapsed_seconds": time.monotonic() - started,
              "parent_monitored_peak_bytes": monitored_peak, "events": events}
    emit({"run": label, "exit_code": code, "timed_out": timed_out,
          "completed_cases": sum(e["event"] == "case" for e in events)})
    return record


def summarize(report, output):
    measured = [r for r in report["runs"] if r["label"].startswith("bounded-")]
    def peak(run, key):
        values = [run.get("parent_monitored_peak_bytes", {}).get(key, 0)]
        for event in run["events"]:
            values.append(event.get("sampled_peak_bytes", {}).get(key, 0))
            values.append(event.get("memory_bytes", {}).get(key, 0))
        return max(values)
    summary = {
        "max_observed_private_commit_bytes": max(peak(r, "lifetime_peak_private_commit") for r in measured),
        "max_observed_working_set_bytes": max(peak(r, "lifetime_peak_working_set") for r in measured),
        "timeout_workloads": [r["label"] for r in measured if r["timed_out"]],
        "failed_without_timeout": [r["label"] for r in measured if r["exit_code"] and not r["timed_out"]],
    }
    bounded = next(r for r in measured if r["label"] == "bounded-typical")
    repeated = [e for e in bounded["events"] if e["event"] == "case"]
    summary["typical_repeat_results_stable"] = len(repeated) == 9 and all(
        len({e["results_sha256"] for e in repeated if e["case"] == name}) == 1
        for name in {e["case"] for e in repeated})
    summary["typical_post_gc_private_commit_bytes"] = [e["after_gc_bytes"]["private_commit"] for e in repeated]
    report["summary"] = summary
    lines = ["# 2GB 호스팅을 위한 검색 메모리 평가", "",
        "Windows에서 검색 프로세스의 private commit을 **1,024 MiB로 강제 제한**했다. "
        "2 GiB 서버 중 나머지 1 GiB는 OS·웹 서버·파일 캐시 예산으로 남기는 가정이다. "
        "실제 2GB Linux VM 전체 메모리 제한 실험은 아니다.", "",
        "64 MiB 제한 프로세스의 128 MiB 할당이 MemoryError로 거부되는지 먼저 검사했다. "
        "SQLite cache는 연결당 16 MiB, mmap은 0, temp_store는 FILE로 설정했다. "
        "동시 검색은 1개, 결과는 20개이며 UTF-8 JSON 직렬화도 측정에 포함했다.", "",
        "## 데이터와 검증", "",
        "- snapshot: `snapshot.sqlite`, {:,}바이트.".format(report["snapshot_bytes"]),
        "- SHA256: `{}`.".format(report["snapshot_sha256"])]
    environment = next(e for e in bounded["events"] if e["event"] == "environment")
    lines.extend([
        "- {:,}채보 / {:,}입력 타점 / generation {}. 전체 corpus 1,922개와 구분한다.".format(
            environment["stats"]["charts"], environment["stats"]["onsets"], environment["stats"]["generation"]),
        "- Python {}, SQLite {}.".format(environment["python"].split()[0], environment["sqlite"]),
        "- 일반 검색 3종의 제한 유무 결과 동일: {}. 3회 반복 결과 동일: {}.".format(
            report.get("all_3_typical_cases_equal"), summary["typical_repeat_results_stable"]), "",
        "## 관측 결과", "",
        "메모리는 OS native lifetime peak 값이다. 일반 검색은 같은 프로세스로 3회씩 반복했다. "
        "나머지는 검색별 새 프로세스로 실행했고 설정된 시간 제한을 넘으면 종료했다. "
        "시간 제한으로 끝난 검색의 메모리 값은 중단 시점까지 관측된 값이다.", "",
        "| 검색 | 상태 | 시간(초) | 최대 private commit(MiB) | 최대 working set(MiB) |",
        "|---|---|---:|---:|---:|"])
    for run in measured:
        completed = [e for e in run["events"] if e["event"] == "case"]
        if run["label"] == "bounded-typical":
            for name in dict.fromkeys(e["case"] for e in completed):
                events = [e for e in completed if e["case"] == name]
                seconds = statistics.median(e["elapsed_including_serialization_seconds"] for e in events)
                lines.append("| {} (3회 중앙값) | 완료 | {:.3f} | {:.1f} | {:.1f} |".format(name, seconds,
                    max(e["sampled_peak_bytes"]["lifetime_peak_private_commit"] for e in events) / MIB,
                    max(e["sampled_peak_bytes"]["lifetime_peak_working_set"] for e in events) / MIB))
        else:
            state = "시간 제한으로 중단" if run["timed_out"] else "완료" if run["exit_code"] == 0 else "실패"
            seconds = completed[0]["elapsed_including_serialization_seconds"] if completed else run["elapsed_seconds"]
            lines.append("| {} | {} | {:.3f} | {:.1f} | {:.1f} |".format(
                run["label"].removeprefix("bounded-"), state, seconds,
                peak(run, "lifetime_peak_private_commit") / MIB,
                peak(run, "lifetime_peak_working_set") / MIB))
    lines.extend(["", "최대 private commit: **{:.1f} MiB**, working set: **{:.1f} MiB**.".format(
        summary["max_observed_private_commit_bytes"] / MIB,
        summary["max_observed_working_set_bytes"] / MIB), "",
        "## 해석과 운영 조건", "",
        "- 관측한 검색 프로세스 메모리는 2GB 구성에서 시험할 여유가 있다. "
        "OS·HTTP 서버를 포함한 전체 적합성과 모든 검색의 완주는 미검증이다.",
        "- 짧고 흔한 배열의 처리 시간은 별개다. 결과 20개여도 후보 전체를 검사하므로 "
        "결과 개수 제한만으로 처리 시간을 제한할 수 없다.",
        "- 검색 worker 1개, 동시 검색 1개로 시작하고 대기 수와 검색 시간에 상한을 둔다. "
        "프로세스 증가 시 메모리 사용량은 미측정이다.",
        "- OS 파일 캐시는 프로세스 제한 바깥이다. OS 캐시를 비우지 않았고, "
        "저가 공유 CPU·ARM·Linux의 속도는 이 PC와 다를 수 있다.",
        "- 실제 2GB Linux VM/cgroup에서는 HTTP 부하와 총메모리를 측정해야 한다. "
        "데이터 수집·갱신·DB 구축은 이번 측정 범위 밖이다.", "",
        "원시값: `report.json`과 각 `*.jsonl`. 재현 스크립트: "
        "`tools/benchmark_hosting_memory.py`. 원래 검색 DB와 검색 알고리즘은 변경하지 않았다.", "",
        "재실행: `python tools/benchmark_hosting_memory.py --output benchmarks/hosting-memory-new-run`. "
        "출력 폴더가 이미 있으면 덮어쓰지 않는다. `--timeout` 기본값은 검색별 프로세스 60초다.", ""])
    (output / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "search_index/index.sqlite")
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks/hosting-memory-2026-10-24")
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--case", default="typical")
    parser.add_argument("--summarize", action="store_true", help="regenerate REPORT.md from an existing report")
    args = parser.parse_args()
    if args.summarize:
        summarize(json.loads((args.output / "report.json").read_text(encoding="utf-8")), args.output)
        return
    if os.name != "nt":
        parser.error("this benchmark enforces a Windows Job Object limit; run a Linux cgroup test separately")
    if args.worker:
        worker(args)
        return
    args.output.mkdir(parents=True, exist_ok=False)
    # Stable SQLite backup: never write or checkpoint the active source database.
    from tools.database_paths import database_path, sqlite_uri
    original_path = database_path(args.db)
    snapshot_path = args.output / "snapshot.sqlite"
    original = sqlite3.connect(sqlite_uri(original_path), uri=True)
    snapshot = sqlite3.connect(snapshot_path)
    try:
        original.backup(snapshot)
    finally:
        snapshot.close()
        original.close()
    args.db = snapshot_path.resolve()
    snapshot_hash = hashlib.sha256()
    with snapshot_path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * MIB), b""):
            snapshot_hash.update(block)
    report = {"created_at_utc": datetime.now(timezone.utc).isoformat(),
              "source_db": str(original_path.relative_to(ROOT)),
              "snapshot_bytes": snapshot_path.stat().st_size,
              "snapshot_sha256": snapshot_hash.hexdigest(),
              "target_vm_bytes": 2048 * MIB, "app_budget_bytes": 1024 * MIB,
              "workload_timeout_seconds": args.timeout,
              "reserved_for_os_web_and_file_cache_bytes": 1024 * MIB,
              "scope": "one sequential search process; includes JSON serialization; no HTTP stack",
              "limitations": ["Windows process private commit cap, not a 2 GiB physical Linux VM",
                              "OS file cache is outside the process ceiling; no cold-cache guarantee",
                              "Not a concurrency, full-web-service, ARM, or update/build benchmark"],
              "runs": []}
    plans = [("limit-probe", 64, 1, True, "typical"),
             ("bounded-typical", 1024, 3, False, "typical"),
             ("baseline-typical", 0, 1, False, "typical")]
    plans.extend(("bounded-" + case, 1024, 1, False, case) for case in (
        "single-input-speed-filter", "stairs-4inputs", "repeat-4inputs-relaxed",
        "pair-2inputs-relaxed", "single-input-relaxed"))
    for label, budget, cycles, probe, case in plans:
        run = launch(args, label, budget, cycles, probe, case)
        report["runs"].append(run)
        (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if probe and (run["exit_code"] or not any(e.get("allocation_rejected") for e in run["events"])):
            raise RuntimeError("memory limit verification failed")
    bounded = {e["case"]: e for e in report["runs"][1]["events"] if e["event"] == "case" and e["cycle"] == 0}
    baseline = {e["case"]: e for e in report["runs"][2]["events"] if e["event"] == "case"}
    report["comparison"] = {name: {"same_results": bounded[name]["results_sha256"] == baseline[name]["results_sha256"],
                                   "same_match_count": bounded[name]["metrics"]["matches_before_limit"] == baseline[name]["metrics"]["matches_before_limit"]}
                            for name in bounded.keys() & baseline.keys()}
    report["all_3_typical_cases_equal"] = len(report["comparison"]) == 3 and all(
        all(v.values()) for v in report["comparison"].values())
    report["bounded_workloads_completed"] = [r["label"] for r in report["runs"]
        if r["label"].startswith("bounded-") and any(e["event"] == "complete" for e in r["events"])]
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summarize(report, args.output)
    emit({"report": str(args.output / "report.json"), "all_3_typical_cases_equal": report["all_3_typical_cases_equal"]})


if __name__ == "__main__":
    main()
