# Plan

RoboSift exists to learn robotics data work by building something real: which robot recordings are worth training on, and how can you prove it?

## Where things stand (December 24, 2026)

Works: DROID-100 import, scoring, report UI, corrections, dataset export, spending limit on local paid scoring.

What the saved DROID-100 report shows:

| | Episodes |
|---|---|
| Scored | 30 |
| Judged success | 27 |
| Judged unclear | 3 |
| Judged failure | 0 |
| Not scored: no task text | 54 |
| Not scored: unsupported task | 16 |

Main gaps:

1. **Failure detection has never been tested.** DROID-100 has 19 episodes with `next.reward` of zero throughout. A [dataset audit](https://huggingface.co/datasets/lerobot/droid_100/discussions/2) also reports 19 failures, taken from the original file paths. We have not matched the two lists episode by episode. None of ours were scored, because none has task text. All 30 scored episodes have a reward of 1.
2. **The rating is really just the success judgment.** Success is worth 50 points and Good starts at 50, so every episode judged successful is exported, even at zero visibility.
3. **Success with no visible evidence.** 10 of the 27 successes have a visibility score of 0. In 15, the model's first pass over the full sequence said failure and the per-camera check overruled it. These may be right, since the dataset marks them as successes, but the two passes disagree too often to trust either.
4. **The hosted worker has no spending limit.** `hosting/worker.js` calls OpenAI for any signed-in user with no cap. The local app does have one.
5. **Only one dataset format.** The importer needs DROID's three camera names, 500 episodes at most.

## Milestones

### 1. Know if the scorer works

- Commit a labels file: success or failure for all 100 episodes, with the source of each label
- Recover task text for the 25 episodes the audit found, from the [published DROID annotations](https://huggingface.co/KarlP/droid)
- Write task text for the 19 failures by watching them (owner reviews)
- Add an evaluation script that reports: failures caught, successes wrongly rejected, and how often it says unclear
- Test wrong-task pairs too: a video with a different episode's instruction should not be scored a success

Done when one command prints those numbers and CI runs it against saved results.

### 2. Make the scorer better

- Compare vision models on the same labels, with cost per episode
- Use arm and gripper signals more: grasp, release, pauses, jerky motion, repeated attempts
- Redesign the rating so low visibility can fail an episode
- Add a spending limit to the hosted worker

Done when a change to scoring can be accepted or rejected from the evaluation numbers alone.

### 3. Prove that sifting helps training

- Train a small policy on all episodes, on RoboSift's selection, and on a random selection of the same size
- Compare on held-out episodes, then in simulation

This is the question robotics teams care about. It needs more than 100 episodes and a rented GPU.

### 4. Handle other people's data

- Any LeRobot v3 camera setup, other arms, thousands of episodes
- Near-duplicate detection and coverage: what is missing from this dataset?

## How agents work here

- **Tasks** live in GitHub issues. `agent-ready` means an agent may pick it up. `needs-owner` means it is waiting on a decision.
- **Builder**: a scheduled cloud session. Each run follows `.claude/skills/work-cycle/SKILL.md`: take one task, build it, get it reviewed, merge or hand over.
- **Reviewers**: fresh agents that did not write the code. Scoring, safety, and app, in `.claude/agents/`.
- **Swarms**: started on request, for work that splits into independent pieces, such as labeling 100 episodes or trying five scoring approaches against the same evaluation.
- **Owner**: approves the changes listed in `CLAUDE.md` and sets priorities here.

Start with one builder. Add a second only when pull requests are merging cleanly and the queue is the bottleneck.
