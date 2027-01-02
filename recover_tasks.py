"""Check labels/droid_100_recovered_tasks.json against the published sources.

    python recover_tasks.py CACHE_FOLDER

Downloads about 2.2 GB on the first run: the original DROID-100 recordings, for each
episode's recording path, plus the LeRobot copy and the DROID annotations. Exits with an
error if any stored row differs from the sources, or a recoverable row is missing.
The "video" fields are judgments from watching the clips, so this does not check them.
"""
import json
import mmap
import re
import struct
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

import analyzer

LABELS = Path(__file__).resolve().parent / "labels" / "droid_100_recovered_tasks.json"
ANNOTATION_REV = "bcb840c3b496533e0adf548a54b51f2f00057837"
SHARDS = 31
VARIANTS = ("language_instruction1", "language_instruction2", "language_instruction3")


def sources():
    hub = "https://huggingface.co/"
    files = {name: f"{hub}KarlP/droid/resolve/{ANNOTATION_REV}/{name}"
             for name in ("droid_language_annotations.json", "episode_id_to_path.json")}
    lerobot = f"{hub}datasets/{analyzer.DEMO_REPO}/resolve/{analyzer.DEMO_REV}/"
    files["frames.parquet"] = lerobot + "data/chunk-000/file-000.parquet"
    files["episodes.parquet"] = lerobot + "meta/episodes/chunk-000/file-000.parquet"
    for n in range(SHARDS):
        name = f"r2d2_faceblur-train.tfrecord-{n:05d}-of-{SHARDS:05d}"
        files[name] = "https://storage.googleapis.com/gresearch/robotics/droid_100/1.0.0/" + name
    return files


def download(folder):
    def fetch(item):
        target = folder / item[0]
        if not target.is_file():
            part = target.with_name(target.name + ".part")
            urllib.request.urlretrieve(item[1], part)
            part.replace(target)
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(fetch, sources().items()))


def varint(data, i):
    value = shift = 0
    while True:
        byte = data[i]
        i += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, i
        shift += 7


def fields(data, i, end):
    """Yield (field number, start, end) for the length-delimited fields of a protobuf message."""
    while i < end:
        tag, i = varint(data, i)
        if tag & 7 != 2:
            raise ValueError("Unexpected field type in a DROID record.")
        size, i = varint(data, i)
        yield tag >> 3, i, i + size
        i += size


def read_examples(path, wanted):
    """Read chosen features, as {name: first bytes value or float array}, from a TFRecord file of tf.train.Example messages."""
    with open(path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        i = 0
        while i < len(data):
            size = struct.unpack("<Q", data[i:i + 8])[0]
            start, i = i + 12, i + size + 16
            record = {}
            for _, a, b in fields(data, start, start + size):
                for _, c, d in fields(data, a, b):
                    (_, k0, k1), (_, v0, v1) = fields(data, c, d)
                    name = wanted.get(data[k0:k1].decode())
                    if name:
                        _, l0, l1 = next(fields(data, v0, v1))
                        parts = [data[x:y] for _, x, y in fields(data, l0, l1)]
                        record[name] = parts[0].decode() if name == "path" else np.frombuffer(b"".join(parts), "<f4")
            yield record


def read_records(path):
    """Read recording path and arm state, in the LeRobot order."""
    wanted = {"episode_metadata/file_path": "path", "steps/observation/cartesian_position": "arm",
              "steps/observation/gripper_position": "gripper"}
    for record in read_examples(path, wanted):
        yield record["path"], np.column_stack([record["arm"].reshape(-1, 6), record["gripper"]])


def recording_name(path):
    """Shorten a raw path to LAB/outcome/DATE/TIME, the form episode_id_to_path.json uses."""
    return re.search(r"([^/]+/(?:success|failure)/[^/]+/[^/]+)/trajectory\.h5$", path).group(1)


def recover(folder):
    """Return every episode without task text whose recording has published annotations."""
    annotations = json.loads((folder / "droid_language_annotations.json").read_text())
    ids = {}
    for key, path in json.loads((folder / "episode_id_to_path.json").read_text()).items():
        ids.setdefault(path, []).append(key)
    frames = pq.read_table(folder / "frames.parquet", columns=["episode_index", "observation.state"])
    index = np.array(frames["episode_index"])
    state = np.array(frames["observation.state"].to_pylist(), dtype="f4")
    episodes = pq.read_table(folder / "episodes.parquet", columns=["episode_index", "tasks"]).to_pylist()
    originals = [r for name in sorted(p for p in sources() if "tfrecord" in p) for r in read_records(folder / name)]
    if len(originals) != len(episodes):
        raise ValueError("The original and LeRobot copies have different episode counts.")
    rows = []
    for episode in episodes:
        number = episode["episode_index"]
        path, original = originals[number]
        # The two copies share an order but no ID, so require identical arm motion.
        if not np.array_equal(original, state[index == number]):
            raise ValueError(f"Episode {number} is a different recording in the two copies.")
        if any(task.strip() for task in episode["tasks"]):
            continue
        recording = recording_name(path)
        found = [key for key in ids.get(recording, []) if key in annotations]
        if len(found) > 1:
            raise ValueError(f"Episode {number} matches more than one annotation.")
        if found:
            rows.append({"episode": number, "recording": recording, "annotation_id": found[0],
                         "tasks": [annotations[found[0]][v] for v in VARIANTS]})
    return rows


def main(folder):
    download(folder)
    recovered = recover(folder)
    saved = json.loads(LABELS.read_text())["episodes"]
    stored = [{"episode": r["episode"], "recording": r["recording"], "annotation_id": r["annotation_id"],
               "tasks": [v["text"] for v in r["variants"]]} for r in saved]
    if stored != recovered:
        raise SystemExit("The labels file does not match the published sources.")
    support = [[analyzer.supported(task) for task in row["tasks"]] for row in recovered]
    print(f"{len(recovered)} episodes match the published sources.")
    print(f"Scorer supports: first variant {sum(s[0] for s in support)}, "
          f"any variant {sum(map(any, support))}, every variant {sum(map(all, support))}.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
