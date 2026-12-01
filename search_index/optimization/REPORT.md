# Search candidate pruning: measured result

The same 1,904-chart source snapshot was used before and after. No corpus files or source transcriptions were changed.

## What changed

1. Intersect every query gram at its exact relative onset position, starting with the rarest gram. Reuse repeated gram lookups within the query.
2. Before source decoding, read only candidate onset rows and reject incompatible range, rhythm, strict hold state or per-interval speed.
3. Run the unchanged precise comparator and evidence builder only for surviving candidates. End-only hold events and knob context remain in the final check. No result cache or timing quantization is used.

## Full-corpus timing

Legacy: one serial run per query. Optimized: five serial runs per query; median below. OS cache not flushed. Query loading, CLI startup and JSON serialization excluded; source decoding and evidence construction included.

| Query | Legacy seconds | Optimized seconds | Speedup | Legacy decoded charts | Optimized decoded charts | Matches |
|---|---:|---:|---:|---:|---:|---:|
| r43-three-cycles | 28.6140 | 0.0518 | 552.2x | 1504 | 1 | 1 |
| r43-two-cycles | 29.8783 | 0.2393 | 124.9x | 1720 | 11 | 12 |
| r34-two-cycles | 24.4993 | 0.9005 | 27.2x | 1349 | 48 | 89 |

## Candidate reduction

| Query | Initial gram positions | All grams aligned | After numeric/state filters | Feature rows read | Final precise comparisons |
|---|---:|---:|---:|---:|---:|
| r43-three-cycles | 3977 | 67 | 1 | 737 | 1 |
| r43-two-cycles | 7774 | 412 | 12 | 3295 | 12 |
| r34-two-cycles | 3363 | 171 | 89 | 1366 | 89 |

## Correctness and cost

- All returned evidence equals the prior results: every source event, timestamp, state, speed, knob context and provenance field. No non-integral timestamps were rounded during comparison.
- 24 tests passed, including partial migration/resume, snapshots, changed/deleted sources, end-only releases, serialized thirds and nearby endpoints.
- All 12 real-sample queries equal exhaustive onset enumeration after pruning (15 charts, 4/8/16-onset queries). The oracle shares the final precise predicate; separate semantic tests cover that predicate.
- Feature backfill: 36.986 s, 1,307,715 onset rows; DB 476,860,416 -> 533,020,672 bytes (+56.16 MB decimal). Sources and source generation remain unchanged.
- Full CLI process for r43-three-cycles: 0.278–0.456 s over three launches, including startup, query loading, JSON serialization and output capture.
- Short/common queries or many true matches still require more work. This is measured performance for these queries and this snapshot, not a universal latency guarantee.

## Files and reproduction

- `search_index/search.py`: aligned gram intersections and final comparison.
- `search_index/features.py`: versioned onset columns, safe backfill and necessary-condition filters.
- `search_index/index.py`: atomic feature updates with imported chart data.
- `search_index/tests/test_optimization.py`: equivalence, pruning and migration regression tests.
- `before.json`, `after.json`: serial measurements, full-evidence digests, snapshot digest and per-stage counts.
- `index-build.json`, `cli-smoke.json`, `samples-audit/report.json`: migration, CLI and exhaustive-audit receipts.

```powershell
python -m search_index optimize
python -m search_index query --chart 1177-mxm --start 5:0 --end 5:3 --slower --beat-tolerance 0.00001
python -m unittest discover -s search_index/tests -v
python -m search_index.measure_optimization --phase before --repeats 1
python -m search_index.measure_optimization --phase after --repeats 5
```

The last two commands intentionally require the frozen source snapshot and submitted query timings used by the saved Last Resort result files. The original long fractional shell argument was serialized to fewer digits; the benchmark reuses those exact recorded times.

## Environment

```json
{
  "python": "3.9.7 (default, Sep 16 2021, 16:59:28) [MSC v.1916 64 bit (AMD64)]",
  "sqlite": "3.36.0",
  "platform": "Windows-10-10.0.26200-SP0",
  "processor": "AMD64 Family 25 Model 33 Stepping 0, AuthenticAMD",
  "logical_cpus": 12,
  "clock": "time.perf_counter"
}
```
