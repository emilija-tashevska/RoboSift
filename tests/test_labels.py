"""The DROID-100 outcome labels used to evaluate the scorer."""
import csv
import unittest
from pathlib import Path

LABELS = Path(__file__).resolve().parent.parent / "labels" / "droid_100.csv"


class DroidLabelsTest(unittest.TestCase):
    def setUp(self):
        with LABELS.open(newline="") as f:
            self.rows = list(csv.DictReader(f))

    def test_one_row_for_each_of_the_100_episodes(self):
        self.assertEqual([r["episode"] for r in self.rows], [str(i) for i in range(100)])

    def test_every_label_is_valid_and_matches_its_source(self):
        for r in self.rows:
            with self.subTest(episode=r["episode"]):
                self.assertIn(r["outcome"], ("success", "failure"))
                self.assertEqual(r["source_path"].split("/")[1], r["outcome"])
                self.assertEqual(r["reward"], "1" if r["outcome"] == "success" else "0")
        self.assertEqual(len({r["source_path"] for r in self.rows}), 100)

    def test_episode_42_is_flagged_but_keeps_its_source_label(self):
        self.assertEqual(self.rows[42]["outcome"], "success")
        self.assertTrue(self.rows[42]["note"].startswith("doubtful"))


if __name__ == "__main__":
    unittest.main()
