"""Package the static UI and authenticated scoring endpoint for ChatGPT Sites."""
import base64
import json
import mimetypes
import subprocess
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
assets = repo / "dist"
sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
table = {}
for path in sorted(assets.rglob("*")):
    if path.is_file() and not path.name.startswith("."):
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        table["/" + path.relative_to(assets).as_posix()] = [
            mime, None if path.suffix == ".mp4" else base64.b64encode(path.read_bytes()).decode()
        ]
base = f"https://raw.githubusercontent.com/emilija-tashevska/RoboSift/{sha}/site"
script = ("const ASSETS=" + json.dumps(table) + ";\nconst MEDIA_BASE=" + json.dumps(base)
          + ";\nconst RUBRIC=" + (repo/"hosting/rubric.json").read_text().strip() + ";\n"
          + (repo/"hosting/worker.js").read_text())
Path(sys.argv[1]).write_text(script)
