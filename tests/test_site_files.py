"""Every browser file must reach both the static site and the Docker image."""
import fnmatch
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def in_build_context(path):
    """Apply .dockerignore: the last matching line wins, and a pattern also covers what is inside a folder."""
    ignored = False
    for line in (ROOT / ".dockerignore").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        pattern = line.lstrip("!").rstrip("/")
        parts = Path(path).parts
        prefixes = ["/".join(parts[:n + 1]) for n in range(len(parts))]
        if pattern == "**" or any(fnmatch.fnmatchcase(p, pattern) for p in prefixes):
            ignored = not line.startswith("!")
    return not ignored


def copied_files():
    sources = []
    for line in re.findall(r"^COPY (.+)$", (ROOT / "Dockerfile").read_text(), re.M):
        sources += [s for s in line.split()[:-1] if "$" not in s]
    return sources


def page_files():
    pages = ["index.html", "workspace.html"]
    found = set(pages)
    for page in pages:
        found |= set(re.findall(r'(?:src|href)="([\w./-]+\.(?:js|css))"', (ROOT / "site" / page).read_text()))
    return found


def test_docker_receives_every_file_it_copies():
    sources = copied_files()
    assert "site/app.js" in sources
    for source in sources:
        path = ROOT / source
        files = [path] if path.is_file() else [f for f in path.rglob("*") if f.is_file()]
        assert files, source
        for file in files:
            assert in_build_context(file.relative_to(ROOT).as_posix()), f"{file.name} is missing from .dockerignore"


def test_private_files_stay_out_of_the_image():
    for path in (".env", "CLAUDE.md", "labels/droid_100.csv", "site/reports/0123456789abcdef/report.json"):
        assert not in_build_context(path)


def test_pages_only_load_files_that_are_shipped():
    docker, static = set(copied_files()), (ROOT / "build_site.py").read_text()
    for name in page_files():
        assert (ROOT / "site" / name).is_file(), name
        assert "site/" + name in docker, f"{name} is missing from the Dockerfile"
        assert f'"{name}"' in static, f"{name} is missing from build_site.py"
