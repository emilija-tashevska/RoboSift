"""The recovered DROID-100 task text, checked without the network."""
import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import analyzer
import recover_tasks


def message(*parts):
    """Encode (field number, bytes) pairs as a protobuf message."""
    out = b""
    for number, data in parts:
        size, length = len(data), b""
        while size > 127:
            length += bytes([size & 127 | 128])
            size >>= 7
        out += bytes([number << 3 | 2]) + length + bytes([size]) + data
    return out


def feature(name, kind, *values):
    value = message((kind, message(*[(1, v) for v in values])))
    return (1, message((1, name.encode()), (2, value)))


class RecoveredTasksTest(unittest.TestCase):
    def setUp(self):
        self.labels = json.loads(recover_tasks.LABELS.read_text())

    def test_rows_fill_only_episodes_without_task_text(self):
        self.assertEqual((self.labels["dataset"], self.labels["revision"]), (analyzer.DEMO_REPO, analyzer.DEMO_REV))
        self.assertEqual(self.labels["source"]["revision"], recover_tasks.ANNOTATION_REV)
        report = json.loads((analyzer.SITE / "reports" / "2527414c299d9e00" / "report.json").read_text())
        blank = {e["id"] for e in report["episodes"] if not e["task"].strip()}
        numbers = [row["episode"] for row in self.labels["episodes"]]
        self.assertEqual(len(numbers), 25)
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertLessEqual(set(numbers), blank)

    def test_each_row_has_a_source_and_three_checked_variants(self):
        for row in self.labels["episodes"]:
            with self.subTest(episode=row["episode"]):
                self.assertEqual(row["annotation_id"].split("+")[0], row["recording"].split("/")[0])
                self.assertIn(row["recording"].split("/")[2], row["annotation_id"])
                self.assertEqual(len(row["variants"]), 3)
                for variant in row["variants"]:
                    self.assertTrue(variant["text"].strip())
                    self.assertIn(variant["video"], ("matches", "mismatch", "unclear"))
                    if variant["video"] != "matches":
                        self.assertTrue(variant["note"])

    def test_reads_original_recordings(self):
        arm = np.arange(12, dtype="<f4")
        path = "/data/TRI/success/2023-12-05/Tue_Dec__5_16:15:39_2023/trajectory.h5"
        example = message((1, message(
            feature("episode_metadata/file_path", 1, path.encode()),
            feature("steps/observation/exterior_image_1_left", 1, b"x" * 300),
            feature("steps/observation/cartesian_position", 2, arm.tobytes()),
            feature("steps/observation/gripper_position", 2, np.array([0, 1], "<f4").tobytes()))))
        record = struct.pack("<Q", len(example)) + bytes(4) + example + bytes(4)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "shard"
            file.write_bytes(record * 2)
            records = list(recover_tasks.read_records(file))
        self.assertEqual(len(records), 2)
        self.assertEqual(recover_tasks.recording_name(records[1][0]), "TRI/success/2023-12-05/Tue_Dec__5_16:15:39_2023")
        self.assertEqual(records[1][1].tolist(), [[0, 1, 2, 3, 4, 5, 0], [6, 7, 8, 9, 10, 11, 1]])


if __name__ == "__main__":
    unittest.main()
