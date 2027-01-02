FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /opt/robosift
RUN apt-get update && apt-get install -y --no-install-recommends curl ffmpeg && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY analyzer.py server.py dataset_io.py split_dataset.py live_scoring.py hosted_server.py ./
COPY hosting/rubric.json ./hosting/
COPY site/vendor ./site/vendor
COPY site/sensors ./site/sensors
COPY site/browser-import.js site/episode-score.js site/app.css site/workspace.css site/filters.js site/player.js site/sensors.js site/reviews.js site/review-page.js site/collections.js site/collections-page.js site/explore.js site/app.js site/dataset-actions.css site/dataset-actions.js site/home.css site/home.js site/index.html site/workspace.html site/seed.js ./site/
COPY site/assets/franka-arm.webp ./site/assets/
COPY site/comparison/control.js site/comparison/interrupted-c1.mp4 ./site/comparison/
ARG DEMO_REPORT=2527414c299d9e00
COPY site/reports/${DEMO_REPORT}/ep-*.mp4 site/reports/${DEMO_REPORT}/ep-*.jpg site/reports/${DEMO_REPORT}/ep-*.json site/reports/${DEMO_REPORT}/report.json ./site/reports/${DEMO_REPORT}/
RUN useradd --uid 1000 --create-home app && install -d -m 0700 -o app -g app /state \
    && python -c 'import json,pathlib; p=pathlib.Path("site"); r=json.loads((p/"seed.js").read_text().split("=",1)[1].rstrip(";\n")); assert {v.name for v in (p/"reports").iterdir()} == {r["id"]}; assert json.loads((p/"reports"/r["id"]/"report.json").read_text()) == r' \
    && mv site/reports bundled-reports && ln -s /state/reports site/reports
USER 1000:1000
ENV ROBOSIFT_SCORER=openai ROBOSIFT_CACHE=/state/cache ROBOSIFT_BUDGET_DB=/state/budget.sqlite3
EXPOSE 8766
CMD ["python", "hosted_server.py"]
