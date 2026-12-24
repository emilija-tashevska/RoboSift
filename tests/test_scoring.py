"""Scoring rules, motion measurement and the bundled report."""
import json
import unittest

import analyzer


def view(outcome, reason="The block sits in the requested place."):
    return {"outcome": outcome, "reason": reason}


def recording(states, fps=10, skip=()):
    return [{"timestamp": i / fps, "frame_index": i, "observation.state": s}
            for i, s in enumerate(states) if i not in skip]


class AggregateTest(unittest.TestCase):
    def test_weights_and_boundaries(self):
        self.assertEqual(analyzer.aggregate("success", 100, 100, 100), (100, "Excellent"))
        self.assertEqual(analyzer.aggregate("success", 40, 100, 100), (85, "Excellent"))
        self.assertEqual(analyzer.aggregate("success", 36, 100, 100), (84, "Good"))

    def test_failure_is_never_exportable(self):
        self.assertEqual(analyzer.aggregate("failure", 100, 100, 100), (49, "Bad"))

    def test_unclear_has_no_score(self):
        self.assertEqual(analyzer.aggregate("unclear", 100, 100, 100), (None, "Review"))


class SupportedTaskTest(unittest.TestCase):
    def test_single_object_placements(self):
        for task in ("Put the marker in the pot", "Move the pan to the right.", "Move the sharpie to the table"):
            self.assertTrue(analyzer.supported(task), task)

    def test_other_tasks(self):
        for task in ("Close the drawer", "Put the objects on the table into the cardboard box",
                     "Put the cup in the sink then close the drawer"):
            self.assertFalse(analyzer.supported(task), task)


class DestinationTest(unittest.TestCase):
    def resolve(self, sequence, *outcomes, visibility=20):
        views = [v if isinstance(v, dict) else view(v) for v in outcomes]
        return analyzer.resolve_destination({"outcome": sequence, "visibility": visibility}, views, 9.0)["outcome"]

    def test_one_camera_is_not_enough(self):
        self.assertEqual(self.resolve("unclear", "success", "unclear", "unclear"), "unclear")

    def test_two_sources_agree(self):
        self.assertEqual(self.resolve("success", "success", "unclear", "unclear"), "success")
        self.assertEqual(self.resolve("failure", "failure", "unclear", "unclear"), "failure")

    def test_disagreeing_cameras_need_three_votes(self):
        self.assertEqual(self.resolve("unclear", "success", "success", "failure"), "unclear")
        self.assertEqual(self.resolve("success", "success", "success", "failure"), "success")

    def test_object_that_never_moved_is_not_success(self):
        still = view("success", "The cup rests on the table in both frames.")
        self.assertEqual(self.resolve("unclear", still, still, still), "unclear")


class MotionTest(unittest.TestCase):
    def test_counts_still_time_at_each_end(self):
        states = [[0.0]] * 11 + [[i / 10] for i in range(1, 11)] + [[1.0]] * 5
        result = analyzer.inspect_motion(recording(states), 10, [1.0])
        self.assertAlmostEqual(result["lead"], 1.0)
        self.assertAlmostEqual(result["tail"], 0.5)
        self.assertEqual(result["gaps"], 0)

    def test_missing_frame_is_a_gap(self):
        states = [[i / 10] for i in range(20)]
        self.assertEqual(analyzer.inspect_motion(recording(states, skip=(8,)), 10, [1.0])["gaps"], 1)


class DatasetLinkTest(unittest.TestCase):
    def test_accepts_link_or_id(self):
        for value in ("lerobot/droid_100", "https://huggingface.co/datasets/lerobot/droid_100/"):
            self.assertEqual(analyzer.parse_repo(value), "lerobot/droid_100")

    def test_rejects_other_addresses(self):
        for value in ("https://example.com/datasets/a/b", "../secrets", "a/b/c", "https://huggingface.co/a/b"):
            with self.assertRaises(ValueError):
                analyzer.parse_repo(value)


class BundledReportTest(unittest.TestCase):
    def test_saved_scores_match_the_current_formula(self):
        path = next((analyzer.SITE / "reports").glob("2527414c299d9e00/report.json"))
        episodes = json.loads(path.read_text())["episodes"]
        self.assertEqual(len(episodes), 100)
        scored = [e for e in episodes if e.get("outcome")]
        self.assertEqual(len(scored), 30)
        for e in scored:
            expected = analyzer.aggregate(e["outcome"], e["visibility"], e["use"], e["quality"])
            self.assertEqual((e["score"], e["label"]), expected, e["id"])


if __name__ == "__main__":
    unittest.main()
