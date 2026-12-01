# Daisycutter MXM raster database

ETIA. / MXM / catalog level **19.5** / BPM **191**. The highest difficulty was selected from the complete public song entry on **2026-10-24**. The old level 19 designation is not substituted for the current catalog value.

Sources: [SDVX INDEX chart](https://sdvxindex.com/s/1663/5/), [song metadata](https://sdvxindex.com/song-data/1663xa.json), [independent chart-page metadata](https://sdvx.in/05/05281m.htm). The metadata and 11 original PNG layers are retained in `source/`, with URLs and SHA-256 hashes in `source/manifest.json`.

`full/chart-full.json` processes the complete 151 × 18443 continuous raster, including all 96 printed measures. It stores **253 chip objects, 59 hold objects, 442 slam events, 381 knob path pieces, 279 movement segments, and 66 connected path groups**. Path pieces and movement segments are geometry units, not distinct playable note counts. The source's 2696 chain total contains hold and knob ticks and must not be compared directly to physical-object totals.

Timing is recovered from exact bitmap measure-label matches and the regular 48-pixel quarter grid. Printed BPM 191 was independently decoded. All event timestamps contain measure/beat, absolute quarter beat, and BPM-integrated seconds from measure 1. Seconds have no audio synchronization offset. The final empty measure 96 is clipped one pixel before its nominal full bar; no note event is missing there. Original path pixels, original slam timestamps, and uncertainty flags are preserved.

`analysis.json` separates the main gameplay class from rhythm and note shape. The main classification is **노브 중심 복합**. Concrete examples include 9마디 16분 C–B 트릴, 78–83마디 홀드·노브·버튼 중첩, and 92마디 양 FX 홀드 위의 16분 C–B 트릴. No required fingering, numeric difficulty weighting, or universal difficulty ranking is claimed.

`full/knob-simplification.json` is a legacy output of the earlier local heuristic. Its short-diagonal treatment of isolated slams was explicitly rejected by the user and is not the current reference.

The separate current pipeline collects SDVX INDEX's own simplified PNG layers. From the project root, run `python -m pipelines.sdvxindex_simplified --sample samples/daisycutter-mxm`. The declared `xlChartLayers.horizontal.simplified.normal` selection supplies the source assets directly. `site-simplified/review.html` compares all 96 measures against the normal layers, and `site-simplified/manifest.json` retains URLs and hashes. Use `--offline` for a network-free rebuild. This stage does not run transcription, modify `full/chart-full.json`, or assume the site's simplification is identical to our earlier heuristic. See `pipelines/README.md` in the project root.

Rebuild with Python 3.12 and Pillow:

```powershell
python full/run_full_pipeline.py
```

The extraction scripts were adapted from the project's Bl∞min' full-raster pipeline. The retained local PNGs are sufficient for an offline rebuild. `download_sources.py` can refresh those PNGs from the saved public metadata. `full/qa-page-1.png` through `full/qa-page-4.png` compare the complete source with reconstructed geometry.

Validation: no structural errors; chip count matches the source's 253; every qualifying button pixel is assigned; independent single-pixel scans match all button runs; every owned knob alpha row is represented; all 92 knob marker groups match either a slam or path start. **41 post-slam path onsets remain flagged for raster-cap ambiguity**. This is an auditable whole-raster transcription pending human review, rather than an official machine-readable chart file.
