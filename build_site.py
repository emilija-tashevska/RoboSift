"""Build the shareable, static DROID demonstration with only its public media."""
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "site"
DIST = ROOT / "dist"

def main():
    seed = (SOURCE / "seed.js").read_text()
    report = json.loads(seed.removeprefix("window.TAKECHECK_DEMO=").rstrip(";\n"))
    if report["repo"] != "lerobot/droid_100" or not re.fullmatch("[0-9a-f]{16}", report["id"]):
        raise ValueError("Expected the bundled public DROID report.")
    media_root = Path("reports") / report["id"]
    files = {Path(p) for p in ("index.html", "app.css", "app.js", "seed.js", "comparison/control.js", "comparison/interrupted-c1.mp4")}
    for episode in report["episodes"]:
        paths = episode.get("views", []) + ([episode["poster"]] if episode.get("poster") else [])
        for name in paths:
            path = Path(name)
            if path.parent != media_root:
                raise ValueError("Unexpected media path in the public report.")
            files.add(path)

    # Rebuild from the allowlist so an older report cannot leak into the site.
    if DIST.is_dir():
        shutil.rmtree(DIST)
    for path in sorted(files):
        dest = DIST / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if path == Path("index.html"):
            html = (SOURCE / path).read_text()
            dest.write_text(html.replace('<html lang="en">', '<html lang="en" data-hosting="static">'))
        else:
            shutil.copyfile(SOURCE / path, dest)
    print(f"Prepared {len(files)} files for the DROID-100 demonstration in {DIST}.")

if __name__ == "__main__":
    main()
