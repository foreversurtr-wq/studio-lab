"""Read-only regression checks for the directing collection."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".work"
sys.dont_write_bytecode = True
if not __package__:
    sys.path.insert(0, str(ROOT / "collections"))

from directing import (CASES, ActionTimelineFactChecker, compare_cut_rhythm,
                       fcpxml_beat_rounding_audit, fountain_cjk_audit,
                       listener_hold_metrics, query_cases, sightline_visibility,
                       strip_private_notes)


def key_folder(work):
    # A stale final must be reported, never silently replaced by a proxy.
    return "key/final" if (work / "key/final").is_dir() else "key/dry-run"


def verified_pair(folder, names):
    """Verify the media, the exact QC and any timeline read by compare_cut_rhythm."""
    from review import qc

    pair = []
    for name in names:
        path = folder / (name + ".qc.json")
        receipt = folder / (name + ".receipt.json")
        digest = None
        for report, field in (("verification.json", "results"), ("report.json", "cuts")):
            if (folder / report).is_file():
                digest = json.loads((folder / report).read_text(encoding="utf8"))[field][name]["receipt_sha256"]
                if not isinstance(digest, str):
                    raise ValueError(f"Missing receipt digest for {name}")
                break
        record = qc.verify_receipt(receipt, folder / (name + ".mp4"), receipt_sha256=digest)
        required = {path.name}
        for location in (folder, folder / "timelines"):
            timeline = location / (name + ".json")
            if timeline.is_file():
                required.add(timeline.relative_to(folder).as_posix())
                break
        if not required.issubset(record["files"]):
            raise ValueError(f"Receipt omits QC or timeline for {name}")
        pair.append(path)
    return pair


class CasebookTests(unittest.TestCase):
    def test_question_and_counterexample_travel_together(self):
        self.assertEqual({c.case_id for c in CASES}, {
            "firstlight_reveal_order", "key_action_order", "key_reaction_roll", "lotus_quiet_water"})
        self.assertEqual(query_cases("listener HOLD", topic="Reaction"), [CASES[2]])
        self.assertEqual(query_cases("钥匙"), list(CASES[1:3]))
        self.assertEqual(query_cases("水面")[0].case_id, "lotus_quiet_water")
        self.assertEqual(query_cases("mechanism", topic="reaction"), [])
        self.assertEqual(query_cases("not in this registry"), [])
        for case in CASES:
            self.assertTrue(case.provenance and case.verified_scope)
            self.assertTrue(case.counterfactual.observable_difference and case.counterfactual.failure_mode)

    def test_closed_schema(self):
        for record in (CASES[0], CASES[0].counterfactual):
            with self.assertRaises(TypeError):
                replace(record, style_tags=["noir"])
            with self.assertRaises(TypeError):
                replace(record, aesthetic_score=0.8)
        with self.assertRaises(ValueError):
            replace(CASES[0], topic="noir")
        with self.assertRaises(ValueError):
            replace(CASES[0].counterfactual, failure_mode="")


class StagingTests(unittest.TestCase):
    def test_closed_segment(self):
        box = dict(type="aabb", id="screen", min=(2, -1, -1), max=(3, 1, 1))
        ball = dict(type="sphere", id="cup", center=(1, 1, 0), radius=1)
        scene = [box, ball, dict(ball, center=(-2, 0, 0)), dict(box, min=(6, 0, 0), max=(7, 1, 1))]
        hit = sightline_visibility((0, 0, 0), (5, 0, 0), scene)
        self.assertFalse(hit["visible"])
        self.assertEqual(hit["blockers"], ["screen", "cup"])
        self.assertTrue(sightline_visibility((5, 3, 0), (0, 3, 0), scene)["visible"])
        self.assertFalse(sightline_visibility((4, 0, 0), (3, 0, 0), [box])["visible"])
        self.assertTrue(sightline_visibility((3, 0, 0), (4, 0, 0), [ball])["visible"])
        with self.assertRaises(ValueError):
            sightline_visibility((0, 0, 0), (1, 0, 0), [dict(ball, radius=-1)])

    def test_gaze(self):
        gaze = sightline_visibility((1, 2, 3), (1, 4, 1), [])
        self.assertAlmostEqual(gaze["horizontal_deg"], 90)
        self.assertAlmostEqual(gaze["vertical_deg"], -45)
        vertical = sightline_visibility((0, 0, 0), (0, 0, 3), [])
        self.assertIsNone(vertical["horizontal_deg"])
        self.assertEqual(vertical["vertical_deg"], 90)
        with self.assertRaises(ValueError):
            sightline_visibility((0, 0, 0), (0, 0, 0), [])

    def test_split_edit_and_crosstalk(self):
        shots = [(0, 12, "A"), (12, 24, "B"), (24, 32, None)]
        voices = [(2, 16, "A"), (9, 22, "B"), (0, 1, "B")]
        m = listener_hold_metrics(shots, voices, 32)
        self.assertEqual(m["frames"], dict(speaker=20, listener=1, silent=3, other=8))
        self.assertEqual((m["listener_share"], m["speaker_share"]), (1/32, 20/32))
        self.assertEqual(m["reaction_holds"], [1])
        self.assertEqual(m["audio_offsets"], [
            dict(cut=12, speaker="A", kind="L", offset_frames=4),
            dict(cut=12, speaker="B", kind="J", offset_frames=-3)])

    def test_holds_and_boundaries(self):
        m = listener_hold_metrics([(0, 9, "B"), (9, 12, "A")],
                                  [(0, 3, "A"), (3, 6, "A"), (7, 9, "A"), (9, 12, "B")], 12)
        self.assertEqual(m["reaction_holds"], [6, 2, 3])
        self.assertEqual(m["audio_offsets"], [])
        for entry in (100, 124):
            shots = [(0, entry, None), dict(start=entry, end=130, subject="keeper", reaction=True),
                     (130, 216, None)]
            self.assertEqual(listener_hold_metrics(shots, [], 216)["reaction_holds"], [130 - entry])
        for bad in ([], [(1, 12, "A")], [(0, 8, "A"), (7, 12, "B")], [(0, 13, "A")]):
            with self.assertRaises(ValueError):
                listener_hold_metrics(bad, [], 12)

    def test_continuous_voice_across_annotations(self):
        shots = [(0, 5, "A"), (5, 10, "B")]
        for voices in ([(0, 9, "A")], [(0, 5, "A"), (5, 9, "A")], [(4, 9, "A"), (0, 8, "A")]):
            m = listener_hold_metrics(shots, voices, 10)
            self.assertEqual(m["audio_offsets"], [dict(cut=5, speaker="A", kind="L", offset_frames=4)])
            self.assertEqual(m["reaction_holds"], [4])


class RhythmTests(unittest.TestCase):
    def test_d03_same_mean_and_histogram(self):
        a = dict(frames=16, cuts=[1, 2, 9])
        b = dict(decoded=dict(frames=16, cuts=[1, 8, 9]))
        result = compare_cut_rhythm(a, b)
        self.assertEqual(result["a"]["lengths"], [1, 1, 7, 7])
        self.assertEqual(result["b"]["lengths"], [1, 7, 1, 7])
        self.assertEqual(result["asl_delta"], 0)
        self.assertEqual(result["step_deltas"], [6, -12, 6])
        self.assertEqual(result["interval_basis"], "shot_index")
        self.assertEqual(result["differing_intervals"], [[2, 8]])
        self.assertEqual(compare_cut_rhythm(a, a)["differing_intervals"], [])

    def test_source_offset_and_bad_evidence(self):
        def clip(first):
            v1 = [{"source": "cam", "in": first, "out": first + 8, "at": 0}]
            return dict(frames=8, cuts=[], timeline=dict(fps="24", tracks=dict(V1=v1)))

        self.assertEqual(compare_cut_rhythm(clip(0), clip(1))["differing_intervals"], [[0, 8]])
        a = clip(0)
        for bad in (dict(a, scanned=7), dict(a, cuts=[4]), dict(a, fps=25),
                    dict(frames=8, cuts=[3, 3]), dict(frames=8, cuts=[0])):
            with self.assertRaises(ValueError):
                compare_cut_rhythm(a, bad)

    def test_production_evidence(self):
        from review import qc

        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "key/dry-run").mkdir(parents=True)
            self.assertEqual(key_folder(work), "key/dry-run")
            final = work / "key/final"
            final.mkdir()
            self.assertEqual(key_folder(work), "key/final")
            for name in ("A", "B"):
                media = final / (name + ".mp4")
                media.write_bytes(name.encode())
                path = final / (name + ".qc.json")
                path.write_text("{}", encoding="utf-8")
                qc.write_receipt(final / (name + ".receipt.json"), media, [path.name], tester="fixture")
            self.assertEqual(verified_pair(final, ("A", "B")), [final / "A.qc.json", final / "B.qc.json"])
            path.write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Evidence changed"):
                verified_pair(final, ("A", "B"))
            path.write_text("{}", encoding="utf-8")
            (final / "B.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "omits"):
                verified_pair(final, ("A", "B"))

    def _local_pair(self, folder, names):
        if not (WORK / folder).is_dir():
            self.skipTest(f"Optional {folder} QC pair unavailable")
        try:
            pair = verified_pair(WORK / folder, names)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.skipTest(f"{folder} stale or unverified evidence ({exc})")
        result = compare_cut_rhythm(*pair)
        timelines = pair[0].parent / "timelines" if folder == "firstlight/edits" else pair[0].parent
        if all((timelines / (name + ".json")).is_file() for name in names):
            self.assertEqual(result["interval_basis"], "source_frame")
        a, b = result["a"], result["b"]
        print(folder, a["lengths"], "vs", b["lengths"], "ASL", a["asl"], "→", b["asl"],
              "mean absolute step", a["mean_abs_step"], "→", b["mean_abs_step"],
              result["interval_basis"], result["differing_intervals"])
        return result

    def test_firstlight(self):
        result = self._local_pair("firstlight/edits", ("CutA_Mechanism", "CutB_MorningLight"))
        self.assertEqual(result["a"]["lengths"], [54, 66])
        self.assertEqual(result["b"]["lengths"], [34, 28, 58])
        self.assertEqual((result["a"]["asl"], result["b"]["asl"]), (60, 40))
        self.assertEqual(result["step_deltas"], [-18, None])
        self.assertEqual(result["mean_abs_step_delta"], 6)
        expected = [[0, 34], [54, 62]] if result["interval_basis"] == "source_frame" else [[34, 54], [62, 120]]
        self.assertEqual(result["differing_intervals"], expected)

    def test_key(self):
        result = self._local_pair(key_folder(WORK), ("CutA_Linger", "CutB_Business"))
        self.assertEqual(result["a"]["lengths"], [18, 82, 30, 56, 30])
        self.assertEqual(result["b"]["lengths"], [18, 106, 6, 56, 30])
        self.assertEqual(result["asl_delta"], 0)
        self.assertEqual(result["mean_abs_step_delta"], 24)
        self.assertEqual(result["differing_intervals"], [[100, 124]])


class PreprodTests(unittest.TestCase):
    def test_facts_at_release_before_bite_and_knowledge(self):
        queries = ("at_release_keeper_holds_key", "after_release_before_cut_keeper_holds_key",
                   "keeper_knows_train_time")
        for order, pickup, record in (("linger", 166, "smoke.json"), ("take_first", 104, "take_first/rig.json")):
            check = ActionTimelineFactChecker(order=order)
            self.assertEqual(tuple(map(check.query, queries)), (False, order == "take_first", "unknown"))
            self.assertIs(check.query("after_release_keeper_not_yet_taken"), order == "linger")
            self.assertEqual((check.release, check.thread_cut, check.pickup), (96, 128, pickup))
            self.assertTrue(check.state_at(pickup)["keeper_holds_key"])
            self.assertEqual(check.state_at(pickup - 1)["key_holder"], "counter")
            self.assertFalse(check.state_at(127)["thread_cut"])
            self.assertTrue(check.state_at(128)["thread_cut"])
            with self.assertRaises(KeyError):
                check.query("preferred_order")
            path = WORK / "key" / record
            if path.is_file():
                rig = json.loads(path.read_text(encoding="utf-8"))
                for key in ("order", "release", "thread_cut", "pickup"):
                    self.assertEqual(getattr(check, key), rig[key])
        with self.assertRaises(ValueError):
            ActionTimelineFactChecker("business")

    def test_action_uses_live_scene_anchors(self):
        from unittest.mock import patch
        from directing import preprod

        action_class = preprod._key_action()
        if action_class is None:
            self.skipTest("Isolated directing copy")

        def retime(action, order):
            action.release, action.thread_cut, action.pickup = 90, 120, 101

        with patch.object(action_class, "__init__", retime):
            check = ActionTimelineFactChecker("take_first")
            self.assertEqual((check.release, check.thread_cut, check.pickup), (90, 120, 101))
            self.assertTrue(check.state_at(101)["keeper_holds_key"])

    def test_absolute_rounding(self):
        audit = fcpxml_beat_rounding_audit()
        self.assertEqual((audit["board_ms"], audit["board_frames"]), (156.25, 3.75))
        self.assertEqual((audit["per_board_total_frames"], audit["true_total_frames"]), (64, 60))
        self.assertEqual(audit["drift_frames"], 4)
        self.assertAlmostEqual(audit["drift_ms"], 1000/6)
        self.assertEqual(audit["cumulative_boundaries"],
                         [0, 4, 8, 11, 15, 19, 23, 26, 30, 34, 38, 41, 45, 49, 53, 56, 60])
        self.assertEqual(fcpxml_beat_rounding_audit(60, 10, 4, 4)["cumulative_boundaries"], [0, 3, 5, 8, 10])
        with self.assertRaises(ValueError):
            fcpxml_beat_rounding_audit(subdivision=0)

    def test_cjk_cue_probe(self):
        script = (".内景 放映室 - 夜\n\n阿禾\n几点停？\n\n@阿禾\n几点停？\n\nAHE\n几点停？"
                  "\n\n# 章节\n\n= 梗概\n\n[[笔记]]")
        self.assertEqual([(row["cue"], row["classification"]) for row in fountain_cjk_audit(script)],
                         [("阿禾", "action"), ("@阿禾", "action"), ("AHE", "character")])
        self.assertEqual(strip_private_notes(script).strip(), script.split("\n\n#")[0])

    def test_pinned_fountain_dialogue_cues(self):
        for cue, expected in (("Ahe", "action"), ("_AHE", "character"), ("*AHE", "character"),
                              ("AHE (V.O.)", "character"), ("AHE^", "character")):
            with self.subTest(cue=cue):
                self.assertEqual(fountain_cjk_audit(cue + "\n几点停？"),
                                 [dict(line=1, cue=cue, classification=expected)])

    def test_private_markup(self):
        script = ("\ufeff  ## secret\r\n =secret\r\n阿[[secret]]禾\r\n"
                  "[[secret\n[[secret]]]]# secret\n/* secret */几点停？\n")
        clean = strip_private_notes(script)
        self.assertNotIn("secret", clean)
        self.assertEqual(clean.split(), ["阿禾", "几点停？"])
        self.assertEqual(strip_private_notes(clean), clean)
        pasted = "# private\n\nAHE\nHi\n\ufeff= secret\n \u200b# private"
        self.assertEqual(strip_private_notes(pasted), "\nAHE\nHi\n")
        self.assertEqual(fountain_cjk_audit(pasted)[0]["line"], 3)
        for broken in ("[[secret", "secret]]", "[[/*secret]]*/"):
            with self.assertRaises(ValueError):
                strip_private_notes(broken)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True, help="run the read-only checks")
    parser.add_argument("--work", type=Path, default=WORK, help="Read evidence from an alternate work tree")
    WORK = parser.parse_args().work.resolve()
    print("Python", sys.version.split()[0])
    unittest.main(argv=[sys.argv[0]], verbosity=2)
