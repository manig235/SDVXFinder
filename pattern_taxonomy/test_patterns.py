"""Meaning tests: distinctions the proposed taxonomy promises to preserve."""
import unittest

from pattern_taxonomy.build import Stream, detect, describe, trill_shape
from search_index.model import explicit_chart


def stream(sequence, step=.25, duration=None):
    chart, _ = explicit_chart(sequence, step=step, bpm=180, duration=duration)
    chart.data["source_url"] = "synthetic-fixture"
    return Stream(chart.data)


def matches(s, category, subtype=None):
    return [r for r in detect(s) if r[0] == category and (subtype is None or r[1] == subtype)]


class MeaningTests(unittest.TestCase):
    def test_singleton_and_compound_trills_are_separate(self):
        self.assertTrue(matches(stream("A B A B A B"), "period_two", "한손 BT 트릴"))
        self.assertTrue(matches(stream("A+L B+R A+L B+R A+L B+R"), "period_two", "동시입력 조합 트릴"))
        self.assertFalse(matches(stream("A+C A+D A+C A+D A+C A+D"), "period_two"))

    def test_axis_needs_a_fixed_lane_and_three_different_movers(self):
        self.assertTrue(matches(stream("A B A C A D A"), "anchor_variable"))
        self.assertFalse(matches(stream("A B A C A B A"), "anchor_variable"))

    def test_minimum_period_three_and_shift_are_distinct(self):
        self.assertTrue(matches(stream("A B C A B C"), "motif", "동일 묶음 반복"))
        self.assertTrue(matches(stream("A B C B C D"), "motif", "묶음 이동"))
        self.assertFalse(matches(stream("A B A B A B A B"), "motif", "동일 묶음 반복"))

    def test_stair_projection_preserves_integrated_fx(self):
        s = stream("0:A 0.125:L 0.25:B 0.5:C 0.75:D 1:C 1.25:B 1.5:A", duration=2)
        row = matches(s, "staircase", "왕복계단")[0]
        r = describe(s, row, {"chart_key":"test","chart_json":"test.json"}, "testsha")
        self.assertEqual(r["primary"], "BT·FX 복합")
        self.assertIn("L", r["sequence"])
        self.assertEqual(r["evidence"]["bt_projection"], list("ABCDCBA"))

    def test_fx_elsewhere_does_not_make_a_stair_compound(self):
        s = stream("0:A 0.25:B 0.5:C 0.75:D 3:L", duration=4)
        r = describe(s, matches(s, "staircase")[0], {"chart_key":"test","chart_json":"test.json"}, "testsha")
        self.assertEqual(r["primary"], "BT 입력")

    def test_fx_hold_ending_at_first_input_is_outside_the_pattern(self):
        s = stream("0:L^+R^ 1:L$+R$+A 1.25:B 1.5:C 1.75:D", duration=2)
        r = describe(s, matches(s, "staircase")[0], {"chart_key":"test","chart_json":"test.json"}, "testsha")
        self.assertEqual(r["primary"], "BT 입력")
        self.assertEqual(r["held_lanes_observed"], [])

    def test_interior_direction_changes_are_not_return_stairs(self):
        self.assertFalse(matches(stream("C B C B A B C D"), "staircase", "왕복계단"))
        self.assertTrue(matches(stream("A B C D C B A"), "staircase", "왕복계단"))

    def test_chord_shared_key_is_reinput_not_hold(self):
        s = stream("A+C A+D A+B A+C")
        row = matches(s, "chord_relation", "공통 버튼 반복")[0]
        self.assertEqual(row[4]["common_reinput_lanes"], ["BT-A"])
        self.assertFalse(any(p["after"] for p in s.points))
        self.assertTrue(matches(stream("A+C B+D A+C B+D"), "chord_relation", "조합 전체 전환"))

    def test_hold_release_between_onsets_breaks_fixed_state(self):
        fixed = stream("0:L^ 0.25:A 0.5:B 0.75:C 1:D 1.25:C 1.5:B 1.75:A 2:L$", duration=2)
        self.assertTrue(matches(fixed, "hold_state", "고정 유지 위 입력"))
        released = stream("0:L^ 0.25:A 0.5:B 0.75:C 0.875:L$ 1:D 1.25:C 1.5:B 1.75:A", duration=2)
        self.assertFalse(matches(released, "hold_state", "고정 유지 위 입력"))

    def test_changing_hold_state_keeps_the_transition_evidence(self):
        s = stream("0:A^ 0.25:A$+B^ 0.5:B$+C^ 0.75:C$+D^ 1:D$+A^ 1.25:A$+B^ 1.5:B$+C^ 1.75:C$+D^ 2:D$", duration=2)
        row = matches(s, "hold_state", "유지 대상 전환")[0]
        self.assertGreaterEqual(row[4]["transition_count"], 3)

    def test_near_times_are_never_merged(self):
        s = stream("0:A^ 0.000001:B 0.25:C 0.5:D 1:A$", duration=1)
        self.assertNotEqual(s.onsets[0]["q"], s.onsets[1]["q"])
        rows = matches(s, "boundary_offset")
        self.assertTrue(rows)
        self.assertTrue(any(abs(r[4]["signed_offset_beats"] - .000001) < 1e-12 for r in rows))
        self.assertTrue(all("relative_offset" in r[4] for r in rows))
        self.assertTrue(all(r[4]["source_uncertainty_sum_beats"] is None for r in rows))

    def test_rounding_does_not_turn_uncertainty_boundary_into_evidence(self):
        s = stream("0:A^ 0.041667:B 0.25:C 0.5:D 1:A$", duration=1)
        for measure in s.measures:
            measure["pixels_per_beat"] = 48
        for ref, obj in s.events.items():
            obj["quality"] = {"boundary_uncertainty_px": 1} if ref.startswith("holds:") else {"event_anchor_uncertainty_px": 1}
        row = next(r for r in matches(s, "boundary_offset") if r[4]["boundary_quarter_beat"] == 0)
        self.assertFalse(row[4]["separation_exceeds_reported_uncertainty"])

    def test_bt_fx_weave_preserves_a_changing_sequence(self):
        self.assertTrue(matches(stream("A L B R C L"), "bt_fx_weave"))
        self.assertFalse(matches(stream("A L A L A L"), "bt_fx_weave"))

    def test_fx_compound_chords_cover_short_selection_and_changing_bt_pairs(self):
        for sequence in ("B+C+L+R A D+L+R A+C",  # Attached 9TH5IN selection.
                         "D+L+R B+C A+L+R B+C D+L+R B+C",  # ULTRACHARGE.
                         "D+L+R A+C B+L+R A+D C+L+R B",  # Any%.
                         "A+L C B+L D"):
            with self.subTest(sequence=sequence):
                s = stream(sequence)
                r = describe(s, matches(s, "fx_compound_chord")[0],
                             {"chart_key": "test", "chart_json": "test.json"}, "sha")
                self.assertEqual(r["subtype"], "FX 복합 동타")
                self.assertEqual(r["primary"], "BT·FX 복합")
                self.assertEqual(r["focus_speed_basis"], "새 입력")
                self.assertTrue(r["evidence"]["fx_lanes"])

    def test_fx_compound_chords_do_not_confuse_fixed_trills_holds_or_other_phrases(self):
        for sequence in ("A+L+R B A+L+R B A+L+R B", "A L B R C L",
                         "A+B C D B 3:L+R", "0:L^+R^ 0.25:A 0.5:B 0.75:C 1:D 2:L$+R$",
                         "A+L+R B C+L D", "0:A+L+R 0.25:B 0.5001:C+L+R 0.75:D"):
            with self.subTest(sequence=sequence):
                self.assertFalse(matches(stream(sequence), "fx_compound_chord"))

    def test_fx_compound_chords_preserve_fx_count_and_hold_boundaries(self):
        s = stream("0:A+L^+R^ 0.125:L$+R$ 0.25:B 0.5:C+L+R 0.75:D", duration=1)
        r = describe(s, matches(s, "fx_compound_chord")[0],
                     {"chart_key": "test", "chart_json": "test.json"}, "sha")
        self.assertEqual(r["evidence"]["fx_input_count_per_chord"], 2)
        self.assertEqual(r["fx_integration"]["hold_start_count"], 2)
        self.assertEqual(r["fx_integration"]["chip_count"], 2)
        self.assertEqual(r["points"][1]["ends"], "L+R")
        self.assertEqual(r["primary"], "롱잡·BT·FX 복합")

    def test_default_hand_scope_and_vertical_fx_scope_are_separate(self):
        for seq, label in (("C D C D C D", "한손 BT 트릴"), ("B C B C B C", "양손 BT 트릴"),
                           ("D R D R D R", "상하트릴"), ("A L A L A L", "상하트릴")):
            s=stream(seq)
            row=matches(s, "period_two", label)[0]
            r=describe(s,row,{"chart_key":"test","chart_json":"test.json"},"testsha")
            self.assertFalse(r["hand_context"]["actual_fingering_confirmed"])
            if label=="상하트릴":self.assertEqual(r["primary"],"BT·FX 복합")

    def test_overlapping_trill_is_not_generic_disjoint_chord_trill(self):
        self.assertTrue(matches(stream("A+B B+C A+B B+C"),"overlap_trill"))
        self.assertFalse(matches(stream("A+B C+D A+B C+D"),"overlap_trill"))
        self.assertFalse(matches(stream("0:A^+B 0.25:C 0.5:B 0.75:C 1:A$",duration=1),"overlap_trill"))

    def test_overlapping_stairs_distinguish_progression_from_two_pair_repeat(self):
        self.assertTrue(matches(stream("A+B B+C C+D"),"overlap_staircase","단방향 겹계단"))
        self.assertTrue(matches(stream("A+B B+C C+D B+C A+B"),"overlap_staircase","왕복 겹계단"))
        self.assertFalse(matches(stream("A+B B+C A+B B+C"),"overlap_staircase"))

    def test_hand_moving_reference_and_full_fx_phrase_preserve_distinct_roles(self):
        self.assertTrue(matches(stream("C+D A B+C A C+D A B+C A"),"hand_moving_trill","고정 입력 사이 조합 이동"))
        self.assertTrue(matches(stream("L C+D A+B B+C A+B C+D L C+D A+B B+C A+B C+D"),"hand_moving_trill","FX가 낀 반복구절"))
        self.assertFalse(matches(stream("C+D A C+D A C+D A C+D A"),"hand_moving_trill"))

    def test_leading_fx_is_counted_once_per_full_repeated_phrase(self):
        s=stream("L C+D A+B B+C A+B C+D L C+D A+B B+C A+B C+D")
        row=matches(s,"hand_moving_trill","FX가 낀 반복구절")[0]
        r=describe(s,row,{"chart_key":"test","chart_json":"test.json"},"testsha")
        self.assertEqual([u["fx_inputs"] for u in r["fx_integration"]["repeat_units"]],[1,1])
        self.assertEqual(r["fx_integration"]["input_count"],2)

    def test_fx_count_separates_inputs_onsets_and_same_phrase_hold(self):
        s=stream("0:A 0.125:L+R 0.25:B 0.5:C 0.75:D 1:C 1.25:B 1.5:A",duration=2)
        r=describe(s,matches(s,"staircase","왕복계단")[0],{"chart_key":"test","chart_json":"test.json"},"testsha")
        f=r["fx_integration"]
        self.assertEqual((f["input_count"],f["onset_count"],f["between_bt_onsets"]),(2,1,1))
        self.assertEqual(f["bt_onset_count"],7)
        self.assertEqual(r["focus_speed_basis"],"BT 진행")
        self.assertAlmostEqual(r["sixteenth_equivalent_bpm"]["min"],180)


if __name__ == "__main__":
    unittest.main()
