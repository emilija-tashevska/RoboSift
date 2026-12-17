"""Materialize a standalone LeRobot v3 selection with lossless camera clips."""

import json
import math
import re
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

EPISODES = "meta/episodes/chunk-000/file-000.parquet"
DATA = "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet"
VIDEO = "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"
INFO_FIELDS = {
    "codebase_version",
    "robot_type",
    "chunks_size",
    "fps",
    "features",
    "data_path",
    "video_path",
    "data_files_size_in_mb",
    "video_files_size_in_mb",
    "total_chunks",
    "total_videos",
}


def put_parquet(table, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, dest, compression="zstd")


def replace_column(table, name, values):
    field = table.schema.field(name)
    return table.set_column(table.schema.get_field_index(name), field, pa.array(values, type=field.type))


def video_stream(path):
    result = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,pix_fmt,width,height,avg_frame_rate,nb_frames,color_range,color_space,color_transfer,color_primaries",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(result)["streams"][0]


def cut_video(source, out, start_time, end_time, length, fps, stream):
    # Published timestamps can have small rounding errors after concatenation.
    start = round(start_time * fps)
    end = round(end_time * fps)
    if (
        start < 0
        or end - start != length
        or abs(start_time * fps - start) > 0.25
        or abs(end_time * fps - end) > 0.25
        or Fraction(stream["avg_frame_rate"]) != fps
    ):
        raise ValueError("Camera timestamps do not align with the selected frame sequence.")
    out.parent.mkdir(parents=True, exist_ok=True)
    # Seek just before the frame's exact presentation time to avoid rounding it up.
    seek = max(0, (start - 0.25) / fps)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-ss",
            f"{seek:.9f}",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-frames:v",
            str(length),
            "-fps_mode",
            "passthrough",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-qp",
            "0",
            "-threads",
            "2",
            "-pix_fmt",
            stream["pix_fmt"],
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
    )
    encoded = video_stream(out)
    same_fields = ("width", "height", "pix_fmt", "color_space", "color_transfer", "color_primaries")
    if (
        int(encoded["nb_frames"]) != length
        or Fraction(encoded["avg_frame_rate"]) != fps
        or any(stream.get(k) != encoded.get(k) for k in same_fields)
        or stream.get("color_range", "tv") != encoded.get("color_range", "tv")
    ):
        raise ValueError("The lossless clip does not match its source camera format or frame count.")
    return encoded


def update_index_stats(meta, name, values):
    values = np.asarray(values)
    prefix = f"stats/{name}/"
    measures = {
        "min": values.min(),
        "max": values.max(),
        "mean": values.mean(),
        "std": values.std(),
        "count": len(values),
    }
    for key in list(meta):
        if key.startswith(prefix):
            stat = key[len(prefix) :]
            if stat in measures:
                meta[key] = [float(measures[stat]) if stat in ("mean", "std") else int(measures[stat])]
            elif re.fullmatch(r"q\d{2}", stat):
                meta[key] = [float(np.quantile(values, int(stat[1:]) / 100))]
            else:
                raise ValueError(f"Unsupported index statistic {stat}.")


def pool_stats(episodes, features):
    """Combine population moments, weighted by the number of source samples per feature."""
    pooled = {}
    for name in features:
        prefix = f"stats/{name}/"
        if prefix + "mean" not in episodes[0]:
            continue

        samples = [
            {k[len(prefix) :]: np.asarray(v) for k, v in row.items() if k.startswith(prefix)}
            for row in episodes
        ]
        counts = np.array([int(sample["count"].item()) for sample in samples])
        means = np.stack([sample["mean"] for sample in samples])
        weights = counts / counts.sum()
        mean = np.average(means, axis=0, weights=weights)
        variance = np.average(
            np.stack([sample["std"] ** 2 for sample in samples]) + (means - mean) ** 2,
            axis=0,
            weights=weights,
        )
        pooled[name] = {
            "min": np.min([sample["min"] for sample in samples], axis=0).tolist(),
            "max": np.max([sample["max"] for sample in samples], axis=0).tolist(),
            "count": [int(counts.sum())],
            "mean": mean.tolist(),
            "std": np.sqrt(variance).tolist(),
        }
        # LeRobot aggregates optional per-episode quantiles by their sample counts.
        for stat in samples[0]:
            if re.fullmatch(r"q\d{2}", stat):
                pooled[name][stat] = np.average(
                    np.stack([sample[stat] for sample in samples]), axis=0, weights=weights
                ).tolist()
    return pooled


def build(source, dest, selected):
    if (
        not isinstance(selected, list)
        or not selected
        or any(type(i) is not int or i < 0 for i in selected)
        or len(set(selected)) != len(selected)
    ):
        raise ValueError("Select one or more distinct, nonnegative episode IDs.")
    info = json.loads((source / "meta/info.json").read_text())
    if info["codebase_version"] != "v3.0" or info["data_path"] != DATA or info["video_path"] != VIDEO:
        raise ValueError("This export supports standard LeRobot v3 dataset paths.")
    info = {k: v for k, v in info.items() if k in INFO_FIELDS}
    fps, features = info["fps"], info["features"]
    if "action" not in features or "observation.state" not in features:
        raise ValueError("Include the robot actions and observations to export a training dataset.")

    cameras = [k for k, spec in features.items() if spec["dtype"] == "video"]
    if not cameras or any(cam in (".", "..") or not re.fullmatch(r"[\w.]+", cam) for cam in cameras):
        raise ValueError("Expected standard DROID camera feature names.")
    tables = [
        pq.ParquetFile(path).read() for path in sorted(source.glob("meta/episodes/chunk-*/file-*.parquet"))
    ]
    episodes = pa.concat_tables(tables)
    # Select only dataset fields. Arbitrary collection notes and custom metadata stay in the source.
    headers = {
        "episode_index",
        "length",
        "tasks",
        "dataset_from_index",
        "dataset_to_index",
        "meta/episodes/chunk_index",
        "meta/episodes/file_index",
        "data/chunk_index",
        "data/file_index",
    }
    for camera in cameras:
        headers.update(
            f"videos/{camera}/{key}" for key in ("chunk_index", "file_index", "from_timestamp", "to_timestamp")
        )
    headers.update(
        key
        for key in episodes.column_names
        if key.startswith("stats/") and key[6:].rsplit("/", 1)[0] in features
    )
    episodes = episodes.select(
        [key for key in episodes.column_names if key in headers]
    ).replace_schema_metadata(None)
    if (
        "stats/action/count" not in episodes.column_names
        or "stats/observation.state/count" not in episodes.column_names
    ):
        raise ValueError("Training export requires the LeRobot per-episode action and state statistics.")
    chosen = episodes.filter(pc.is_in(episodes["episode_index"], value_set=pa.array(selected)))
    rows = {row["episode_index"]: row for row in chosen.to_pylist()}
    if len(rows) != len(selected) or chosen.num_rows != len(selected):
        raise ValueError("The dataset has missing or duplicate episode metadata.")
    task_table = pq.ParquetFile(source / "meta/tasks.parquet").read()
    task_meta = json.loads((task_table.schema.metadata or {}).get(b"pandas", b"{}"))
    index_cols = task_meta.get("index_columns", [])
    if len(index_cols) != 1 or not isinstance(index_cols[0], str):
        raise ValueError("Expected the standard task lookup table indexed by task text.")
    task_table = task_table.select(["task_index", index_cols[0]])
    task_meta["columns"] = [c for c in task_meta["columns"] if c["field_name"] in task_table.column_names]
    task_table = task_table.replace_schema_metadata({b"pandas": json.dumps(task_meta).encode()})
    original_tasks = task_table["task_index"].to_pylist()
    task_rows = {old: i for i, old in enumerate(original_tasks)}
    task_ids = {}
    metadata = []
    decoded = {}
    offset = 0
    for new, original in enumerate(selected):
        row = rows[original]
        chunk, file = divmod(new, int(info["chunks_size"]))
        loc = {"chunk_index": chunk, "file_index": file}
        source_data = source / DATA.format(
            chunk_index=row["data/chunk_index"], file_index=row["data/file_index"]
        )
        data = pq.read_table(source_data, filters=[("episode_index", "=", original)])
        data = data.select([k for k in features if k not in cameras]).replace_schema_metadata(None)
        length = row["length"]
        if length <= 0 or data.num_rows != length or data["frame_index"].to_pylist() != list(range(length)):
            raise ValueError(f"Episode {original} has missing, duplicated or out-of-order frames.")
        if not np.allclose(data["timestamp"].to_numpy(), np.arange(length) / fps, atol=1e-3, rtol=0):
            raise ValueError(f"Episode {original} has timestamps inconsistent with its frame rate.")
        new_tasks = []
        for old in data["task_index"].to_pylist():
            if old not in task_rows:
                raise ValueError("A frame references a missing task.")
            new_tasks.append(task_ids.setdefault(old, len(task_ids)))
        for col, values in (
            ("task_index", new_tasks),
            ("episode_index", np.full(length, new)),
            ("index", np.arange(offset, offset + length)),
        ):
            data = replace_column(data, col, values)
            update_index_stats(row, col, values)
        put_parquet(data, dest / DATA.format(**loc))
        for cam in cameras:
            prefix = f"videos/{cam}/"
            source_video = source / VIDEO.format(
                video_key=cam, chunk_index=row[prefix + "chunk_index"], file_index=row[prefix + "file_index"]
            )
            if source_video not in decoded:
                decoded[source_video] = video_stream(source_video)
            stream = cut_video(
                source_video,
                dest / VIDEO.format(video_key=cam, **loc),
                row[prefix + "from_timestamp"],
                row[prefix + "to_timestamp"],
                length,
                fps,
                decoded[source_video],
            )
            row.update(
                {
                    prefix + "chunk_index": chunk,
                    prefix + "file_index": file,
                    prefix + "from_timestamp": 0.0,
                    prefix + "to_timestamp": length / fps,
                }
            )
            spec = features[cam]
            spec.setdefault("info", dict(spec.get("video_info", {})))
            for key in ("info", "video_info"):
                if key in spec:
                    spec.setdefault(key, {}).update(
                        {
                            "video.width": stream["width"],
                            "video.height": stream["height"],
                            "video.codec": stream["codec_name"],
                            "video.pix_fmt": stream["pix_fmt"],
                            "video.fps": float(fps),
                            "has_audio": False,
                        }
                    )
        row.update(
            {
                "episode_index": new,
                "data/chunk_index": chunk,
                "data/file_index": file,
                "dataset_from_index": offset,
                "dataset_to_index": offset + length,
                "meta/episodes/chunk_index": 0,
                "meta/episodes/file_index": 0,
            }
        )
        metadata.append(row)
        offset += length
    tasks = task_table.take([task_rows[old] for old in task_ids])
    put_parquet(replace_column(tasks, "task_index", range(len(task_ids))), dest / "meta/tasks.parquet")
    put_parquet(pa.Table.from_pylist(metadata, schema=episodes.schema), dest / EPISODES)
    info.update(
        {
            "total_episodes": len(selected),
            "total_frames": offset,
            "total_tasks": len(task_ids),
            "splits": {"train": f"0:{len(selected)}"},
        }
    )
    if "total_videos" in info:
        info["total_videos"] = len(selected) * len(cameras)
    if "total_chunks" in info:
        info["total_chunks"] = math.ceil(len(selected) / info["chunks_size"])
    (dest / "meta/info.json").write_text(json.dumps(info, indent=2, allow_nan=False))
    (dest / "meta/stats.json").write_text(json.dumps(pool_stats(metadata, features), indent=2, allow_nan=False))


def main():
    source, output, indices = sys.argv[1:]
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    dest = output / "clean"
    if dest.exists():
        raise ValueError("A clean dataset already exists at this destination.")
    with tempfile.TemporaryDirectory(dir=output) as temp:
        stage = Path(temp) / "clean"
        build(Path(source), stage, json.loads(indices))
        stage.rename(dest)


if __name__ == "__main__":
    main()
