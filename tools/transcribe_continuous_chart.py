"""Transcribe a saved continuous SDVX INDEX raster using the audited extractors.

Usage: python tools/transcribe_continuous_chart.py kamui-mxm
The source layers and song.json must already exist. No chart-specific pattern
labels or difficulty judgments are copied from the reference extractors.
"""
from pathlib import Path
from collections import Counter
from bisect import bisect_right
import hashlib
import importlib.util
import json
import math
import sys
from time import perf_counter
from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
KINDS = ['chips', 'holds', 'slams', 'knob_paths', 'knob_moves', 'knob_connections']


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _calibrate_raster(root, song):
    source, full = root / 'source', root / 'full'
    lane = Image.open(source / 'lane.png').convert('RGBA')
    text = Image.open(source / 'text_normal.png').convert('RGBA')
    w, h = lane.size
    xcol = 48
    lp, tp = lane.load(), text.load()
    glyph = load_module('continuous_glyphs', PROJECT / 'samples/daisycutter-mxm/full/calibration_full.py')
    anchors = sorted([y for y in range(h) if lp[xcol + 20, y] == (125, 125, 125, 255)], reverse=True)
    grid = sorted([y for y in range(h) if lp[xcol + 20, y] in ((125, 125, 125, 255), (34, 34, 34, 255))], reverse=True)
    intervals = Counter(a - b for a, b in zip(grid, grid[1:]))
    assert intervals and all(pitch > 0 for pitch in intervals), intervals
    gray = (175, 175, 175)
    templates = {}
    anchor_glyphs = {y: glyph.glyphs(tp, (xcol - 30, y - 7, xcol - 1, y), gray) for y in anchors}
    # Tempo changes may draw a major-colored grid line without a printed bar
    # number, including inside the first nine measures. Learn digit templates
    # only from rows that contain gray number pixels. Decode and check every
    # numbered row below before accepting the resulting consecutive measure map.
    template_anchors = [y for y in anchors if anchor_glyphs[y]]
    assert len(template_anchors) >= 10, 'At least ten printed measure labels are required to learn digits.'
    for n, y in enumerate(template_anchors[:9], 1):
        gs = anchor_glyphs[y]
        assert len(gs) == 1
        templates[gs[0]] = str(n)
    gs = anchor_glyphs[template_anchors[9]]
    assert len(gs) == 2 and templates[gs[0]] == '1'
    templates[gs[1]] = '0'
    decoded = [(y,glyph.decode(tp, (xcol-30,y-7,xcol-1,y), gray, templates)) for y in anchors]
    unlabeled_major_rows = [y for y,label in decoded if not label]
    # Major-colored lines without printed measure numbers can occur inside a
    # measure at tempo changes. They remain grid lines, never extra measures.
    anchors = [y for y,label in decoded if label]
    labels = [int(label) for y,label in decoded if label]
    assert labels == list(range(1, len(labels) + 1)), labels
    bottom = anchors[0]
    measures, segments = [], []
    extended_tail = None
    start = 0.0
    for i, y in enumerate(anchors):
        z = anchors[i + 1] if i + 1 < len(anchors) else 0
        complete = i + 1 < len(anchors)
        nodes = [row for row in grid if z <= row <= y]
        pitches = [a-b for a,b in zip(nodes,nodes[1:])]
        assert nodes and nodes[0] == y
        if complete:
            assert nodes[-1] == z and pitches
            length = float(len(pitches))
        else:
            # The final printed measure may be longer than four beats. Whole
            # quarter intervals are directly observed; only the clipped top
            # remainder borrows the final observed pitch. The enclosing integer
            # length below is a storage boundary, never a confirmed time meter.
            tail_pitch = pitches[-1] if pitches else segments[-1]['pixels_per_beat']
            assert tail_pitch > 0
            observed_extent = len(pitches) + (nodes[-1] - z) / tail_pitch
            assert observed_extent >= 0
            length = 4.0 if observed_extent <= 4 + 1e-6 else float(math.ceil(observed_extent - 1e-8))
            assert observed_extent <= length + 1e-6
            if length > 4:
                extended_tail = {'observed_beat_extent': observed_extent,
                    'complete_observed_quarter_intervals': len(pitches),
                    'clipped_remainder_source_px': nodes[-1] - z,
                    'clipped_remainder_pixels_per_beat': tail_pitch,
                    'enclosing_length_beats': length,
                    'length_basis': 'minimum_integer_enclosure_of_observed_extent_not_confirmed_meter',
                    'full_meter_status': 'unknown'}
            # Preserve legacy constant-pitch tails exactly, while retaining
            # measured changes when the last printed measure has variable pitch.
            if not pitches:
                pitches = [tail_pitch]
        ppb = pitches[0] if len(set(pitches)) == 1 else None
        measures.append({'measure': i + 1, 'beats_per_measure': length,
            'absolute_beat_start': start, 'absolute_beat_end': start + length,
            'quarter_beat_start': start, 'pixels_per_beat': ppb, 'source_y': y,
            'source_label': labels[i], 'meter_status': 'printed_grid_inference' if complete else 'partial_tail_full_meter_unconfirmed'})
        if not complete and extended_tail is not None:
            measures[-1]['tail_observation'] = extended_tail
        if complete:
            j = 0
            while j < len(pitches):
                k = j+1
                while k < len(pitches) and pitches[k] == pitches[j]:
                    k += 1
                segments.append({'measure': i+1, 'beat_start': float(j), 'beat_end': float(k),
                    'column_id': 0, 'xcol': xcol, 'y_start': nodes[j], 'y_end': nodes[k],
                    'pixels_per_beat': pitches[j], 'absolute_beat_start': start+j,
                    'absolute_beat_end': start+k})
                j = k
        else:
            if len(set(pitches)) == 1:
                segments.append({'measure': i+1, 'beat_start': 0, 'beat_end': observed_extent,
                    'column_id': 0, 'xcol': xcol, 'y_start': y, 'y_end': z,
                    'pixels_per_beat': tail_pitch, 'absolute_beat_start': start,
                    'absolute_beat_end': start+observed_extent})
            else:
                tail_parts = [(a, b, a-b) for a, b in zip(nodes, nodes[1:])]
                if nodes[-1] > z:
                    tail_parts.append((nodes[-1], z, tail_pitch))
                beat = 0.0
                for a, b, pitch in tail_parts:
                    end_beat = beat + (a-b)/pitch
                    if segments and segments[-1]['measure'] == i+1 and segments[-1]['pixels_per_beat'] == pitch:
                        segments[-1].update({'beat_end': end_beat, 'y_end': b, 'absolute_beat_end': start+end_beat})
                    else:
                        segments.append({'measure': i+1, 'beat_start': beat, 'beat_end': end_beat,
                            'column_id': 0, 'xcol': xcol, 'y_start': a, 'y_end': b,
                            'pixels_per_beat': pitch, 'absolute_beat_start': start+beat,
                            'absolute_beat_end': start+end_beat})
                    beat = end_beat
        start += length
    starts = [m['absolute_beat_start'] for m in measures]

    def at_y(y):
        segment = next(s for s in segments if s['y_end']-1e-7 <= y <= s['y_start']+1e-7)
        beat = segment['absolute_beat_start'] + (segment['y_start']-y)/segment['pixels_per_beat']
        index = max(0, bisect_right(starts, beat + 1e-8) - 1)
        return {'measure': index + 1, 'beat_offset': round(beat - starts[index], 8), 'absolute_beat': beat}

    tempos = []
    for color in [(102, 255, 0), (125, 195, 255), (245, 169, 184)]:
        rows = [y for y in range(h) if any(tp[x, y][:3] == color and tp[x, y][3] > 128 for x in range(xcol + 55, w))]
        groups = []
        for y in rows:
            if groups and y == groups[-1][-1] + 1:
                groups[-1].append(y)
            else:
                groups.append([y])
        for group in groups:
            y = group[-1] + 1
            value = glyph.decode(tp, (xcol + 55, y - 7, w, y), color, templates)
            assert value.isdigit(), (y, value)
            tempos.append({**at_y(y), 'bpm': int(value), 'source_y': y,
                'evidence': 'printed_color_glyph_exact_match'})
    tempos.sort(key=lambda t: t['absolute_beat'])
    assert tempos and tempos[0]['absolute_beat'] == 0
    assert len({t['absolute_beat'] for t in tempos}) == len(tempos)
    end = at_y(0)
    cal = {'schema_version': '1.0', 'chart': song['title'] + ' ' + song['difficulty'],
        'source_image_size': [w, h], 'measures': measures, 'measure_segments': segments,
        'tempo_events': tempos, 'chart_end': end,
        'columns': [{'id': 0, 'column_id': 0, 'xcol': xcol, 'start_measure': 1,
            'end_measure_exclusive': len(measures), 'y_top': 0, 'y_bottom': bottom,
            'owned_start': {'measure': 1, 'beat_offset': 0}, 'owned_end': end}],
        'review_status': 'pending_user',
        'uncertainties': ['The final rendered measure has no following barline; its full meter is unconfirmed.',
            'Raster-derived seconds are not synchronized to audio; stop events are unconfirmed.',
            'Raster pixels per beat are measured from the printed grid and are not game scroll speed.'],
        'validation': {'printed_measure_labels_exactly_decoded': len(labels),
            'quarter_grid_intervals_px': dict(intervals),
            'unlabeled_major_grid_rows_not_treated_as_measures': unlabeled_major_rows,
            'tempo_labels_exactly_decoded': len(tempos)}}
    if extended_tail is not None:
        cal['uncertainties'].append('The final beats_per_measure is an integer enclosure of the observed raster extent; its full meter is unknown.')
    save(full / 'calibration-full.json', cal)
    composite = Image.new('RGBA', (w, h), '#101114')
    for name in ['lane', 'holds_normal', 'laser_left_normal', 'laser_right_normal',
                 'laser_left_icon_normal', 'laser_right_icon_normal', 'text_normal', 'buttons_normal']:
        composite.alpha_composite(Image.open(source / (name + '.png')).convert('RGBA'))
    composite.save(root / 'source-composite.png')
    return cal


def calibrate(root, song):
    """Keep the established raster path; use audited extra evidence on failure."""
    try:
        return _calibrate_raster(root, song)
    except (AssertionError, ValueError, StopIteration) as original:
        support = PROJECT / 'corpus/qa/calibration-repair/render-source-manifest.json'
        if not support.is_file():
            raise
        records = [row for row in read(support) if row['chart_key'] == root.name]
        if len(records) != 1:
            raise
        return _calibrate_with_render_timing(root, song, records[0], original)


def _calibrate_with_render_timing(root, song, support, original_error):
    """Cross-check structured timing against the retained raster, without OCR guesses.

    The site's chart-data chunk documents its quantized raster spacing function.
    Reconstruct that coordinate map, then require every raster chip and hold
    boundary, grid line, readable measure number, and readable BPM to agree.
    The observed raster's printed measure numbering and geometry stay in place.
    Source native measure IDs and fractional BPM values are separate provenance.
    """
    from bisect import bisect_left
    import re

    qa = PROJECT / 'corpus/qa/calibration-repair' / root.name
    render_path = qa / 'render-source.json'
    raw_bytes = render_path.read_bytes()
    assert hashlib.sha256(raw_bytes).hexdigest() == support['sha256'], 'Supporting render JSON hash changed.'
    metadata = read(root / 'source/song-source.json')
    difficulty = next(row for row in metadata['difficulties'] if row['type'] == song['difficulty_type'])
    expected_url = 'https://sdvxindexasset.com' + re.sub(r'_cmod_rendered\.png$', '.render.json', difficulty['imagePath'])
    assert support['url'] == expected_url
    native = json.loads(raw_bytes)
    assert native['format'] == 'sdvx-chart-render' and native['version'] == 1
    resolution = native['resolution']
    assert type(resolution) is int and resolution > 0 and resolution % 48 == 0
    multiple = resolution / 48
    signatures = {row[0]: row for row in native['timing']['signatures']}
    bpm_rows = native['timing']['bpms']
    assert signatures[1][1:3] == [1, 0]
    assert all(row[3] > 0 and row[4] == '4' for row in bpm_rows), 'Unsupported stop or BPM notation.'
    max_measure = max(native['timing']['end'][0], *(row[0] for track in native['tracks'] for row in track))

    def even_round(value):
        low = math.floor(value)
        return low + low % 2 if value - low == .5 else math.floor(value + .5)

    def raster_tick_pitch(bpm, denominator):
        target = 60 / bpm * (4 / denominator) / math.floor(192 / denominator) * 169
        if bpm >= 275:
            return min((.75, .5, .25), key=lambda value: abs(value - target))
        return 1 if bpm >= 145 else 1.5 if bpm >= 123 else even_round(target)

    # This matches the source viewer's f()/p() raster/grouping coordinate map.
    # Native positions remain unrounded in the stored tempo events; only the
    # renderer's spacing changes use its documented 48-tick quantization.
    changes = {(row[0], row[1], even_round(row[2] / multiple)): math.trunc(row[3]) for row in bpm_rows}
    pixels, source_bars, beat_ticks = [12.0], {}, []
    numerator, denominator, bpm = 4, 4, math.trunc(bpm_rows[0][3])
    for number in range(1, max_measure + 1):
        if number in signatures:
            row = signatures[number]
            assert row[1:3] == [1, 0] and row[3] > 0 and row[4] > 0
            numerator, denominator = row[3:5]
        count = math.floor(192 / denominator)
        assert count > 0 and math.floor(4 * resolution / denominator) / multiple == count
        source_bars[number] = {'tick': len(pixels) - 1, 'numerator': numerator, 'denominator': denominator}
        pitch = raster_tick_pitch(bpm, denominator)
        for beat in range(1, numerator + 1):
            beat_ticks.append(len(pixels) - 1)
            for tick in range(count):
                # Native beats can span several quarter notes (e.g. 1/1 in
                # 0799's ending). The retained raster also draws quarter-grid
                # lines inside those beats; keep them in the independent grid
                # cross-check without changing the timing/pixel coordinate map.
                if tick and tick % 48 == 0:
                    beat_ticks.append(len(pixels) - 1)
                if (number, beat, tick) in changes:
                    bpm = changes[(number, beat, tick)]
                    pitch = raster_tick_pitch(bpm, denominator)
                assert pitch > 0
                pixels.append(pixels[-1] + pitch)

    def source_q(position):
        number, beat, tick = position[:3]
        bar = source_bars[number]
        return bar['tick'] / 48 + (beat - 1) * (4 / bar['denominator']) + tick / resolution

    def pixel_at(q):
        index = q * 48
        low = min(len(pixels) - 2, max(0, math.floor(index + 1e-9)))
        assert -1e-7 <= index <= len(pixels) - 1 + 1e-7
        return pixels[low] + (pixels[low + 1] - pixels[low]) * (index - low)

    def q_at_pixel(pixel):
        index = max(0, min(len(pixels) - 2, bisect_right(pixels, pixel) - 1))
        assert pixels[0] - 1e-7 <= pixel <= pixels[-1] + 1e-7
        return (index + (pixel - pixels[index]) / (pixels[index + 1] - pixels[index])) / 48

    source, full = root / 'source', root / 'full'
    lane = Image.open(source / 'lane.png').convert('RGBA')
    text = Image.open(source / 'text_normal.png').convert('RGBA')
    w, h = lane.size
    assert 0 <= pixels[-1] - h <= 2, 'Source timing does not reproduce raster extent.'
    lp, tp, gray = lane.load(), text.load(), (175, 175, 175)
    glyph = load_module('supported_calibration_glyphs', PROJECT / 'samples/daisycutter-mxm/full/calibration_full.py')
    all_anchors = sorted([y for y in range(h) if lp[68, y] == (125, 125, 125, 255)], reverse=True)
    grid = sorted([y for y in range(h) if lp[68, y] in ((125, 125, 125, 255), (34, 34, 34, 255))], reverse=True)
    present = [y for y in all_anchors if glyph.glyphs(tp, (18, y-7, 47, y), gray)]
    templates = {}
    for number, y in enumerate(present[:9], 1):
        gs = glyph.glyphs(tp, (18, y-7, 47, y), gray)
        assert len(gs) == 1
        templates[gs[0]] = str(number)
    zero = glyph.glyphs(tp, (18, present[9]-7, 47, present[9]), gray)
    assert templates[zero[0]] == '1' and len(zero) == 2
    templates[zero[1]] = '0'
    decoded = [(y, glyph.decode(tp, (18, y-7, 47, y), gray, templates)) for y in all_anchors]
    # Very short source measures may contribute grid lines inside the previous
    # number's seven-pixel glyph box. Those are not additional printed numbers.
    # Accept only readable consecutive labels, then prove full gray-pixel cover.
    anchors = [y for y, value in decoded if value.isdigit()]
    readable = [(index + 1, value) for index, (_, value) in enumerate((item for item in decoded if item[1].isdigit()))]
    assert all(int(value) == number for number, value in readable)
    # A union of all expected number glyphs must explain every gray pixel. This
    # handles labels six pixels apart without inventing obscured digits.
    inverse = {digit: bitmap for bitmap, digit in templates.items()}
    digit_left = {str(number): min(x for x in range(18, 47) if any(tp[x, yy][:3] == gray and tp[x, yy][3] > 128 for yy in range(y-7, y))) for number, y in enumerate(present[:9], 1)}
    zero_right = max(x for x in range(18, 47) if any(tp[x, yy][:3] == gray and tp[x, yy][3] > 128 for yy in range(present[9]-7, present[9])))
    digit_left['0'] = zero_right + 1 - len(inverse['0'][0])
    expected_gray = set()
    for number, y in enumerate(anchors, 1):
        label = str(number)
        for index, digit in enumerate(label):
            bitmap = inverse[digit]
            left = digit_left[digit] - 6 * (len(label) - index - 1)
            expected_gray.update((left + x, y - 7 + row) for row, values in enumerate(bitmap) for x, on in enumerate(values) if on)
    actual_gray = {(x, y) for y in range(h) for x in range(18, 47) if tp[x, y][:3] == gray and tp[x, y][3] > 128}
    assert expected_gray == actual_gray, ('Measure-number composite does not match raster.', len(expected_gray - actual_gray), len(actual_gray - expected_gray))
    bar_positions = [(number, h - pixels[bar['tick']], bar['tick'] / 48) for number, bar in source_bars.items()]
    mapped = []
    for y in anchors:
        matches = [(number, q) for number, source_y, q in bar_positions if abs(source_y - y) <= 1]
        assert len(matches) == 1, ('Raster bar does not have a unique source position.', y, matches)
        mapped.append(matches[0])
    origin = mapped[0][1]
    assert all(a[1] < b[1] for a, b in zip(mapped, mapped[1:]))
    start_q = [round(q - origin, 10) for _, q in mapped]
    source_grid_y = [h - pixels[index] for index in beat_ticks]
    source_grid_y += [h - pixel_at(source_q(row)) for row in bpm_rows]
    assert all(min(abs(y - value) for value in source_grid_y) <= 1 for y in grid if y <= anchors[0]), 'Raster grid/source timing disagreement.'

    # Independently match every source button's position to its retained raster
    # sprite before using any supplementary timing. No source events are copied.
    buttons = load_module('support_audit_buttons', PROJECT / 'samples/daisycutter-mxm/full/extract_buttons_full.py')
    qa.mkdir(parents=True, exist_ok=True)
    buttons.ROOT, buttons.SOURCE = qa, source
    raw = buttons.raw_extract()
    lanes = {1: 'FX-L', 2: 'BT-A', 3: 'BT-B', 4: 'BT-C', 5: 'BT-D', 6: 'FX-R'}
    residuals, native_residuals, matched, native_counts = [], [], Counter(), Counter()
    for track_index, label in lanes.items():
        rows = native['tracks'][track_index]
        for kind in ('chips', 'holds'):
            native_events = sorted([row for row in rows if (row[3] == 0) == (kind == 'chips')], key=source_q)
            native_counts[kind] += len(native_events)
            spans = []
            for row in native_events:
                aq = source_q(row)
                zq = aq + row[3] / resolution
                if kind == 'holds' and spans and aq <= spans[-1][1] + 1e-9:
                    spans[-1] = (spans[-1][0], max(spans[-1][1], zq))
                else:
                    spans.append((aq, zq))
            raster_events = sorted([row for row in raw[kind] if row['lane'] == label], key=lambda row: -row['source_event_y'])
            assert len(spans) == len(raster_events), ('Source/raster button body count differs after exact touching-span union.', label, kind, len(spans), len(raster_events))
            for (aq, zq), raster_event in zip(spans, raster_events):
                # The saved PNG renderer quantizes native fractional ticks to
                # its documented 48-tick grid before drawing note boundaries.
                predicted_y = h - pixel_at(even_round(aq * 48) / 48)
                residuals.append(abs(predicted_y - raster_event['source_event_y']))
                native_residuals.append(abs(h - pixel_at(aq) - raster_event['source_event_y']))
                if kind == 'holds':
                    residuals.append(abs(h - pixel_at(even_round(zq * 48) / 48) - raster_event['bbox'][1]))
                    native_residuals.append(abs(h - pixel_at(zq) - raster_event['bbox'][1]))
                matched[kind] += 1
    assert residuals and max(residuals) <= 1.01, ('Source/raster button geometry disagrees.', max(residuals))
    assert matched['chips'] == song['source_reported_counts']['chip_count']

    measures, segments = [], []
    for index, y in enumerate(anchors):
        z = anchors[index + 1] if index + 1 < len(anchors) else 0
        a = start_q[index]
        observed_end = start_q[index + 1] if index + 1 < len(anchors) else q_at_pixel(h) - origin
        length = observed_end - a if index + 1 < len(anchors) else max(observed_end - a, 4.0)
        if index + 1 == len(anchors) and length > 4:
            length = float(math.ceil(length - 1e-8))
        assert length > 0
        ppb_values = set()
        # Split exactly where the observed raster's verified spacing changes;
        # do not spread tempo-dependent pitch uniformly across a whole measure.
        bounds = [float(y)] + [h - value for value in pixels if z < h - value < y] + [float(z)]
        bounds = sorted(set(bounds), reverse=True)
        for upper, lower in zip(bounds, bounds[1:]):
            aq = q_at_pixel(h - upper) - origin
            zq = q_at_pixel(h - lower) - origin
            pitch = round((upper - lower) / (zq - aq), 8)
            ppb_values.add(pitch)
            if segments and segments[-1]['measure'] == index + 1 and abs(segments[-1]['pixels_per_beat'] - pitch) < 1e-6:
                segments[-1].update({'beat_end': zq - a, 'y_end': lower, 'absolute_beat_end': zq})
            else:
                segments.append({'measure': index + 1, 'beat_start': aq - a, 'beat_end': zq - a, 'column_id': 0, 'xcol': 48, 'y_start': upper, 'y_end': lower, 'pixels_per_beat': pitch, 'absolute_beat_start': aq, 'absolute_beat_end': zq})
        measures.append({'measure': index + 1, 'beats_per_measure': round(length, 10), 'absolute_beat_start': a, 'absolute_beat_end': a + length, 'quarter_beat_start': a, 'pixels_per_beat': next(iter(ppb_values)) if len(ppb_values) == 1 else None, 'source_y': y, 'source_label': index + 1, 'native_source_measure': mapped[index][0], 'meter_status': 'raster_boundaries_cross_checked_with_source_timing' if index + 1 < len(anchors) else 'partial_tail_full_meter_unconfirmed'})

    def stamp(q):
        measure = max(0, bisect_right(start_q, q + 1e-8) - 1)
        return {'measure': measure + 1, 'beat_offset': round(q - start_q[measure], 8), 'absolute_beat': q}

    tempos, omitted = [], []
    for row in bpm_rows:
        q = source_q(row) - origin
        if q < -1e-7:
            omitted.append({'native_position': row[:3], 'bpm': row[3], 'source_y': h - pixel_at(source_q(row)), 'reason': 'before_first_printed_raster_measure_and_no_button_event'})
            continue
        assert q <= q_at_pixel(h) - origin + 1e-6
        tempos.append({**stamp(q), 'bpm': row[3], 'source_y': h - pixel_at(source_q(row)), 'native_source_position': row[:3], 'evidence': 'site_render_json_native_timing_cross_checked_against_raster_buttons_grid_and_readable_glyphs'})
    assert tempos and abs(tempos[0]['absolute_beat']) < 1e-7
    assert len({round(row['absolute_beat'], 10) for row in tempos}) == len(tempos)
    # Readable tempo glyphs remain a mandatory independent check. Overlapping
    # labels are retained as raster uncertainty; they never supply guessed BPMs.
    readable_tempos = 0
    for color in ((102, 255, 0), (125, 195, 255), (245, 169, 184)):
        rows = [y for y in range(h) if any(tp[x, y][:3] == color and tp[x, y][3] > 128 for x in range(103, w))]
        groups = []
        for y in rows:
            if groups and y == groups[-1][-1] + 1:
                groups[-1].append(y)
            else:
                groups.append([y])
        for group in groups:
            y = group[-1] + 1
            value = glyph.decode(tp, (103, y - 7, w, y), color, templates)
            if value.isdigit():
                assert any(int(row[3]) == int(value) and abs(h - pixel_at(source_q(row)) - y) <= 1 for row in bpm_rows), ('Readable BPM/source disagreement.', y, value)
                readable_tempos += 1
    assert readable_tempos > 0
    support_record = {'path': str(render_path.relative_to(PROJECT)).replace('\\', '/'), 'sha256': support['sha256'], 'url': expected_url, 'role': 'native_timing_only_raster_geometry_retained'}
    validation = {'printed_measure_labels_exactly_decoded': len(readable), 'printed_measure_number_composite_pixels_exact': True, 'printed_measure_count': len(anchors), 'quarter_grid_intervals_px': dict(Counter(a-b for a,b in zip(grid, grid[1:]))), 'unlabeled_major_grid_rows_not_treated_as_measures': [y for y, value in decoded if not value.isdigit()], 'tempo_labels_exactly_decoded': readable_tempos, 'native_tempo_events_retained': len(tempos), 'source_raster_button_matches': dict(matched), 'native_source_button_records': dict(native_counts), 'source_touching_hold_union_rule': 'Union only exact touching/overlapping same-lane source intervals for comparison with continuous raster bodies; source JSON is retained unchanged.', 'maximum_source_raster_button_boundary_residual_px': max(residuals), 'maximum_unquantized_native_button_boundary_residual_px': max(native_residuals), 'render_timing_source': support_record}
    cal = {'schema_version': '1.0', 'chart': song['title'] + ' ' + song['difficulty'], 'source_image_size': [w, h], 'measures': measures, 'measure_segments': segments, 'tempo_events': tempos, 'chart_end': stamp(q_at_pixel(h) - origin), 'columns': [{'id': 0, 'column_id': 0, 'xcol': 48, 'start_measure': 1, 'end_measure_exclusive': len(anchors), 'y_top': 0, 'y_bottom': anchors[0], 'owned_start': {'measure': 1, 'beat_offset': 0}, 'owned_end': stamp(q_at_pixel(h) - origin)}], 'review_status': 'pending_user', 'supporting_sources': [support_record], 'omitted_pre_raster_tempo_context': omitted, 'uncertainties': ['Raster geometry is retained; overlapping measure/BPM labels cannot be independently read in isolation.', 'Supplementary native timing comes from the site render JSON and is cross-checked against every button boundary, the raster grid and readable number glyphs.', 'Source native measure numbers may differ from printed raster measure numbers; both are retained.', 'The final rendered measure has no following barline; its full meter is unconfirmed.', 'Raster-derived seconds are not synchronized to audio; stop events are unconfirmed.', 'Raster pixels per beat are transcription resolution, not game scroll speed.'], 'validation': validation}
    save(full / 'calibration-full.json', cal)
    composite = Image.new('RGBA', (w, h), '#101114')
    for name in ('lane', 'holds_normal', 'laser_left_normal', 'laser_right_normal', 'laser_left_icon_normal', 'laser_right_icon_normal', 'text_normal', 'buttons_normal'):
        composite.alpha_composite(Image.open(source / (name + '.png')).convert('RGBA'))
    composite.save(root / 'source-composite.png')
    save(qa / 'calibration-audit.json', {'original_error': type(original_error).__name__ + ': ' + str(original_error), 'validation': validation, 'omitted_pre_raster_tempo_context': omitted, 'supporting_sources': [support_record]})
    return cal


def transcribe(key, timings=None, root_override=None):
    started = previous = perf_counter()
    stages = {}

    def stage(name):
        nonlocal previous
        now = perf_counter()
        stages[name] = round(now - previous, 6)
        previous = now
        if timings is not None:
            timings.update(stages)

    root = Path(root_override) if root_override is not None else PROJECT / 'samples' / key
    source, full = root / 'source', root / 'full'
    song = read(root / 'song.json')
    cal = calibrate(root, song)
    stage('calibration_and_composite_seconds')
    buttons = load_module('continuous_buttons', PROJECT / 'samples/daisycutter-mxm/full/extract_buttons_full.py')
    buttons.ROOT, buttons.SOURCE = full, source
    raw = buttons.raw_extract()
    stage('button_extract_seconds')
    bv = buttons.validate_raw(raw)
    stage('button_validation_seconds')
    b = buttons.transcribe(raw, cal, bv)
    b.update({'song': song['title'], 'difficulty': song['difficulty'], 'source_url': song['source_url']})
    save(full / 'buttons-full.json', b)
    stage('button_timing_and_save_seconds')
    w, h = cal['source_image_size']
    reference = PROJECT / 'samples/bloomin-mxm/full/extract_knobs_full.py'
    code = reference.read_text(encoding='utf-8')
    code = code.replace('978', str(h)).replace('4570', str(w))
    code = code.replace('sdvxindex raster layers, chart 1889/5', song['source_url'])
    code = code.replace('    render_qa(mapper,data)', '    # Continuous-strip previews are rendered by the comparison report.')
    generated = full / 'extract_knobs_full.py'
    generated.write_text(code, encoding='utf-8')
    knobs = load_module('continuous_knobs', generated)
    knobs.main()
    k = read(full / 'knobs-full.json')
    stage('knob_transcription_and_validation_seconds')
    chart = {'schema_version': '1.0.0', 'song': song['title'], 'artist': song['artist'],
        'difficulty': song['difficulty'], 'displayed_level': song['level'],
        'source_url': song['source_url'], 'review_status': 'pending_user',
        'audio_offset_seconds': None, 'measures': cal['measures'],
        'tempo_events': cal['tempo_events'], 'chart_end': cal['chart_end'],
        'time_basis': {'beat_unit': 'quarter_note', 'meter': 'printed_grid_inference',
            'seconds_origin': 'measure_1_start_not_audio_sync'},
        **{kind: b[kind] for kind in ['chips', 'holds']},
        **{kind: k[kind] for kind in KINDS[2:]},
        'annotations': {'pattern_labels': [], 'fingering_hypotheses': [], 'human_difficulty_labels': []},
        'issues': k['issues'] + cal['uncertainties'],
        'interpretation_limits': ['Raster transcription is pending human review.',
            'Object counts differ from game chain counts.', 'No exact fingering or difficulty rating is inferred.'],
        'provenance': {'source_files': [{'path': '../source/' + p.name,
            'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(source.glob('*.png'))],
            'button_extractor': 'samples/daisycutter-mxm/full/extract_buttons_full.py',
            'button_extractor_sha256': hashlib.sha256(Path(buttons.__file__).read_bytes()).hexdigest(),
            'knob_extractor_reference_sha256': hashlib.sha256(reference.read_bytes()).hexdigest()}}
    if cal.get('supporting_sources'):
        chart['provenance']['calibration_supporting_sources'] = cal['supporting_sources']
    starts = {m['measure']: m['absolute_beat_start'] for m in cal['measures']}
    starts[len(starts) + 1] = cal['measures'][-1]['absolute_beat_end']

    def seconds(q):
        result = 0
        for i, e in enumerate(cal['tempo_events']):
            z = min(q, cal['tempo_events'][i + 1]['absolute_beat'] if i + 1 < len(cal['tempo_events']) else q)
            if z > e['absolute_beat']:
                result += (z - e['absolute_beat']) * 60 / e['bpm']
        return result

    def fill(value):
        if isinstance(value, dict):
            if 'measure' in value and 'beat_offset' in value:
                q = starts[value['measure']] + value['beat_offset']
                value['quarter_beat'] = round(q, 8)
                value['seconds_from_chart_start'] = round(seconds(q), 8)
            for child in list(value.values()):
                fill(child)
        elif isinstance(value, list):
            for child in value:
                fill(child)

    fill(chart)
    candidates = chart['chips'] + chart['slams'] + [e['end'] for e in chart['holds']] + [p['points'][-1] for p in chart['knob_paths']]
    last = max(candidates, key=lambda p: p['quarter_beat'])
    chart['last_observed_action'] = {f: last[f] for f in ['measure', 'beat_offset', 'quarter_beat', 'seconds_from_chart_start']}
    chart['summary'] = {kind: len(chart[kind]) for kind in KINDS}
    chart['summary']['rendered_measures'] = len(chart['measures'])
    save(full / 'chart-full.json', chart)
    errors = []
    seen = set()
    end = chart['chart_end']['quarter_beat']
    for kind in KINDS:
        for e in chart[kind]:
            assert e['id'] not in seen
            seen.add(e['id'])
            points = [e] if kind in ['chips', 'slams'] else e['points'] if kind == 'knob_paths' else [e['start'], e['end']]
            if any(p['quarter_beat'] < -1e-6 or p['quarter_beat'] > end + 1e-6 for p in points):
                errors.append({'kind': 'event_outside_raster', 'id': e['id']})
            if any(a['quarter_beat'] >= z['quarter_beat'] for a, z in zip(points, points[1:])):
                errors.append({'kind': 'nonpositive_interval', 'id': e['id']})
    kv = read(full / 'knobs-validation.json')
    validation = {'schema_version': '1.0', 'review_status': 'pending_user',
        'summary': chart['summary'], 'structural_errors': errors,
        'calibration': cal['validation'],
        'source_chip_count': song['source_reported_counts']['chip_count'],
        'chip_count_matches_source': len(chart['chips']) == song['source_reported_counts']['chip_count'],
        'buttons': {kind: {field: bv[kind][field] for field in
            ['independent_template_runs', 'band_scan_runs', 'missing_from_band_scan', 'extra_in_band_scan', 'pixel_audit']} for kind in ['chips', 'holds']},
        'endcap_chip_duplicates_removed': bv['endcap_chip_duplicates_removed'],
        'knobs': kv, 'difficulty_prediction_validated': False}
    save(root / 'validation.json', validation)
    save(full / 'validation-full.json', validation)
    assert not errors, errors[:10]
    assert validation['chip_count_matches_source'], validation
    for kind in ['chips', 'holds']:
        assert not bv[kind]['missing_from_band_scan'] and not bv[kind]['extra_in_band_scan']
        assert bv[kind]['pixel_audit']['unassigned_pixel_count'] == 0
    assert kv['unrepresented_source_rows'] == kv['unresolved_slam_directions'] == 0
    manifest = {'rebuild': 'python tools/transcribe_continuous_chart.py ' + key,
        'review_status': 'pending_user', 'files': [{'path': p.name,
        'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'bytes': p.stat().st_size}
        for p in sorted(full.glob('*.json')) if p.name != 'dataset-manifest.json']}
    save(full / 'dataset-manifest.json', manifest)
    stage('assembly_and_validation_seconds')
    if timings is not None:
        timings['total_seconds'] = round(perf_counter() - started, 6)
    print(json.dumps({'chart': key, 'summary': chart['summary'], 'automatic_checks': 'passed'}), flush=True)
    return chart


if __name__ == '__main__':
    transcribe(sys.argv[1])
