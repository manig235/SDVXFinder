# 4R32L1 search and timing

Scope: 1,904 indexed charts, source generation 2291. No mirrored lane mapping. Strict button/hold conditions. All result JSON files preserve source events and uncertainty.

## Search latency

Five serial searches per case; median search-function time. Includes source decoding and evidence construction. Excludes CLI startup, query chart loading and JSON serialization. OS cache not flushed. No result cache.

| Query | Matches | Full charts decoded | Seed positions | Aligned sequence positions | After numeric/state filters | Median seconds |
|---|---:|---:|---:|---:|---:|---:|
| single-any-speed | 174 | 123 | 3792 | 372 | 174 | 2.4601 |
| repeat-any-speed | 23 | 19 | 763 | 46 | 23 | 0.4177 |
| single-slower-than-circumzenith | 209 | 132 | 3792 | 372 | 209 | 2.5884 |
| repeat-slower-than-circumzenith | 28 | 19 | 763 | 46 | 28 | 0.4085 |

Explicit sequence queries use uniform 0.25-quarter-beat spacing and allow uniform beat scaling; their BPM 120 is only a query parameter, not a claimed song tempo. Chart-range queries instead use the recorded Circumzenith Arc events at quarter beats 371–372 / 371–373 and filter every real input interval for slower speed. These query/end boundaries differ at source serialization precision, so their hit counts are not simple subset counts. No source timestamps were quantized or replaced.

## Verified reference and slower examples

The indexed Circumzenith Arc MXM transcription contains 4R32L1 at measure 93 offset 3, measure 94 offset 0 and measure 94 offset 3. The first two form 12 continuous inputs. BPM is 191; spacing is approximately 1/6 quarter beat (24th notes), about 52.36 ms per input. Original left-knob connection activity is present. This is a BT/FX compound-input staircase, not a verified difficulty ranking.

| Song | Difficulty/level | Start | Inputs | Interval ms | Slower than reference | Knob activity |
|---|---|---|---|---:|---:|---|
| CLOUDS FLYER -sdvx edit- | MXM 17 | measure 41 +0.0 quarter beats | 4R32L1 x2 | 84.746 | 38.2% | none in returned span |
| Almandite | MXM 18 | measure 22 +0.0 quarter beats | 4R32L1 x2 | 72.464 | 27.7% | none in returned span |
| Everlasting Message | GRV 19 | measure 101 +0.0 quarter beats | 4R32L1 x2 | 65.217 | 19.7% | none in returned span |

The three examples appear in both the explicit 12-input search and the actual-reference slower search. Their current local source SHA256 was checked against the indexed source SHA. All source review states remain pending_user.

Raw results: single-any-speed.json, repeat-any-speed.json, single-slower-than-circumzenith.json, repeat-slower-than-circumzenith.json. Timing trials and environment: benchmark.json. Candidate summaries/source hashes: summary.json.

Example commands from the project root:

```powershell
python -m search_index query --sequence '4R32L1' --beat-tolerance '0.00001' --limit 0
python -m search_index query --sequence '4R32L14R32L1' --beat-tolerance '0.00001' --limit 0
python -m search_index query --chart 2327-mxm --start 93:3 --end 94:1 --slower --beat-tolerance '0.00001' --limit 0
```

## BPM-based speed display (user feedback, 2026-10-24)

Speed comparisons now lead with the equivalent BPM for sixteenth-note spacing. For uniform Nth notes: equivalent BPM = original BPM * N / 16. Original song BPM/rhythm and raw seconds remain distinct. Uneven intervals and tempo changes retain a range rather than a mean.

Reference: Circumzenith Arc MXM, 191 BPM 24ths = 286.5 BPM sixteenths.

| Song | Difficulty | Start (quarter-beat offset) | Original rhythm | Equivalent sixteenth BPM | Repeats |
|---|---|---|---|---:|---:|
| 凌天滅狐 | MXM 19 | 57 +1 | 190 BPM 24ths | 285.0 | 2 |
| 神凪 | EXH 18 | 37 +2 | 185 BPM 24ths | 277.5 | 2 |
| アンチグラビティ・ガール | MXM 18 | 14 +1 | 178 BPM 24ths | 267.0 | 2 |
| Apex of the World | NABLA 18 | 5 +2 | 169 BPM 24ths | 253.5 | 2 |
| Continuous Moment | MXM 17 | 26 +2 | 154 BPM 24ths | 231.0 | 2 |
| cyanotype | MXM 18 | 34 +2 | 175 BPM 24ths | 262.5 | 1 |
| graduation | MXM 18 | 33 +1 | 170 BPM 24ths | 255.0 | 1 |
| pique | MXM 18 | 60 +2.5 | 162 BPM 24ths | 243.0 | 1 |

Both repeated and single-pattern examples were rechecked against their saved source SHA256, button sequence, hold overlap and 24th-note gaps. The source raster transcriptions remain pending human review. Details: intermediate-24ths.json.
