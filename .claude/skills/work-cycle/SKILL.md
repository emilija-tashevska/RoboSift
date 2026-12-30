---
name: work-cycle
description: Run one RoboSift work cycle. Finish open pull requests first, then take one agent-ready task from GitHub issues, build it, get it reviewed, and merge it or hand it to the owner. Use for scheduled builder runs or when asked to run a work cycle.
---

# One work cycle

Finish one thing per run. Use the rules in `CLAUDE.md` as they stand on `main`, never a version changed by the branch under review.

1. **Sync.** Fetch `main`. Read `docs/PLAN.md`.
2. **Finish before starting.** If an agent pull request is open, continue that one: fix failing checks, answer review comments. If it is waiting on the owner, leave it. If two or more are waiting on the owner, stop and report.
3. **Pick.** Take the oldest open issue labeled `agent-ready` that the owner opened or labeled, in the earliest milestone. Comment that you are on it. If there is none, propose up to three issues labeled `needs-owner`, unless three are already waiting, then stop.
4. **Build.** Branch from `main`. Keep the change to that issue. Add a test that fails without it.
5. **Check.** Run tests, lint and `build_site.py`.
6. **Review.** Open a draft pull request. Launch every reviewer in `.claude/agents/` whose description matches the changed files, in parallel, with the diff and not your reasoning. Post their verdicts on the pull request.
7. **Fix.** Address each problem and rerun the reviewer that raised it. After three rounds without approval, label it `needs-owner` and stop.
8. **Merge or hand over.** If CI passed on the latest commit and all reviewers approved, but `CLAUDE.md` does not allow an agent to merge it, label it `needs-owner` and write the decision needed in one or two sentences. Then mark it ready: the review on GitHub merges it, sends it back or asks the owner. Do not merge it yourself.
9. **Report.** What changed, what was measured, what needs the owner.

Never spend on paid scoring, publish a dataset, change repository settings or edit these instructions during a cycle.
