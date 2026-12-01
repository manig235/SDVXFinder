# SDVX Helper: shared pattern-analysis knowledge

Before classifying SDVX patterns or discussing their difficulty, read
`pattern-knowledge.json` in this project root. This file preserves user feedback
for other sessions working in this project.

- Keep the main gameplay classification separate from secondary note-shape and
  rhythm descriptions. A geometric label alone may miss the difficulty driver.
- User-named **FX 복합 동타**: FX+BT simultaneous inputs interleaved with
  changing BT-only single notes or chords, referenced by 9TH5IN MXM around
  measures 99–102 (attached selection matched to 101:3–102:1, end excluded).
  Keep **BT·FX 복합** as the main classification and preserve actual FX lanes,
  counts, timing, hold state and knob context. Distinguish fixed two-combination
  trills, BT/FX-only sequential mixtures and FX holds without new FX inputs.
  Single-FX variants are an assistant detector extension of the double-FX
  references; structural search keeps the FX lane set distinct. The name and
  detector minimum length do not establish difficulty or fingering.
- Preferred Korean terminology: call repeated alternation between two buttons or
  lanes **트릴**, rather than **교대**, in pattern names and explanations. For
  example: 117마디 **12분 B–D 트릴**, 119마디 후반 **24분 C–B 트릴**.
  This naming rule does not rename hand switching or other unrelated alternation.
- User calibration: when FX inputs are integrated into a staircase, prioritize
  **BT·FX 복합** as the main classification. Keep the observed staircase direction
  (including **왕복계단** when applicable) and rhythm as secondary descriptions.
  Check that the FX is part of the same phrase;
  the mere presence of FX elsewhere in a measure is insufficient.
- Reference case: Bl∞min' MXM, measure 55. The user explicitly corrected its main
  label to a compound pattern because adding FX to the staircase increases the
  difficulty. An identical BT/FX button sequence can inherit this classification
  with its relationship to measure 55 recorded.
- User difficulty calibration: Bl∞min' MXM 126–127 is a simple trill whose high
  input density does not imply correspondingly high difficulty. Assess repetition
  structure and plausible hand distribution before treating density as difficulty;
  do not generalize this to all trills. The 96–99 hold-pattern difficulty estimate
  may be overstated; the user's assessment is tentative and further expert
  feedback is pending. Preserve the frozen prediction and record new feedback
  separately; do not invent an updated rank or expert consensus.
- Hold overlap alone is insufficient evidence of high difficulty. Assess the
  interval between inputs, the moving-button sequence (for example, stairs), and
  the constraints imposed by held buttons. The user cites a BPM 276 sixteenth-note
  Mixxion trill as a fast reference, not as a verified transcription here.
  Preserve personal trouble with the attached examples separately from general
  difficulty; its cause, exact fingering, and severity remain unconfirmed. See
  `samples/user-feedback/2026-10-24/pattern-feedback.json` for image provenance.
- User calibration for knob simplification: absorb a slam into the diagonal flow
  when its direction matches either neighboring diagonal on the **same knob**.
  Retain an opposite-direction slam between two same-direction diagonals as a
  distinct horizontal interruption. Standalone and unmatched terminal slams also
  stay horizontal; the user explicitly rejected turning these into short diagonals.
  Find neighbors within the same connection, without crossing another slam or a
  disconnection; use full-chart context at viewport boundaries. Prefer sloping
  line diagrams over arrow/state-band displays. Keep original raster geometry.
- Prefer the site's own simplified knob layers when available. SDVX INDEX metadata
  supplies `xlChartLayers.<layout>.simplified.normal` source indices, including
  `laser_left_simplified.png` and `laser_right_simplified.png`. Use these exact
  selections rather than guessing filenames or recreating the site's algorithm.
  Keep collection/review of this representation in the separate
  `pipelines/sdvxindex_simplified.py` pipeline. Preserve normal source layers and
  chart extraction outputs, and label site-provided simplification by provenance;
  do not assume its algorithm is identical to our user-calibrated heuristic.
- Preserve the distinction between measured raster evidence and user experience.
  This feedback establishes a qualitative difficulty factor, not a numeric weight,
  exact fingering, or a universal difficulty ranking.
- A BT·FX compound trill is not automatically a difficult pattern; the user
  explicitly supplied this refinement. For the new 神威 MXM and Everlasting
  Message ULT examples, consult `samples/compound-trill-comparison.json`.
  Same-lane re-input intervals and changing held-key states are measured
  distinctions; their proposed difficulty effects remain assistant hypotheses.
  The difficult locations were supplied by the user, so this is not blind
  difficulty-prediction validation. Do not imply a mandatory hand allocation.
- Save future user corrections as dated, attributed lessons with concrete examples
  in `pattern-knowledge.json`, and keep analysis data and displayed labels aligned.
- Clarified examples: Λkasha MXM 86–88 is a compound-input reference, while
  Feels Seasickness MXM 42 is the low-scroll readability reference. The user
  explicitly distinguished them; do not label Λkasha 86–88 as low speed.
  See `samples/low-speed-and-compound-examples.json`. Preserve input intervals,
  BPM, actual display/scroll settings, and source raster spacing separately.
  SDVX INDEX pixels per beat are transcription resolution, not game scroll
  speed. Actual display settings and numeric difficulty weights remain unknown.
- User timing-discrimination calibration: a key difficulty is that hold starts,
  hold ends, and other inputs differ by only a small amount, making simultaneous
  versus sequential events hard to distinguish. Do not reduce this to a binary
  timing-mismatch count. Preserve the actual offset and local rhythmic context;
  no small-offset threshold or numeric weight has been established. See
  `samples/user-feedback/2026-10-24/near-timing-feedback.json`. Exact event pairs
  causing difficulty have not been marked; respect raster timing uncertainty.
