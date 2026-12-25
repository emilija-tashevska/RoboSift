"""The evaluation counts, on the bundled report and on small made-up ones."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

import evaluate


def episode(number, outcome=None, reason="Task instruction missing."):
    if outcome is None:
        return {"id": number, "label": "Unscored", "reason": reason}
    return {"id": number, "label": "Review" if outcome == "unclear" else "Good", "outcome": outcome, "reason": "Seen."}


def report(*episodes):
    return {"repo": evaluate.SOURCE[0], "revision": evaluate.SOURCE[1], "version": "test", "model": "test",
            "episodes": list(episodes)}


class BundledReportTest(unittest.TestCase):
    def test_default_command_reports_that_no_failure_was_scored(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            evaluate.main([])
        self.assertEqual(out.getvalue(), """\
lerobot/droid_100, scorer version 1.2, model Qwen3-VL 4B

Labeled failures: 19
  No labeled failures have been scored, so there is nothing to measure.
  Not scored: 19
    19: Task instruction missing.

Labeled successes: 80
  Called successes: 27 of 30 scored (90.0%)
  Wrongly called failures: 0 of 30 scored (0.0%)
  Answered unclear: 3 of 30 scored (10.0%)
  Not scored: 50
    34: Task instruction missing.
    16: Outside the supported single-object placement tasks.

Left out: episode 42, filed as a success, but the dataset audit says the remote is dropped (not scored).
""")


class CountingTest(unittest.TestCase):
    labels = {0: "failure", 1: "failure", 2: "failure", 3: "success", 4: "success", 5: "success", 6: "success"}
    mixed = report(episode(0, "failure"), episode(1, "success"), episode(2, "unclear"), episode(3, "success"),
                   episode(4, "failure"), episode(5, "unclear"), episode(6))

    def test_each_answer_lands_in_the_right_group(self):
        groups = evaluate.compare(self.mixed, self.labels, {})
        self.assertEqual(groups["failure"]["answers"], {"failure": 1, "success": 1, "unclear": 1})
        self.assertEqual(groups["success"]["answers"], {"success": 1, "failure": 1, "unclear": 1})
        self.assertEqual(groups["success"]["unscored"], {"Task instruction missing.": 1})
        text = evaluate.describe(self.mixed, self.labels, {})
        for line in ("Caught: 1 of 3 scored (33.3%)", "Wrongly called successes: 1 of 3 scored (33.3%)",
                     "Wrongly called failures: 1 of 3 scored (33.3%)"):
            self.assertIn(line, text)

    def test_left_out_episode_changes_no_count_but_is_shown(self):
        text = evaluate.describe(self.mixed, self.labels, {1: "doubtful"})
        self.assertIn("Caught: 1 of 2 scored (50.0%)", text)
        self.assertIn("Left out: episode 1, doubtful (scorer answered success).", text)

    def test_unscored_episode_with_a_leftover_outcome_is_not_counted_as_scored(self):
        broken = report({**episode(0, "failure"), "label": "Unscored", "reason": "ffmpeg failed"})
        groups = evaluate.compare(broken, {0: "failure"}, {})
        self.assertEqual(groups["failure"], {"answers": {}, "unscored": {"ffmpeg failed": 1}})

    def test_mismatched_inputs_are_refused(self):
        wrong_revision = {**copy.deepcopy(self.mixed), "revision": "other"}
        missing = report(*self.mixed["episodes"][:-1])
        repeated = report(*self.mixed["episodes"], episode(0, "failure"))
        no_outcome = report({"id": 0, "label": "Good"}, *self.mixed["episodes"][1:])
        for bad in (wrong_revision, missing, repeated, no_outcome):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate.compare(bad, self.labels, {})

    def test_left_out_episode_still_needs_a_valid_outcome(self):
        for bad in ({"id": 0, "label": "Good"}, {"id": 0, "label": "Good", "outcome": "junk"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate.compare(report(bad), {0: "success"}, {0: "doubtful"})

    def test_report_text_cannot_add_lines_or_control_codes(self):
        text = evaluate.describe(report(episode(0, reason="a\n::warning::b\x1b[31m")), {0: "failure"}, {})
        self.assertIn("1: a ::warning::b [31m", text)
        self.assertNotIn("\x1b", text)

    def test_command_fails_on_a_report_it_cannot_use(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            path.write_text(json.dumps(self.mixed))
            with self.assertRaises(SystemExit) as stopped:
                evaluate.main([str(path)])
            path.write_text("[]")
            with self.assertRaises(SystemExit) as not_an_object:
                evaluate.main([str(path)])
        self.assertIn("do not cover the same episodes", str(stopped.exception))
        self.assertIn("Could not evaluate", str(not_an_object.exception))


if __name__ == "__main__":
    unittest.main()
