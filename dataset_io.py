"""Local dataset uploads and private Hugging Face exports."""
import hashlib
import json
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unicodedata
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


# Control, formatting, lone surrogate and line separator characters. Joiners are needed by some scripts and emoji.
# isprintable() would also refuse emoji newer than this Python.
HIDDEN, JOINERS = ("Cc", "Cf", "Cs", "Zl", "Zp"), "\u200c\u200d"
REJECT_REASONS = ("task", "hidden", "instruction", "motion", "recording", "other")


def assessed_score(values):
    """Work out a rating from an assessment sent by the browser. Never trust a score or rating it sends."""
    if not isinstance(values, dict):
        raise ValueError("Invalid review correction.")
    metrics = [values.get(k) for k in ("visibility", "use", "quality")]
    if values.get("outcome") not in ("success", "failure", "unclear") or any(type(v) is not int or not 0 <= v <= 100 for v in metrics):
        raise ValueError("Invalid review correction.")
    return core.aggregate(values["outcome"], *metrics)


def chosen_collection(payload, known):
    """The saved collection to export, or None to export by rating and approval."""
    collection = payload.get("collection")
    if collection is None:
        return None, None
    name, ids = (collection.get("name"), collection.get("episodes")) if isinstance(collection, dict) else (None, None)
    if not isinstance(name, str) or not name.strip() or len(name) > 60 or any(unicodedata.category(c) in HIDDEN and c not in JOINERS for c in name):
        raise ValueError("Invalid collection name.")
    if not isinstance(ids, list) or any(type(i) is not int or i not in known for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("The collection has episodes that are not in this report.")
    if not ids:
        raise ValueError("This collection has no episodes.")
    return name.strip(), set(ids)


def export_selection(payload):
    """Choose the episodes to export. Returns the report and what to build: a name, the rows and what was left out.

    A collection exports the episodes in it. Without one, Good, Excellent and approved episodes are exported.
    Either way, an episode a person rejected is left out.
    """
    key = payload.get("report")
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{16}", key):
        raise ValueError("Open a completed report first.")
    report_file = core.SITE / "reports" / key / "report.json"
    if not report_file.is_file():
        raise ValueError("The selected report is unavailable in this workspace.")
    report = json.loads(report_file.read_text())
    changes, live, decisions = (payload.get(k, {}) for k in ("corrections", "live_scores", "decisions"))
    if not all(isinstance(v, dict) for v in (changes, live, decisions)):
        raise ValueError("Invalid review corrections.")
    name, members = chosen_collection(payload, {episode["id"] for episode in report["episodes"]})
    rows, left_out = [], []
    for episode in report["episodes"]:
        number = str(episode["id"])
        label, score, scored_live, patch = episode["label"], episode["score"], False, None
        if not episode.get("outcome") and number in live:
            score, label = assessed_score(live[number])
            scored_live = True
        if (episode.get("outcome") or scored_live) and changes.get(number) is not None:
            patch = changes[number]
            score, label = assessed_score(patch)
        decision = decisions.get(number)
        status = None
        if decision is not None:
            status = decision.get("status") if isinstance(decision, dict) else None
            if status not in ("approved", "rejected") or (status == "rejected" and decision.get("reason") not in REJECT_REASONS):
                raise ValueError("Invalid review decision.")
        good = label in ("Good", "Excellent")
        if not (episode["id"] in members if members is not None else good or status == "approved"):
            continue
        row = {"source_episode":episode["id"], "rating":label, "score":score, "reviewed":patch is not None}
        if scored_live:
            row["scored_live"] = True
        if status == "rejected":
            left_out.append({"source_episode":episode["id"], "rating":label, "score":score, "decision":"rejected", "reason":decision["reason"]})
        else:
            rows.append(dict(row, decision="approved") if status else row)
    if not rows:
        raise ValueError("Every episode in this collection was rejected." if members else "This report has no Good, Excellent or approved episodes to export.")
    by_id = lambda row: row["source_episode"]
    return report, {"name":name, "rows":sorted(rows, key=by_id), "left_out":sorted(left_out, key=by_id)}


def describe(selection):
    """Plain sentences for the dataset card. A person's approval and the scorer's rating are counted separately."""
    rows = selection["rows"]
    approved = sum(row.get("decision") == "approved" for row in rows)
    rated = sum(row["rating"] in ("Good", "Excellent") and "decision" not in row for row in rows)
    neither = len(rows) - approved - rated
    parts = []
    if approved:
        parts.append(f"{approved} approved by a person")
    if rated:
        parts.append(f"{rated} rated Good or Excellent, without an approval")
    if neither:
        parts.append(f"{neither} with neither an approval nor a Good or Excellent rating")
    source = "a collection saved in RoboSift" if selection["name"] else "the report"
    text = f"{len(rows)} episodes selected from {source}: {', '.join(parts)}."
    if selection["left_out"]:
        text += f" {len(selection['left_out'])} rejected by a person were left out."
    return text


def build_subset(report, selection, progress):
    selected = selection["rows"]
    manifest = {"source":report["repo"], "revision":report["revision"], "scorer_version":report["version"],
                "selection":"Good and Excellent", "episodes":[dict(row, episode_index=i) for i,row in enumerate(selected)]}
    # Without a collection or decisions the manifest stays as it was, so an unfinished upload can still be resumed.
    if selection["name"]:
        manifest.update(selection="Collection", collection=selection["name"])
    elif any("decision" in row for row in selected) or selection["left_out"]:
        manifest["selection"] = "Good, Excellent and approved"
    if selection["left_out"]:
        manifest["left_out"] = selection["left_out"]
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
            (dataset / "README.md").write_text(card + f"{describe(selection)} Source: {report['repo']} at revision {report['revision']}. See robosift-selection.json for the original episode IDs, scores and review decisions.\n" + credit)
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
