"""Which episodes an export takes, and a real export of a tiny made-up dataset."""
import hashlib
import itertools
import json
import shutil
import subprocess
import zipfile

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import analyzer as core
import dataset_io

KEY = "0123456789abcdef"
GOOD = {"outcome": "success", "visibility": 80, "use": 80, "quality": 80}
BAD = {"outcome": "failure", "visibility": 80, "use": 80, "quality": 80}
REJECTED = {"status": "rejected", "reason": "hidden"}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A report with a Good, an Excellent, a Bad and two unscored episodes, numbered 0 to 4."""
    monkeypatch.setattr(core, "SITE", tmp_path / "site")
    monkeypatch.setattr(core, "CACHE", tmp_path / "cache")
    folder = tmp_path / "site/reports" / KEY
    folder.mkdir(parents=True)
    rows = [("success", 72, "Good"), ("success", 95, "Excellent"), ("failure", 40, "Bad"), (None, None, "Unscored"), (None, None, "Unscored")]
    episodes = [{"id": i, "outcome": outcome, "score": score, "label": label} for i, (outcome, score, label) in enumerate(rows)]
    (folder / "report.json").write_text(json.dumps({"id": KEY, "repo": "local:test", "revision": "abc", "version": "1", "episodes": episodes}))
    return tmp_path


def choose(**payload):
    _, selection = dataset_io.export_selection({"report": KEY, **payload})
    return [row["source_episode"] for row in selection["rows"]], [row["source_episode"] for row in selection["left_out"]], selection


def test_ratings_decide_without_reviews(workspace):
    assert choose()[:2] == ([0, 1], [])
    assert choose()[2]["rows"][0] == {"source_episode": 0, "rating": "Good", "score": 72, "reviewed": False}


def test_approved_episodes_are_added_and_rejected_ones_left_out(workspace):
    kept, left_out, selection = choose(decisions={"1": REJECTED, "3": {"status": "approved"}, "2": REJECTED})
    assert (kept, left_out) == ([0, 3], [1])
    assert selection["rows"][1] == {"source_episode": 3, "rating": "Unscored", "score": None, "reviewed": False, "decision": "approved"}
    assert selection["left_out"][0]["reason"] == "hidden"


def test_a_collection_exports_its_own_episodes(workspace):
    kept, left_out, selection = choose(collection={"name": "Mine", "episodes": [4, 2, 1]}, decisions={"1": REJECTED, "3": {"status": "approved"}})
    assert (kept, left_out, selection["name"]) == ([2, 4], [1], "Mine")
    assert "2 with neither an approval nor a Good or Excellent rating" in dataset_io.describe(selection)


def test_corrections_and_live_scores_are_recalculated(workspace):
    forged = {**BAD, "score": 100, "label": "Excellent"}
    kept, _, selection = choose(corrections={"0": forged, "3": GOOD}, live_scores={"4": GOOD, "1": BAD})
    assert kept == [1, 4]  # 3 was never assessed, and a live score cannot replace the one in the report.
    assert selection["rows"][1]["scored_live"] is True


@pytest.mark.parametrize("payload", [
    {"collection": {"name": "x", "episodes": [99]}}, {"collection": {"name": "x", "episodes": [1, 1]}},
    {"collection": {"name": "x", "episodes": [True]}}, {"collection": {"name": "x", "episodes": []}},
    {"collection": {"name": "a\nb", "episodes": [1]}}, {"collection": {"name": "x" * 61, "episodes": [1]}}, {"collection": [1]},
    {"collection": {"name": "x", "episodes": [1]}, "decisions": {"1": REJECTED}},
    {"decisions": {"1": {"status": "maybe"}}}, {"decisions": {"1": {"status": "rejected", "reason": "because"}}},
    {"decisions": {"1": {"status": "rejected", "reason": ["task"]}}}, {"decisions": []}, {"live_scores": {"3": 5}},
])
def test_bad_requests_are_refused(workspace, payload):
    with pytest.raises(ValueError):
        choose(**payload)


def video_frame(episode):
    return bytes([40 + 30 * int(episode)]) * (64 * 48) + bytes([128]) * (64 * 48 // 2)


def make_dataset(folder, lengths, fps=10):
    """Write a standard LeRobot v3 dataset. Each episode's video has its own brightness, and its data its own value."""
    folder.mkdir(parents=True)
    spec = {"video": {"dtype": "video", "shape": [48, 64, 3]}, "float": {"dtype": "float32", "shape": [2]}, "int": {"dtype": "int64", "shape": [1]}}
    features = {cam: dict(spec["video"]) for cam in core.CAMERAS}
    features.update({"action": spec["float"], "observation.state": spec["float"], "timestamp": {"dtype": "float32", "shape": [1]}})
    features.update({name: spec["int"] for name in ("frame_index", "episode_index", "index", "task_index")})
    (folder / "meta/episodes/chunk-000").mkdir(parents=True)
    (folder / "data/chunk-000").mkdir(parents=True)
    (folder / "meta/info.json").write_text(json.dumps({
        "codebase_version": "v3.0", "robot_type": "Franka", "chunks_size": 1000, "fps": fps, "features": features,
        "total_episodes": len(lengths), "total_frames": sum(lengths), "total_tasks": len(lengths),
        "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
        "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"}))
    episode = np.repeat(np.arange(len(lengths)), lengths)
    frame = np.concatenate([np.arange(n) for n in lengths])
    values = pa.array([[float(e), float(f)] for e, f in zip(episode, frame)], type=pa.list_(pa.float32()))
    pq.write_table(pa.table({"action": values, "observation.state": values, "timestamp": pa.array(frame / fps, pa.float32()),
                             "frame_index": frame, "episode_index": episode, "index": np.arange(len(frame)), "task_index": episode}),
                   folder / "data/chunk-000/file-000.parquet")
    names = [f"task {i}" for i in range(len(lengths))]
    pandas = {"index_columns": ["task"], "columns": [{"name": n, "field_name": n, "pandas_type": "", "numpy_type": "", "metadata": None} for n in ("task_index", "task")]}
    pq.write_table(pa.table({"task_index": range(len(lengths)), "task": names}).replace_schema_metadata({"pandas": json.dumps(pandas)}), folder / "meta/tasks.parquet")
    rows, start = [], 0
    for i, n in enumerate(lengths):
        row = {"episode_index": i, "length": n, "tasks": [names[i]], "dataset_from_index": start, "dataset_to_index": start + n,
               "meta/episodes/chunk_index": 0, "meta/episodes/file_index": 0, "data/chunk_index": 0, "data/file_index": 0}
        for cam in core.CAMERAS:
            row.update({f"videos/{cam}/chunk_index": 0, f"videos/{cam}/file_index": 0,
                        f"videos/{cam}/from_timestamp": start / fps, f"videos/{cam}/to_timestamp": (start + n) / fps})
        data = np.array([[i, f] for f in range(n)], float)
        for name in ("action", "observation.state"):
            row.update({f"stats/{name}/{stat}": getattr(data, stat)(0).tolist() for stat in ("min", "max", "mean", "std")})
            row[f"stats/{name}/count"] = [n]
        rows.append(row)
        start += n
    pq.write_table(pa.Table.from_pylist(rows), folder / "meta/episodes/chunk-000/file-000.parquet")
    pixels = b"".join(video_frame(e) for e in episode)
    for cam in core.CAMERAS:
        video = folder / f"videos/{cam}/chunk-000/file-000.mp4"
        video.parent.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "64x48", "-r", str(fps), "-i", "-",
                        "-c:v", "libx264", "-qp", "0", str(video)], input=pixels, check=True)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_exported_dataset_matches_the_collection(workspace):
    make_dataset(workspace / "cache/uploads/abc", [6, 5, 7, 4, 8])
    report, selection = dataset_io.export_selection({"report": KEY, "collection": {"name": "Mine", "episodes": [1, 2, 4]},
                                                     "decisions": {"1": REJECTED, "4": {"status": "approved"}}})
    folder = dataset_io.build_subset(report, selection, lambda message: None)
    with zipfile.ZipFile(folder / "robosift-training.zip") as archive:
        archive.extractall(workspace / "out")
    out = workspace / "out"

    info = json.loads((out / "meta/info.json").read_text())
    assert (info["total_episodes"], info["total_frames"]) == (2, 15)
    for new, (original, length) in enumerate([(2, 7), (4, 8)]):
        data = pq.read_table(out / f"data/chunk-000/file-{new:03d}.parquet")
        assert data["episode_index"].to_pylist() == [new] * length
        assert data["action"].to_pylist() == [[original, frame] for frame in range(length)]
        for cam in core.CAMERAS:
            raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out / f"videos/{cam}/chunk-000/file-{new:03d}.mp4"),
                                           "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"])
            assert raw == video_frame(original) * length

    manifest = json.loads((out / "robosift-selection.json").read_text())
    assert (manifest["selection"], manifest["collection"]) == ("Collection", "Mine")
    assert [(row["episode_index"], row["source_episode"], row.get("decision")) for row in manifest["episodes"]] == [(0, 2, None), (1, 4, "approved")]
    assert manifest["left_out"] == [{"source_episode": 1, "rating": "Excellent", "score": 95, "decision": "rejected", "reason": "hidden"}]
    card = (out / "README.md").read_text()
    assert "1 approved by a person" in card and "1 rejected by a person were left out" in card


def test_new_emoji_are_allowed_in_names_but_hidden_characters_are_not(workspace):
    for name in ("\U0001fae9 tired", "\U0001f469\u200d\U0001f52c lab"):
        assert choose(collection={"name": name, "episodes": [1]})[2]["name"] == name
    for name in ("a\u202eb", "a\u2028b", "\ud800"):
        with pytest.raises(ValueError):
            choose(collection={"name": name, "episodes": [1]})


def test_an_export_without_reviews_keeps_its_earlier_identity(workspace):
    """An upload that was interrupted before collections existed resumes only if the record is unchanged."""
    rows = [{"source_episode": 0, "rating": "Good", "score": 72, "reviewed": False, "episode_index": 0},
            {"source_episode": 1, "rating": "Excellent", "score": 95, "reviewed": False, "episode_index": 1}]
    earlier = json.dumps({"source": "local:test", "revision": "abc", "scorer_version": "1", "selection": "Good and Excellent", "episodes": rows}, sort_keys=True, indent=2)
    folder = workspace / "cache/exports" / hashlib.sha256(("robosift-v1\n" + earlier).encode()).hexdigest()
    folder.mkdir(parents=True)
    (folder / "robosift-training.zip").write_bytes(b"built earlier")
    assert dataset_io.build_subset(*dataset_io.export_selection({"report": KEY}), None) == folder


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_browser_and_server_choose_the_same_episodes(workspace):
    labels = {"Good": ("success", 72), "Excellent": ("success", 95), "Bad": ("failure", 40), "Review": ("unclear", None), "Unscored": (None, None)}
    episodes, decisions, members = [], {}, []
    for label, status, member in itertools.product(labels, (None, "approved", "rejected"), (True, False)):
        number = len(episodes)
        episodes.append({"id": number, "label": label, "outcome": labels[label][0], "score": labels[label][1], "decision": status or "none"})
        if status:
            decisions[str(number)] = {"status": status, "reason": "task"}
        if member:
            members.append(number)
    (workspace / "site/reports" / KEY / "report.json").write_text(json.dumps({"repo": "local:test", "revision": "abc", "version": "1", "episodes": episodes}))
    script = ("const [file, episodes, collection] = process.argv.slice(1); const s = require(file).select(JSON.parse(episodes), JSON.parse(collection));"
              "console.log(JSON.stringify([s.included, s.leftOut].map(list => list.map(ep => ep.id))))")
    for collection in (None, {"name": "Mine", "episodes": members}):
        browser = subprocess.check_output(["node", "-e", script, str(dataset_io.core.ROOT / "site/collections.js"), json.dumps(episodes), json.dumps(collection)])
        assert json.loads(browser) == list(choose(decisions=decisions, collection=collection)[:2])
