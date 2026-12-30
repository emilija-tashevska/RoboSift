"""Automatic pull request review: merge what passes, send back what does not, ask when unsure.

Three commands, run as separate steps so that no step holds more access than it needs:

  prepare   finds the pull request and writes its diff and context (reads GitHub)
  review    asks Claude for a verdict (has the Claude key, no GitHub access)
  finish    posts the verdict and merges a pass (writes to GitHub, never calls Claude)

This file always runs from the main branch, so a pull request cannot change its own reviewer.
Code from the pull request is read as text and never run here. Its tests ran in ci.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARKER = "<!-- claude-pr-review"
STATUS = "Claude review"
# Checked in code, not left to Claude. These follow "Who can merge" in CLAUDE.md: they can switch off
# the safeguards, spend money, let people in, or change what the scores are measured against.
# Names match a file or folder at any depth, in upper or lower case.
OWNER_ONLY = {
    ".github", ".claude", "claude.md", "claude.local.md", "agents.md", ".mcp.json",
    ".gitattributes", "conftest.py",
}
# These match only from the top of the repository.
OWNER_ONLY_PATHS = ("docs/plan.md", "site/reports/", "site/seed.js", "site/vendor/")
# Everything outside these is the owner's: scoring, spending, sign-in, uploads, hosting, Docker,
# dependencies, labels and test settings, and any new file or folder that could replace a module
# they import.
FREE = ("site/", "docs/", "tests/")
# A pull request with this label is never merged here, whatever the review says.
HOLD_LABEL = "needs-owner"
MAX_SEND_BACKS = 4
# Saved scores and videos are too big to read as a diff. The file list still names them.
GENERATED = "site/reports"

ITEM = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in ("problem", "where", "fix")},
    "required": ["problem", "where", "fix"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["merge", "send_back", "ask_owner"]},
        "summary": {"type": "string"},
        "blocking": {"type": "array", "items": ITEM},
        "question": {"type": "string"},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "summary", "blocking", "question", "notes"],
    "additionalProperties": False,
}


def gh(path, method="GET", **fields):
    """Call the GitHub API. Raises on failure, so nothing fails quietly."""
    cmd = ["gh", "api", "-X", method, path]
    if fields:
        cmd += ["--input", "-"]
    done = subprocess.run(
        cmd, input=json.dumps(fields) if fields else None, capture_output=True, text=True
    )
    if done.returncode:
        raise RuntimeError(f"GitHub {method} {path} failed: {done.stderr.strip()}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def git(folder, *args):
    return subprocess.run(
        ["git", "-C", str(folder), *args], capture_output=True, text=True, check=True
    ).stdout


def pick_pull(pulls, sha, repo):
    """The open, ready pull request whose newest commit is the one that was tested."""
    for pull in pulls:
        head = pull["head"]
        same_repo = (head.get("repo") or {}).get("full_name") == repo
        if pull["state"] == "open" and not pull["draft"] and head["sha"] == sha and same_repo:
            return pull
    return None


def last_review(comments):
    """The reviewer's own previous comment, if any. Only the bot's comments count."""
    mine = [
        c
        for c in comments
        if c["body"].startswith(MARKER) and c["user"]["login"] == "github-actions[bot]"
    ]
    return mine[-1] if mine else None


def send_backs(comment):
    found = re.match(re.escape(MARKER) + r" send-backs=(\d+)", comment["body"]) if comment else None
    return int(found.group(1)) if found else 0


def all_pages(path):
    items, page = [], 1
    while batch := gh(f"{path}?per_page=100&page={page}"):
        items += batch
        page += 1
    return items


def prepare(work):
    repo, sha = os.environ["REPO"], os.environ["HEAD_SHA"]
    pull = pick_pull(gh(f"repos/{repo}/commits/{sha}/pulls"), sha, repo)
    if not pull:
        print("No open, ready pull request at this commit. Nothing to review.")
        return
    number = pull["number"]
    code = work / "code"
    base = f"origin/{pull['base']['ref']}"
    files = git(code, "diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD").split("\0")
    # Attributes come from the base branch, so a pull request cannot hide its own lines.
    compare = [f"--attr-source={base}", "diff", "--no-renames", f"{base}...HEAD"]
    diff = git(code, *compare, "--", ".", f":(exclude){GENERATED}")
    # Git shows no lines for images, videos, or a text file with a hidden zero byte in it.
    counts = git(code, *compare, "--numstat", "-z").split("\0")
    unreadable = [c.removeprefix("-\t-\t") for c in counts if c.startswith("-\t-\t")]
    previous = last_review(all_pages(f"repos/{repo}/issues/{number}/comments"))
    context = {
        "number": number,
        "title": pull["title"],
        "sha": sha,
        "tests": os.environ["TESTS"],
        "files": [f for f in files if f],
        "unreadable": unreadable,
        "mergeable_base": pull["base"]["ref"] == pull["base"]["repo"]["default_branch"],
        "send_backs": send_backs(previous),
        "previous_id": previous["id"] if previous else None,
    }
    (work / "context.json").write_text(json.dumps(context, indent=1))
    (work / "change.diff").write_text(diff)
    (work / "description.md").write_text(f"# {pull['title']}\n\n{pull['body'] or ''}\n")
    if previous:
        (work / "previous-review.md").write_text(previous["body"])
    gh(f"repos/{repo}/statuses/{sha}", "POST", state="pending", context=STATUS,
       description="Reviewing")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        out.write("found=true\n")


def review(work):
    context = json.loads((work / "context.json").read_text())
    if context["tests"] != "success":
        print("Tests did not pass, so Claude is not asked.")
        return
    prompt = (HERE / "prompt.md").read_text() + "\n\n" + (HERE / "rules.md").read_text()
    prompt += "\n\nFiles changed:\n" + "\n".join(context["files"])
    done = subprocess.run(
        [
            "claude", "-p", "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
            "--model", os.environ.get("REVIEW_MODEL", "claude-opus-5-6"), "--effort", "high",
            "--max-budget-usd", os.environ.get("REVIEW_BUDGET_USD", "3"),
            # Reading only: no commands, no network, no settings taken from the pull request.
            "--restricted", "--strict-mcp-config", "--tools", "Read,Grep,Glob",
            "--no-session-persistence",
        ],
        input=prompt, cwd=work, capture_output=True, text=True,
    )
    (work / "answer.json").write_text(done.stdout)
    try:
        answer = json.loads(done.stdout)
        print("Cost in USD:", answer.get("total_cost_usd"))
        if answer.get("is_error"):
            print("Claude stopped with an error:", answer.get("result") or answer.get("subtype"))
    except ValueError:
        print("Claude gave no readable answer:", done.stderr[-500:] or done.stdout[-500:])


def read_answer(text):
    """Claude's verdict, or None when the review did not finish properly."""
    try:
        answer = json.loads(text)
        verdict = answer["structured_output"]
        if answer.get("is_error") or not all(k in verdict for k in SCHEMA["required"]):
            return None
        return verdict if verdict["verdict"] in SCHEMA["properties"]["verdict"]["enum"] else None
    except (ValueError, KeyError, TypeError):
        return None


def owner_only(path):
    path = path.lower()
    if path != "readme.md" and not path.startswith(FREE):
        return True
    return not OWNER_ONLY.isdisjoint(path.split("/")) or path.startswith(OWNER_ONLY_PATHS)


def decide(context, answer):
    """Turn Claude's answer into one outcome. Fixed rules win over Claude's opinion."""
    if context["tests"] != "success":
        problem = {"problem": "The automatic tests did not pass.", "where": "the ci check",
                   "fix": "Open the failed ci run, fix the cause and push again."}
        return {"outcome": "send_back", "summary": "Not reviewed yet, because the tests failed.",
                "blocking": [problem], "question": "", "notes": []}
    if answer is None:
        return {"outcome": "error", "summary": "The review could not finish, so nothing was merged.",
                "blocking": [], "question": "", "notes": []}

    result = {**answer, "outcome": answer["verdict"]}
    if result["outcome"] == "merge" and result["blocking"]:
        result["outcome"] = "send_back"
    if result["outcome"] == "send_back" and context["send_backs"] >= MAX_SEND_BACKS:
        result["outcome"] = "ask_owner"
        result["question"] = (
            f"This was already sent back {context['send_backs']} times and still has problems. "
            "Should work on it continue, or should it be closed?"
        )
    if result["outcome"] == "merge":
        guarded = [f for f in context["files"] if owner_only(f)]
        if guarded:
            result["outcome"] = "ask_owner"
            result["question"] = (
                "The review found no problems, but this changes files only you can approve ("
                + ", ".join(guarded[:5]) + (" and more" if guarded[5:] else "")
                + "). Merge it if you agree with the summary above."
            )
        elif context["unreadable"]:
            result["outcome"] = "ask_owner"
            result["question"] = (
                "The review found no problems, but it cannot see inside these files: "
                + ", ".join(context["unreadable"][:5]) + ". Did you expect them to change?"
            )
        elif context["held"]:
            result["outcome"] = "ask_owner"
            result["question"] = (
                f"The review found no problems, but this is labeled {HOLD_LABEL}, so it waits for "
                "you. Merge it if you agree with the summary above."
            )
        elif not context["mergeable_base"]:
            result["outcome"] = "ask_owner"
            result["question"] = "This does not go into the main branch. Should it be merged?"
    return result


HEADINGS = {
    "merge": "✅ Passed. Merging it now.",
    "send_back": "🔁 Sent back. These need fixing before it can be merged.",
    "ask_owner": "🙋 Needs the owner's decision.",
    "error": "⚠️ The review did not run properly.",
}


def comment_body(result, context, owner, run_url):
    count = context["send_backs"]
    if result["outcome"] == "send_back" and context["tests"] == "success":
        count += 1
    parts = [f"{MARKER} send-backs={count} -->", f"## {HEADINGS[result['outcome']]}",
             result["summary"]]
    if result["outcome"] == "ask_owner":
        parts.append(f"@{owner} {result['question']}")
    if result["outcome"] == "error":
        parts.append(f"@{owner} The [run log]({run_url}) says why. The usual cause is a missing "
                     "or expired Claude key. Re-run that job once it is fixed.")
    if result["blocking"]:
        parts.append("\n".join(
            f"{i}. **{b['problem']}**\n   Where: {b['where']}\n   Fix: {b['fix']}"
            for i, b in enumerate(result["blocking"], 1)))
    if result["outcome"] == "send_back":
        parts.append("Push the fixes to this branch and it is reviewed again automatically.")
    if result["notes"]:
        parts.append("Worth knowing, not blocking:\n" + "\n".join(f"- {n}" for n in result["notes"]))
    parts.append(f"---\n_Reviewed commit {context['sha'][:7]} · [log]({run_url})_")
    return re.sub(r"sk-ant-[\w-]+", "[key removed]", "\n\n".join(parts))


def finish(work):
    repo, owner, run_url = os.environ["REPO"], os.environ["OWNER"], os.environ["RUN_URL"]
    context = json.loads((work / "context.json").read_text())
    pull = pick_pull([gh(f"repos/{repo}/pulls/{context['number']}")], context["sha"], repo)
    if not pull:
        # The newer commit gets its own review. A verdict on this one would only confuse.
        gh(f"repos/{repo}/statuses/{context['sha']}", "POST", state="error", context=STATUS,
           description="Outdated: the pull request changed during the review", target_url=run_url)
        print("The pull request changed or closed during the review, so nothing is posted.")
        return
    # Read now, not before the review, so a label added in the meantime counts.
    context["held"] = HOLD_LABEL in [label["name"] for label in pull["labels"]]
    answer_file = work / "answer.json"
    result = decide(context, read_answer(answer_file.read_text()) if answer_file.exists() else None)
    number, sha = context["number"], context["sha"]

    def report(state, description):
        gh(f"repos/{repo}/statuses/{sha}", "POST", state=state, context=STATUS,
           description=description, target_url=run_url)

    # A fresh comment each time, so whoever watches the pull request is notified.
    gh(f"repos/{repo}/issues/{number}/comments", "POST",
       body=comment_body(result, context, owner, run_url))
    if context["previous_id"]:
        gh(f"repos/{repo}/issues/comments/{context['previous_id']}", "DELETE")

    if result["outcome"] == "merge":
        report("success", "Passed")
        try:
            # "sha" makes GitHub refuse if anything was pushed after the review.
            gh(f"repos/{repo}/pulls/{number}/merge", "PUT", merge_method="squash", sha=sha)
        except RuntimeError as error:
            gh(f"repos/{repo}/issues/{number}/comments", "POST",
               body=f"It passed, but GitHub refused the merge: {error}\n\nIf the branch conflicts "
                    "with main, or has newer commits, update it and it is reviewed again.")
            raise
        # GitHub does not start checks after a merge made by a workflow, so start them here.
        gh(f"repos/{repo}/actions/workflows/ci.yml/dispatches", "POST", ref="main")
    elif result["outcome"] == "send_back":
        report("failure", "Sent back with comments")
    elif result["outcome"] == "ask_owner":
        report("pending", "Waiting for the owner's decision")
    else:
        report("error", "The review did not run properly")
        sys.exit("The review did not finish. See the previous step.")


def main_broken(_work):
    """Two changes can each pass and still clash once both are merged. Say so loudly."""
    repo, sha = os.environ["REPO"], os.environ["HEAD_SHA"]
    text = (f"@{os.environ['OWNER']} The tests on the main branch fail since commit {sha[:7]}. "
            f"[See the failed run]({os.environ['CI_URL']}).")
    pulls = gh(f"repos/{repo}/commits/{sha}/pulls")
    if pulls:
        gh(f"repos/{repo}/issues/{pulls[0]['number']}/comments", "POST", body=text)
    else:
        gh(f"repos/{repo}/issues", "POST", title="Tests fail on the main branch", body=text)


if __name__ == "__main__":
    commands = {"prepare": prepare, "review": review, "finish": finish, "main-broken": main_broken}
    commands[sys.argv[1]](Path(os.environ.get("WORK", ".")).resolve())
