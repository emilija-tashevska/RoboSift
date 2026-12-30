"""Run with: python3 -m unittest discover -s .github/pr-review"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import review as r

GOOD = {"verdict": "merge", "summary": "Fine.", "blocking": [], "question": "", "notes": []}
BUG = {"problem": "Loses episodes", "where": "a.py:1", "fix": "Keep them"}


def ctx(**changes):
    base = {"number": 1, "sha": "a" * 40, "tests": "success", "files": ["site/app.js"],
            "mergeable_base": True, "send_backs": 0, "previous_id": None, "held": False,
            "unreadable": []}
    return {**base, **changes}


def outcome(answer=GOOD, **changes):
    return r.decide(ctx(**changes), answer)["outcome"]


class Decide(unittest.TestCase):
    def test_clean_pass_merges(self):
        self.assertEqual(outcome(), "merge")

    def test_failed_tests_never_merge(self):
        for state in ("failure", "timed_out", "action_required", ""):
            self.assertEqual(outcome(tests=state), "send_back")

    def test_missing_review_never_merges(self):
        self.assertEqual(outcome(answer=None), "error")

    def test_pass_with_blocking_problem_is_sent_back(self):
        self.assertEqual(outcome({**GOOD, "blocking": [BUG]}), "send_back")

    def test_guarded_files_go_to_owner(self):
        for name in (".github/workflows/ci.yml", ".github/pr-review/rules.md", "CLAUDE.md",
                     "site/claude.md", ".claude/agents/x.md", ".mcp.json", "Dockerfile",
                     "requirements.txt", "analyzer.py", "live_scoring.py", "server.py", "dataset_io.py",
                     "build_site.py", "pytest.ini", "sqlite3.py", "hmac/__init__.py", ".gitattributes",
                     "tests/conftest.py", "docs/PLAN.md", "site/seed.js",
                     "hosting/worker.js", "labels/droid_100.csv", "site/reports/x/ep-000.json"):
            self.assertEqual(outcome(files=["site/app.js", name]), "ask_owner", name)
        for name in ("site/app.js", "docs/notes.md", "tests/test_labels.py", "README.md"):
            self.assertEqual(outcome(files=[name]), "merge", name)

    def test_guarded_files_with_a_bug_still_go_back(self):
        answer = {**GOOD, "verdict": "send_back", "blocking": [BUG]}
        self.assertEqual(outcome(answer, files=["CLAUDE.md"]), "send_back")

    def test_files_the_review_cannot_read_go_to_owner(self):
        self.assertEqual(outcome(unreadable=["site/app.js"]), "ask_owner")

    def test_a_held_pull_request_goes_to_owner(self):
        self.assertEqual(outcome(held=True), "ask_owner")

    def test_other_base_branch_goes_to_owner(self):
        self.assertEqual(outcome(mergeable_base=False), "ask_owner")

    def test_endless_send_backs_reach_the_owner(self):
        answer = {**GOOD, "verdict": "send_back", "blocking": [BUG]}
        self.assertEqual(outcome(answer, send_backs=r.MAX_SEND_BACKS - 1), "send_back")
        self.assertEqual(outcome(answer, send_backs=r.MAX_SEND_BACKS), "ask_owner")


class ReadAnswer(unittest.TestCase):
    def test_only_a_complete_answer_counts(self):
        ok = {"is_error": False, "structured_output": GOOD}
        self.assertEqual(r.read_answer(json.dumps(ok)), GOOD)
        for bad in ("", "not json", "[]", "{}", json.dumps({**ok, "is_error": True}),
                    json.dumps({"structured_output": None}),
                    json.dumps({"structured_output": {"verdict": "merge"}}),
                    json.dumps({"structured_output": {**GOOD, "verdict": "yes"}})):
            self.assertIsNone(r.read_answer(bad), bad)


class PickPull(unittest.TestCase):
    def pull(self, **changes):
        head = {"sha": "abc", "repo": {"full_name": "me/repo"}, **changes.pop("head", {})}
        return {"state": "open", "draft": False, "head": head, **changes}

    def test_only_an_open_ready_pull_at_the_tested_commit(self):
        good = self.pull()
        bad = [self.pull(state="closed"), self.pull(draft=True), self.pull(head={"sha": "old"}),
               self.pull(head={"repo": {"full_name": "other/repo"}}), self.pull(head={"repo": None})]
        self.assertIs(r.pick_pull([*bad, good], "abc", "me/repo"), good)
        self.assertIsNone(r.pick_pull(bad, "abc", "me/repo"))


class Prepare(unittest.TestCase):
    def test_a_pull_request_cannot_hide_its_own_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder) / "code"
            code.mkdir()

            def commit(message):
                r.git(code, "add", "-A")
                r.git(code, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)

            r.git(code, "init", "-q")
            (code / "app.js").write_text("check()\n")
            (code / "zero.js").write_text("check()\n")
            commit("base")
            r.git(code, "update-ref", "refs/remotes/origin/main", "HEAD")
            (code / "app.js").write_text("removed()\n")
            (code / "zero.js").write_text("/*\0*/ removed()\n")
            (code / ".gitattributes").write_text("app.js -diff\n")
            commit("change")
            sha = r.git(code, "rev-parse", "HEAD").strip()
            pull = {"number": 1, "title": "t", "body": "", "state": "open", "draft": False,
                    "head": {"sha": sha, "repo": {"full_name": "me/repo"}},
                    "base": {"ref": "main", "repo": {"default_branch": "main"}}}

            def gh(path, method="GET", **_fields):
                return [pull] if path.endswith("/pulls") else []

            env = {"REPO": "me/repo", "HEAD_SHA": sha, "TESTS": "success",
                   "GITHUB_OUTPUT": str(Path(folder) / "out")}
            with mock.patch.object(r, "gh", gh), mock.patch.dict(os.environ, env):
                r.prepare(Path(folder))
            self.assertIn("-check()", (Path(folder) / "change.diff").read_text())
            context = json.loads((Path(folder) / "context.json").read_text())
            self.assertEqual(context["unreadable"], ["zero.js"])


class Finish(unittest.TestCase):
    """Runs the last step against a pretend GitHub and returns what it wrote there."""

    def writes(self, **pull):
        head = {"sha": "a" * 40, "repo": {"full_name": "me/repo"}, **pull.pop("head", {})}
        now = {"state": "open", "draft": False, "head": head, "labels": [], **pull}
        written = []

        def gh(path, method="GET", **_fields):
            if method == "GET":
                return now
            written.append(f"{method} {path.removeprefix('repos/me/repo/')}")

        env = {"REPO": "me/repo", "OWNER": "owner", "RUN_URL": "https://log"}
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "context.json").write_text(json.dumps(ctx()))
            (work / "answer.json").write_text(json.dumps({"structured_output": GOOD}))
            with mock.patch.object(r, "gh", gh), mock.patch.dict(os.environ, env):
                r.finish(work)
        return written

    def test_a_pass_is_merged_and_main_is_tested(self):
        self.assertEqual(self.writes()[-2:],
                         ["PUT pulls/1/merge", "POST actions/workflows/ci.yml/dispatches"])

    def test_a_label_added_during_the_review_stops_the_merge(self):
        self.assertEqual(self.writes(labels=[{"name": r.HOLD_LABEL}]),
                         ["POST issues/1/comments", f"POST statuses/{'a' * 40}"])

    def test_an_outdated_review_says_nothing_and_merges_nothing(self):
        for change in ({"head": {"sha": "b" * 40}}, {"state": "closed"}, {"draft": True}):
            self.assertEqual(self.writes(**change), [f"POST statuses/{'a' * 40}"])


class Workflow(unittest.TestCase):
    def test_it_waits_for_the_ci_workflow_by_its_real_name(self):
        folder = r.HERE.parent / "workflows"
        name = (folder / "ci.yml").read_text().splitlines()[0].removeprefix("name: ")
        self.assertIn(f"workflows: [{name}]", (folder / "pr-review.yml").read_text())

    def test_ci_can_be_started_after_a_merge(self):
        self.assertIn("workflow_dispatch:", (r.HERE.parent / "workflows" / "ci.yml").read_text())

    def test_an_older_commit_cannot_cancel_the_review_of_a_newer_one(self):
        text = (r.HERE.parent / "workflows" / "pr-review.yml").read_text()
        group = next(line for line in text.splitlines() if line.strip().startswith("group:"))
        self.assertIn("workflow_run.head_sha", group)


class Comment(unittest.TestCase):
    def body(self, answer, **changes):
        context = ctx(**changes)
        return r.comment_body(r.decide(context, answer), context, "owner", "https://log")

    def as_comment(self, body, login="github-actions[bot]"):
        return {"id": 1, "body": body, "user": {"login": login}}

    def test_send_backs_are_counted_across_reviews(self):
        body = self.body({**GOOD, "verdict": "send_back", "blocking": [BUG]}, send_backs=2)
        self.assertEqual(r.send_backs(r.last_review([self.as_comment(body)])), 3)

    def test_failed_tests_do_not_use_up_a_send_back(self):
        body = self.body(None, tests="failure", send_backs=2)
        self.assertEqual(r.send_backs(self.as_comment(body)), 2)

    def test_other_peoples_comments_are_ignored(self):
        self.assertIsNone(r.last_review([self.as_comment(r.MARKER + " send-backs=0 -->", "x")]))

    def test_owner_is_only_mentioned_when_needed(self):
        self.assertNotIn("@owner", self.body(GOOD))
        self.assertIn("@owner", self.body({**GOOD, "verdict": "ask_owner", "question": "Ok?"}))
        self.assertIn("@owner", self.body(None))

    def test_a_key_is_never_posted(self):
        self.assertNotIn("sk-ant-x", self.body({**GOOD, "summary": "found sk-ant-x1-abc"}))


if __name__ == "__main__":
    unittest.main()
