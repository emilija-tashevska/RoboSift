"""Local dataset uploads and private Hugging Face exports."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path, PurePosixPath

import analyzer as core

EXPORT_LOCK = threading.Lock()
ALLOWED = re.compile(r"meta/(?:info\.json|stats\.json|tasks\.parquet|episodes/chunk-\d+/file-\d+\.parquet)|data/chunk-\d+/file-\d+\.parquet|videos/[\w.]+/chunk-\d+/file-\d+\.mp4")


def read_upload(stream, size):
    """Stage only known LeRobot files. Keep all private input outside the website."""
    uploads = core.CACHE / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=uploads) as tmp:
        stage = Path(tmp) / "dataset"
        archive = Path(tmp) / "input.zip"
        digest = hashlib.sha256()
        with archive.open("wb") as out:
            while size:
                data = stream.read(min(size, 1024 * 1024))
                if not data:
                    raise ValueError("Upload interrupted. Select the ZIP again.")
                out.write(data)
                digest.update(data)
                size -= len(data)
        revision = digest.hexdigest()
        dest = uploads / revision
        if dest.is_dir():
            return revision, dest
        with zipfile.ZipFile(archive) as z:
            files = [f for f in z.infolist() if not f.is_dir() and not f.filename.startswith("__MACOSX/")]
            if len(files) > 10000 or sum(f.file_size for f in files) > core.MAX_BYTES:
                raise ValueError("Use a dataset ZIP smaller than 2 GB with at most 10,000 files.")
            manifests = [PurePosixPath(f.filename) for f in files if PurePosixPath(f.filename).parts[-2:] == ("meta", "info.json")]
            if len(manifests) != 1:
                raise ValueError("Choose a ZIP containing one LeRobot dataset with meta/info.json.")
            root = manifests[0].parent.parent
            seen = set()
            for f in files:
                path = PurePosixPath(f.filename)
                if path.is_absolute() or ".." in path.parts or "\\" in f.filename or stat.S_ISLNK(f.external_attr >> 16):
                    raise ValueError("The dataset ZIP contains an unsafe file path.")
                if not path.is_relative_to(root):
                    continue
                name = str(path.relative_to(root))
                if not ALLOWED.fullmatch(name):
                    continue
                if name in seen or f.flag_bits & 1:
                    raise ValueError("The dataset ZIP has duplicate or encrypted files.")
                seen.add(name)
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(f) as source, target.open("xb") as out:
                    shutil.copyfileobj(source, out, 1024 * 1024)
        validate_source(stage)
        try:
            stage.rename(dest)
        except OSError:
            if not dest.is_dir():
                raise
        return revision, dest


def validate_source(folder):
    info = json.loads((folder / "meta/info.json").read_text())
    core.validate_info(info)
    if (info.get("data_path") != "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet"
        or info.get("video_path") != "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"):
        raise ValueError("This release accepts the standard LeRobot v3 file layout.")
    if any(not re.fullmatch(r"[\w.]+", k) for k in info["features"]):
        raise ValueError("Unsupported feature name in the dataset.")
    for path in ("meta/episodes", "data", "videos"):
        if not (folder / path).is_dir():
            raise ValueError("Include the episode metadata, frame data and all three camera streams.")
    return info


def export_selection(payload):
    key = payload.get("report")
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{16}", key):
        raise ValueError("Open a completed report first.")
    report_file = core.SITE / "reports" / key / "report.json"
    if not report_file.is_file():
        raise ValueError("The selected report is unavailable in this workspace.")
    report = json.loads(report_file.read_text())
    changes = payload.get("corrections", {})
    if not isinstance(changes, dict):
        raise ValueError("Invalid review corrections.")
    selected = []
    for episode in report["episodes"]:
        if not episode.get("outcome"):
            continue
        patch = changes.get(str(episode["id"]))
        label, score = episode["label"], episode["score"]
        if patch is not None:
            if not isinstance(patch, dict):
                raise ValueError("Invalid review correction.")
            metrics = [patch.get(k) for k in ("visibility", "use", "quality")]
            if patch.get("outcome") not in ("success", "failure", "unclear") or any(type(v) is not int or not 0 <= v <= 100 for v in metrics):
                raise ValueError("Invalid review correction.")
            score, label = core.aggregate(patch["outcome"], *metrics)
        if label in ("Good", "Excellent"):
            selected.append({"source_episode":episode["id"], "rating":label, "score":score, "reviewed":patch is not None})
    if not selected:
        raise ValueError("This report has no Good or Excellent episodes to export.")
    return report, sorted(selected, key=lambda row: row["source_episode"])


def build_subset(report, selected, progress):
    manifest = {"source":report["repo"], "revision":report["revision"], "scorer_version":report["version"],
                "selection":"Good and Excellent", "episodes":[dict(row, episode_index=i) for i,row in enumerate(selected)]}
    serial = json.dumps(manifest, sort_keys=True, indent=2)
    key = hashlib.sha256(("robosift-v1\n" + serial).encode()).hexdigest()
    exports = core.CACHE / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    dest = exports / key
    with EXPORT_LOCK:
        if (dest / "robosift-training.zip").is_file():
            return dest
        with tempfile.TemporaryDirectory(dir=exports) as tmp:
            stage = Path(tmp)
            if report["repo"].startswith("local:"):
                source = core.CACHE / "uploads" / report["revision"]
            else:
                source = core.CACHE / report["repo"] / report["revision"]
                if not (source / "meta/tasks.parquet").is_file() or not (source / "videos").is_dir():
                    source = core.fetch_dataset(report["repo"], report["revision"], progress)
            validate_source(source)
            progress(f"Building a LeRobot dataset from {len(selected)} selected episodes…")
            result = subprocess.run([sys.executable, str(core.ROOT / "split_dataset.py"), str(source), str(stage),
                                     json.dumps([r["source_episode"] for r in selected])],
                                    capture_output=True, timeout=3600)
            if result.returncode:
                detail = result.stderr.decode(errors="replace").splitlines()[-1:]
                raise ValueError("The LeRobot export failed. " + (detail[0][:170] if detail else "Check the source dataset."))
            dataset = stage / "clean"
            (dataset / "robosift-selection.json").write_text(serial)
            droid = report["repo"] == core.DEMO_REPO and report["revision"] == core.DEMO_REV
            credit = "\nDROID recordings by Khazatsky et al., [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [Source](https://droid-dataset.github.io/). The recordings were selected and re-encoded.\n" if droid else ""
            card = "---\ntags:\n- robotics\n- lerobot\n" + ("license: cc-by-4.0\n" if droid else "") + "---\n# RoboSift training selection\n\n"
            (dataset / "README.md").write_text(card + f"{len(selected)} Good or Excellent episodes selected from {report['repo']} at revision {report['revision']}. See robosift-selection.json for the mapping to original episode IDs and scores.\n" + credit)
            # Package only standard dataset files and provenance. Library caches stay local.
            with zipfile.ZipFile(stage / "robosift-training.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                for file in sorted(dataset.rglob("*")):
                    if file.is_file() and not any(part.startswith(".") for part in file.relative_to(dataset).parts):
                        z.write(file, file.relative_to(dataset))
            stage.rename(dest)
    return dest


def publish_subset(folder, destination, token):
    from huggingface_hub import HfApi, get_token
    from huggingface_hub.errors import HfHubHTTPError
    token = token or get_token()
    if not token:
        raise ValueError("Enter a Hugging Face write token or sign in locally with hf auth login.")
    client = HfApi(endpoint="https://huggingface.co", token=token)
    # Keep a receipt outside the dataset. A retry may only continue the same
    # selection on the exact, private revision originally created for it.
    receipt_name = hashlib.sha256(destination.encode()).hexdigest() + ".json"
    receipts = core.CACHE / "hub-exports"
    receipts.mkdir(parents=True, exist_ok=True)
    receipt = receipts / receipt_name
    try:
        if receipt.is_file():
            saved = json.loads(receipt.read_text())
            remote = client.repo_info(destination, repo_type="dataset")
            known = {folder.name}
            if saved["selection"] != folder.name:
                # Prior releases keyed this same manifest without the export format prefix.
                manifest = (folder / "clean" / "robosift-selection.json").read_bytes()
                known.add(hashlib.sha256(manifest).hexdigest())
            if saved["selection"] not in known or remote.sha != saved["revision"] or not remote.private:
                raise ValueError("The destination changed or belongs to a different selection. Choose a new dataset name.")
            if saved["complete"]:
                return "https://huggingface.co/datasets/" + destination
            parent = remote.sha
        else:
            client.create_repo(destination, repo_type="dataset", private=True, exist_ok=False)
            remote = client.repo_info(destination, repo_type="dataset")
            if not remote.private or any(f.rfilename != ".gitattributes" for f in (remote.siblings or [])):
                raise ValueError("The new destination already has content or is public. Choose a new private dataset.")
            parent = remote.sha
        if not isinstance(parent, str) or not re.fullmatch("[a-f0-9]{40}", parent):
            raise ValueError("Hugging Face did not confirm the new dataset revision.")
    except HfHubHTTPError as err:
        raise ValueError("Could not open a new private Hugging Face dataset. Check the token, namespace and that the name is unused.") from err

    def record(sha, complete):
        temp = receipt.with_suffix(".tmp")
        temp.write_text(json.dumps({"revision":sha, "selection":folder.name, "complete":complete}))
        temp.replace(receipt)

    record(parent, False)
    try:
        commit = client.upload_folder(repo_id=destination, repo_type="dataset", folder_path=str(folder / "clean"),
                                     allow_patterns=["data/**", "videos/**", "meta/**", "README.md", "robosift-selection.json"],
                                     parent_commit=parent, commit_message="Add RoboSift training selection")
    except Exception as err:
        raise ValueError("The upload did not finish. Your ZIP is available locally. Retry this selection to resume the private export.") from err
    record(commit.oid, True)
    return "https://huggingface.co/datasets/" + destination
