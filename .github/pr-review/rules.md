## What to check in this repository, most important first

This is RoboSift: it scores robot demonstration recordings and exports the good ones as a training
dataset. The owner uses it to learn robotics data work. `code/CLAUDE.md` has the working rules. You
can only read. If it needs trying in a browser or on real data before it is safe, and the
description does not say that was done, choose `ask_owner`.

**1. Scores and exports are right**
- Frame indexing, time units, frame rate, camera order, missing values and episode boundaries,
  especially the last frame. Actions, states, timestamps and video stay aligned in an export.
- The scorer never sees the label it is judged against, such as `next.reward`.
- A change to scoring behaviour bumps `VERSION` in `analyzer.py`. Saved scores in `site/reports/`
  come from the scorer, never from a hand edit.

**2. Claims are honest**
- No text calls a score accurate without a number from labeled episodes, with failures reported
  separately from successes. The interface says what the code really does.

**3. Money, keys and private data are safe**
- Every paid request goes through `live_scoring.assess`, reserves its maximum cost first, and stops
  when the ledger is missing, frozen or full. Tests never call a paid service.
- This repository is public: no keys, tokens, ledgers, personal details or private recordings in
  code, tests, logs, `site/` or the Docker image.
- ZIP paths, dataset paths, URLs, episode numbers and model output are checked before they reach a
  file, a command or HTML. Host, origin and password checks still cover every route.

**4. Nothing fails silently**
- A download, video or scoring failure is shown as a failure, never as an empty or good result.

**5. It does what it says, and the tests prove it**
- The change matches its description and has no real bugs.
- New behaviour and each bug fix has a test that would fail without the change. No test is deleted,
  skipped or loosened just to pass.
- A new file under `site/` is added to `build_site.py`, and to `Dockerfile` and `.dockerignore`
  where the hosted app needs it.

## Only the owner decides

- score weights, thresholds, prompts, model choice or evaluation labels
- spending limits, API keys, sign-in, or what data leaves the machine
- dependencies, Docker, hosting or CI
- `CLAUDE.md`, `.claude/` or `docs/PLAN.md`
- deleting data, or publishing anything outside this repository
- a new feature or a change of direction
