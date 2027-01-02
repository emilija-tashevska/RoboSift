"""Rebuild site/sensors/, the gripper and joint readings shown with the bundled DROID-100 episodes.

    python extract_sensors.py

Streams about 2.2 GB of the original DROID-100 release and keeps only the sensor readings.
Stops if any episode differs from the bundled report: its length, its task text, or the arm
movement that was measured from the LeRobot copy.
"""
import json
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import analyzer
import recover_tasks

OUT = analyzer.SITE / "sensors"
FPS = 15
WANTED = {"steps/observation/cartesian_position": "arm", "steps/observation/gripper_position": "gripper",
          "steps/observation/joint_position": "joints", "steps/language_instruction": "path"}


def compact(gripper, joints):
    """One reading per frame. Gripper in hundredths closed, joints in tenths of a degree."""
    gripper, joints = np.asarray(gripper, float).reshape(-1), np.asarray(joints, float).reshape(-1, 7)
    if len(gripper) != len(joints) or not (np.isfinite(gripper).all() and np.isfinite(joints).all()):
        raise ValueError("Missing sensor readings.")
    return {"fps": FPS, "gripper": np.rint(gripper * 100).astype(int).tolist(),
            "joints": np.rint(np.degrees(joints) * 10).astype(int).T.tolist()}


def check(records, report, index):
    """Confirm each recording is the episode the report shows."""
    states = [np.column_stack([r["arm"].reshape(-1, 6), r["gripper"]]).astype(float) for r in records]
    if len(states) != len(report["episodes"]):
        raise ValueError("The release and the report have different episode counts.")
    everything = np.vstack(states)
    ranges = np.maximum(np.percentile(everything, 95, axis=0) - np.percentile(everything, 5, axis=0), 1e-6)
    for episode, record, state in zip(report["episodes"], records, states):
        number = episode["id"]
        rows = [{"timestamp": i / FPS, "frame_index": i, "observation.state": row} for i, row in enumerate(state)]
        measured = analyzer.inspect_motion(rows, FPS, ranges)["motionTrace"]
        saved = episode.get("motionTrace") or index[str(number)]["motionTrace"]
        if (abs(len(state) / FPS - episode["duration"]) > .01 or record["path"].strip() != episode["task"]
                or len(measured) != len(saved) or np.abs(np.subtract(measured, saved)).max() > .002):
            raise ValueError(f"Episode {number} is a different recording in the release.")


def download():
    names = sorted(name for name in recover_tasks.sources() if "tfrecord" in name)

    def fetch(name):
        with tempfile.TemporaryDirectory() as folder:
            shard = Path(folder) / name
            urllib.request.urlretrieve(recover_tasks.sources()[name], shard)
            # Copy the arrays: the file they point into is about to go.
            return [{k: v if isinstance(v, str) else v.copy() for k, v in r.items()} for r in recover_tasks.read_examples(shard, WANTED)]
    with ThreadPoolExecutor(4) as pool:
        return [record for shard in pool.map(fetch, names) for record in shard]


def main():
    seed = (analyzer.SITE / "seed.js").read_text()
    report = json.loads(seed.split("=", 1)[1].rstrip(";\n"))
    records = download()
    check(records, report, json.loads((analyzer.SITE / "vendor/droid-episodes.json").read_text()))
    OUT.mkdir(exist_ok=True)
    for episode, record in zip(report["episodes"], records):
        text = json.dumps(compact(record["gripper"], record["joints"]), separators=(",", ":"))
        (OUT / f"ep-{episode['id']:03}.json").write_text(text + "\n")
    print(f"{len(records)} episodes match the report. Their readings are in {OUT}.")


if __name__ == "__main__":
    main()
