"""The task text drafted for the 19 failed DROID-100 episodes."""
import csv
import json
import unittest
from pathlib import Path

from PIL import Image

import analyzer

LABELS = Path(__file__).resolve().parent.parent / "labels"


class FailureTasksTest(unittest.TestCase):
    def setUp(self):
        self.labels = json.loads((LABELS / "droid_100_failure_tasks.json").read_text())
        self.rows = self.labels["episodes"]

    def test_one_row_for_each_failed_episode(self):
        with (LABELS / "droid_100.csv").open(newline="") as f:
            failures = [int(r["episode"]) for r in csv.DictReader(f) if r["outcome"] == "failure"]
        self.assertEqual([r["episode"] for r in self.rows], failures)
        self.assertEqual((self.labels["dataset"], self.labels["revision"]), (analyzer.DEMO_REPO, analyzer.DEMO_REV))

    def test_every_row_says_who_wrote_it_and_why(self):
        for row in self.rows:
            with self.subTest(episode=row["episode"]):
                self.assertEqual(row["written_by"], "agent, from video")
                self.assertIsInstance(row["reviewed_by_owner"], bool)
                self.assertTrue(row["seen"].strip())
                self.assertEqual(row["task"], row["task"].strip())
                # A blank task has no confidence, and a drafted one always has it.
                self.assertIn(row["confidence"], ("high", "medium", "low") if row["task"] else (None,))

    def test_every_row_has_review_frames(self):
        images = {p.name for p in (LABELS / "failure_frames").iterdir()}
        self.assertEqual(images, {f"ep-{r['episode']:03d}.jpg" for r in self.rows})
        for name in sorted(images):
            with Image.open(LABELS / "failure_frames" / name) as image:
                self.assertEqual(image.size, (960, 540))


if __name__ == "__main__":
    unittest.main()
