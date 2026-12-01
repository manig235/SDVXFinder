"""Recover knob connectivity from retained thresholded raster row spans.

Connectivity is a property of the source layer, not of a beat-gap heuristic.
Each component uses 8-connected source pixels. No gap, isolated decoration,
or different logical knob can bridge components. Original path/slam geometry
is never modified by this module.
"""
from collections import Counter, defaultdict
import copy


def raster_components(rows):
    """Return 8-connected components from [y, [[x0, x1), ...]] spans."""
    parent = []
    spans = []
    previous = []
    previous_y = None

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for y, row in sorted(rows):
        current = []
        for lo, hi in row:
            i = len(parent)
            parent.append(i)
            spans.append((y, lo, hi))
            current.append(i)
            if previous_y == y - 1:
                for j in previous:
                    _, a, b = spans[j]
                    # Inclusive contact here is one diagonal pixel step.
                    if lo <= b and a <= hi:
                        parent[find(i)] = find(j)
        previous, previous_y = current, y
    groups = defaultdict(list)
    for i, span in enumerate(spans):
        groups[find(i)].append(span)
    return list(groups.values())


def make_raster_connections(paths, slams, traces, mapper, score, stamp):
    """Use source components, preserving exact owned raster-time extents.

    Rendered endpoint caps and short tails remain included in a component's
    source extent and are explicitly marked as raster evidence, not a measured
    musical hold duration. Components containing only excluded decorations are
    omitted. A column seam joins only at its exact ownership boundary with
    source pixels at the same knob position on both sides.
    """
    by_col = {c['id']: c for c in mapper.columns}
    candidates = []
    omitted = []
    for trace in traces:
        knob, cid = trace['knob'], trace['column_id']
        col = by_col[cid]
        low, high = mapper.bounds(col)
        for n, component in enumerate(raster_components(trace['rows'])):
            ymin = min(s[0] for s in component)
            ymax = max(s[0] for s in component)
            a, b = max(low, mapper.at(ymax + 1, col)), min(high, mapper.at(ymin, col))
            if b <= a + 1e-7:
                continue
            ys = {r[0] for r in component}
            pids = [p['id'] for p in paths if p['knob'] == knob and p['column_id'] == cid
                    and any(y in ys for y in range(*p['source_y_range']))]
            sids = [s['id'] for s in slams if s['knob'] == knob and s['column_id'] == cid
                    and any(y in ys for y in range(s['source_bbox'][1], s['source_bbox'][3]))]
            if not pids and not sids:
                omitted.append({'knob': knob, 'column_id': cid, 'source_y_range': [ymin, ymax + 1],
                                'reason': 'component_contains_only_excluded_decoration'})
                continue
            def edge_at(t, at_start):
                # Compare the incoming row at the seam. In particular a wide
                # outgoing slam band must not manufacture a position match.
                rows = [(y, lo, hi) for y, lo, hi in component
                        if min(mapper.at(y, col), mapper.at(y + 1, col)) - 1e-7 <= t
                        <= max(mapper.at(y, col), mapper.at(y + 1, col)) + 1e-7]
                if not rows:
                    target = ymax if at_start else ymin
                    rows = [r for r in component if r[0] == target]
                before = [r for r in rows if mapper.at(r[0], col) <= t + 1e-7]
                if before:
                    target = max(mapper.at(r[0], col) for r in before)
                    rows = [r for r in before if abs(mapper.at(r[0], col) - target) < 1e-7]
                return [min(v[1] for v in rows) - col['xcol'], max(v[2] for v in rows) - col['xcol']]
            candidates.append({'knob': knob, 'a': a, 'b': b, 'path_ids': pids, 'slam_ids': sids,
                               'column_ids': [cid], 'start_edge': edge_at(a, True), 'end_edge': edge_at(b, False),
                               'source_components': [{'column_id': cid, 'component_index': n,
                                                      'source_y_range': [ymin, ymax + 1],
                                                      'source_x_extent': [min(v[1] for v in component), max(v[2] for v in component)],
                                                      'owned_start': stamp(a), 'owned_end': stamp(b),
                                                      'incoming_start_edge_relative_x': edge_at(a, True),
                                                      'incoming_end_edge_relative_x': edge_at(b, False),
                                                      'alpha_row_count': len(ys)}]})
    merged = []
    for item in sorted(candidates, key=lambda c: (c['knob'], c['a'], c['b'])):
        prev = merged[-1] if merged and merged[-1]['knob'] == item['knob'] else None
        seam = prev and prev['column_ids'][-1] != item['column_ids'][0] and abs(prev['b'] - item['a']) <= 1e-6
        if seam and prev['end_edge'][0] <= item['start_edge'][1] and item['start_edge'][0] <= prev['end_edge'][1]:
            prev['b'] = item['b']
            prev['end_edge'] = item['end_edge']
            for key in ['path_ids', 'slam_ids', 'column_ids', 'source_components']:
                prev[key].extend(item[key])
        else:
            merged.append(item)
    result = []
    for item in merged:
        result.append({'id': f'knob-connection-{len(result)+1:04d}', 'knob': item['knob'],
                       'start': stamp(item['a']), 'end': stamp(item['b']),
                       'path_ids': sorted(set(item['path_ids'])), 'slam_ids': sorted(set(item['slam_ids'])),
                       'column_ids': list(dict.fromkeys(item['column_ids'])),
                       'quality': {'basis': 'source_alpha_8_connected_components', 'alpha_threshold': 80,
                                   'source_components': item['source_components'],
                                   'extent_semantics': 'owned_raster_extent_including_endpoint_caps_not_exact_musical_duration',
                                   'time_uncertainty_source_rows': 1,
                                   'seam_rule': 'exact_owned_time_boundary_and_touching_source_pixel_extents'},
                       'review_status': 'pending_user'})
    covered_paths = Counter(p for c in result for p in c['path_ids'])
    covered_slams = Counter(s for c in result for s in c['slam_ids'])
    issues = []
    for kind, values, counts in [('path', paths, covered_paths), ('slam', slams, covered_slams)]:
        for value in values:
            if counts[value['id']] != 1:
                issues.append({'kind': 'raster_connectivity_membership_unresolved', 'object_kind': kind,
                               'object_id': value['id'], 'component_count': counts[value['id']]})
    audit = {'basis': 'source_alpha_8_connected_components', 'connections': len(result),
             'by_knob': dict(Counter(c['knob'] for c in result)),
             'path_membership_counts': dict(Counter(covered_paths.values())),
             'slam_membership_counts': dict(Counter(covered_slams.values())),
             'omitted_decoration_components': omitted, 'issues': issues,
             'source_geometry_modified': False, 'beat_gap_used_to_bridge_source_gaps': False}
    return result, issues, audit


def refine_connections_from_raster(connections, paths, slams, traces, mapper, score, stamp):
    """Conservatively merge existing path connections only with alpha proof.

    Existing timing semantics and decoration exclusions remain unchanged.
    Independent slam-only components are useful audit evidence but do not add
    new path connections. Any ambiguous/missing membership blocks a merge.
    """
    alpha, issues, evidence = make_raster_connections(paths, slams, traces, mapper, score, stamp)
    membership = defaultdict(list)
    for index, component in enumerate(alpha):
        for pid in component['path_ids']:
            membership[pid].append(index)
    keyed = []
    for connection in connections:
        keys = {membership[pid][0] for pid in connection['path_ids'] if len(membership[pid]) == 1}
        safe = len(keys) == 1 and all(len(membership[pid]) == 1 for pid in connection['path_ids'])
        key = ('alpha', next(iter(keys))) if safe else ('unchanged', connection['id'])
        keyed.append((key, connection))
    groups = defaultdict(list)
    for key, connection in keyed:
        groups[key].append(connection)
    result = []
    changes = []
    order = {p['id']: score(p['points'][0]) for p in paths}
    for key, group in groups.items():
        group.sort(key=lambda c: score(c['start']))
        item = copy.deepcopy(group[0])
        if len(group) > 1:
            component = alpha[key[1]]
            item['start'] = copy.deepcopy(min(group, key=lambda c: score(c['start']))['start'])
            item['end'] = copy.deepcopy(max(group, key=lambda c: score(c['end']))['end'])
            item['path_ids'] = sorted({p for c in group for p in c['path_ids']}, key=order.get)
            item['slam_ids'] = list(dict.fromkeys(s for c in group for s in c['slam_ids']))
            item['column_ids'] = list(dict.fromkeys(i for c in group for i in c['column_ids']))
            item['quality'] = {'basis': 'source_alpha_proven_merge_of_existing_path_connections',
                               'source_components': component['quality']['source_components'],
                               'source_alpha_connection_extent': {'start': component['start'], 'end': component['end']},
                               'original_connection_ids': [c['id'] for c in group],
                               'timing_semantics': 'envelope_of_original_path_connections; source_tails_preserved_only_as_evidence',
                               'seam_rule': component['quality']['seam_rule']}
            changes.append({'original_connection_ids': [c['id'] for c in group], 'knob': item['knob'],
                            'start': item['start'], 'end': item['end'], 'path_ids': item['path_ids'],
                            'source_alpha_evidence': item['quality']})
        result.append(item)
    result.sort(key=lambda c: (c['knob'], score(c['start'])))
    for i, item in enumerate(result, 1):
        item['id'] = f'knob-connection-{i:04d}'
    audit = {'schema_version': '1.0', 'source_geometry_modified': False,
             'before_path_connections': len(connections), 'after_path_connections': len(result),
             'actual_merge_count': len(connections) - len(result), 'merges': changes,
             'path_connection_timing_semantics_preserved': True,
             'alpha_component_audit': evidence,
             'alpha_component_count_is_not_path_connection_count': True,
             'unconnected_gaps_bridged_without_source_evidence': False,
             'issues': issues}
    return result, issues, audit
