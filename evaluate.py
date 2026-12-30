"""Compare a saved DROID-100 report with the outcome labels. Reads two files, calls nothing."""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "site/reports/2527414c299d9e00/report.json"
LABELS = ROOT / "labels/droid_100.csv"
# The dataset the labels were written for. Episode numbers mean nothing in any other.
SOURCE = ("lerobot/droid_100", "87301a2d2e99340e2010c9ef0f1d8e780b08aaf9")
# Episodes left out of every count, and why. Empty this to count them as labeled.
LEFT_OUT = {42: "filed as a success, but the dataset audit says the remote is dropped"}
OUTCOMES = ("success", "failure", "unclear")


def read_labels(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    labels = {int(r["episode"]): r["outcome"] for r in rows}
    if not rows or len(labels) != len(rows) or not set(labels.values()) <= {"success", "failure"}:
        raise ValueError("The labels need one success or failure row per episode.")
    return labels


def compare(report, labels, left_out=LEFT_OUT):
    """Return, for each labeled outcome, what the scorer answered and why it did not."""
    if (report.get("repo"), report.get("revision")) != SOURCE:
        raise ValueError(f"The labels only cover {SOURCE[0]} at revision {SOURCE[1]}.")
    episodes = {e["id"]: e for e in report["episodes"]}
    if len(episodes) != len(report["episodes"]) or set(episodes) != set(labels):
        raise ValueError("The report and the labels do not cover the same episodes.")
    groups = {name: {"answers": Counter(), "unscored": Counter()} for name in ("failure", "success")}
    for number, truth in labels.items():
        episode = episodes[number]
        if episode["label"] != "Unscored" and episode.get("outcome") not in OUTCOMES:
            raise ValueError(f"Episode {number} is scored but has no valid outcome.")
        if number in left_out:
            continue
        # An episode that failed partway through scoring can hold an outcome but stays Unscored.
        if episode["label"] == "Unscored":
            groups[truth]["unscored"][plain(episode.get("reason") or "No reason recorded.")] += 1
        else:
            groups[truth]["answers"][episode["outcome"]] += 1
    return groups


def plain(text):
    """Keep report text on one line, without terminal control characters."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def share(count, total):
    return f"{count} of {total} scored ({100 * count / total:.1f}%)"


def describe(report, labels, left_out=LEFT_OUT):
    groups = compare(report, labels, left_out)
    lines = [f"{report['repo']}, scorer version {plain(report['version'])}, model {plain(report['model'])}"]
    for truth, title, wrong in (
        ("failure", "Labeled failures", "Wrongly called successes"),
        ("success", "Labeled successes", "Wrongly called failures"),
    ):
        answers, unscored = groups[truth]["answers"], groups[truth]["unscored"]
        scored, missed = sum(answers.values()), sum(unscored.values())
        lines += ["", f"{title}: {scored + missed}"]
        if scored:
            opposite = "success" if truth == "failure" else "failure"
            right = "Caught" if truth == "failure" else "Called successes"
            lines += [f"  {name}: {share(answers[key], scored)}" for name, key in
                      ((right, truth), (wrong, opposite), ("Answered unclear", "unclear"))]
        else:
            lines.append(f"  No labeled {'failures' if truth == 'failure' else 'successes'} have been scored,"
                         " so there is nothing to measure.")
        lines.append(f"  Not scored: {missed}")
        lines += [f"    {count}: {reason}" for reason, count in sorted(unscored.items(), key=lambda x: (-x[1], x[0]))]
    episodes = {e["id"]: e for e in report["episodes"]}
    for number in sorted(set(left_out) & set(labels)):
        episode = episodes[number]
        answer = "not scored" if episode["label"] == "Unscored" else f"scorer answered {episode['outcome']}"
        lines += ["", f"Left out: episode {number}, {left_out[number]} ({answer})."]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, default=REPORT, help="report.json to check (default: the bundled one)")
    args = parser.parse_args(argv)
    try:
        print(describe(json.loads(args.report.read_text(encoding="utf-8")), read_labels(LABELS)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        sys.exit(f"Could not evaluate {args.report}: {err}")


if __name__ == "__main__":
    main()
