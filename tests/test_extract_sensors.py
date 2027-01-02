"""The sensor extraction, checked without the network."""
import numpy as np
import pytest

import analyzer
import extract_sensors


def recording(frames=45):
    move = np.linspace(0, 1, frames)
    return {"arm": np.outer(move, np.arange(1, 7)).astype("f4"), "gripper": (move > .5).astype("f4"),
            "joints": np.outer(move, np.ones(7)).astype("f4"), "path": "Put the cup down"}


def report_for(record):
    state = np.column_stack([record["arm"], record["gripper"]]).astype(float)
    ranges = np.maximum(np.percentile(state, 95, axis=0) - np.percentile(state, 5, axis=0), 1e-6)
    rows = [{"timestamp": i / 15, "frame_index": i, "observation.state": row} for i, row in enumerate(state)]
    trace = analyzer.inspect_motion(rows, 15, ranges)["motionTrace"]
    return {"episodes": [{"id": 0, "task": record["path"], "duration": round(len(state) / 15, 2)}]}, {"0": {"motionTrace": trace}}


def test_readings_are_rounded_and_grouped_by_joint():
    data = extract_sensors.compact([0, .813], [[0] * 6 + [np.pi], [.1] * 7])
    assert data == {"fps": 15, "gripper": [0, 81], "joints": [[0, 57]] * 6 + [[1800, 57]]}
    with pytest.raises(ValueError):
        extract_sensors.compact([0, np.nan], np.zeros((2, 7)))


def test_a_matching_recording_is_accepted():
    record = recording()
    extract_sensors.check([record], *report_for(record))


@pytest.mark.parametrize("change", ["motion", "length", "task", "count"])
def test_a_different_recording_is_refused(change):
    record = recording()
    report, index = report_for(record)
    records = [record]
    if change == "motion":
        record["arm"] = record["arm"][:, ::-1] ** 2
    elif change == "length":
        records = [recording(50)]
    elif change == "task":
        record["path"] = "Another task"
    else:
        records = records * 2
    with pytest.raises(ValueError):
        extract_sensors.check(records, report, index)
