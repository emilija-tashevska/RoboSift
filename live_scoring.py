"""Optional OpenAI vision scoring with a persistent, cumulative standard-token budget."""
import argparse
import contextlib
import http.client
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

# Standard USD rates for this exact snapshot. No tools, other models or tiers.
# https://developers.openai.com/api/docs/models/gpt-4o-mini
MODEL = "gpt-4o-mini-2024-07-18"
CONTEXT_TOKENS = 128_000
INPUT_NANODOLLARS = 150
OUTPUT_NANODOLLARS = 600
MAX_OUTPUT_TOKENS = 260
CENT = 10_000_000


class ScoringUnavailable(Exception):
    """Stop the job; completed episode assessments can be reused on retry."""


def setting(name, default=""):
    """Read the RoboSift setting first, honoring the original environment if absent."""
    return os.environ.get("ROBOSIFT_" + name, os.environ.get("TAKECHECK_" + name, default))


def provider():
    name = setting("SCORER", "local").strip().lower()
    if name not in ("local", "openai"):
        raise ScoringUnavailable("Set ROBOSIFT_SCORER to local or openai.")
    return name


def budget_limit():
    value = setting("BUDGET_USD").strip()
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,2})?", value):
        raise ScoringUnavailable("Set ROBOSIFT_BUDGET_USD to a positive USD amount with up to two decimal places.")
    dollars, _, fraction = value.partition(".")
    limit = (int(dollars) * 100 + int(fraction.ljust(2, "0"))) * CENT
    if not limit:
        raise ScoringUnavailable("The spending limit is zero. Live scoring is paused.")
    return limit


def budget_path():
    value = setting("BUDGET_DB")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ScoringUnavailable("Set ROBOSIFT_BUDGET_DB to an absolute, persistent private file path.")
    path = path.resolve()
    root = Path(__file__).resolve().parent
    if any(d in path.parents for d in (root / "site", root / "dist", root / ".git")):
        raise ScoringUnavailable("Choose a budget file outside the published site and Git storage.")
    return path


@contextlib.contextmanager
def database():
    # rw (not rwc) prevents an absent/deleted mount from silently renewing the budget.
    try:
        with contextlib.closing(sqlite3.connect(budget_path().as_uri()+"?mode=rw", uri=True, timeout=10)) as db:
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db
    except sqlite3.Error:
        raise ScoringUnavailable("The budget ledger is unavailable. Check the persistent file and its permissions.") from None


def totals(db):
    row = db.execute("SELECT ceiling, frozen FROM budget WHERE id=1").fetchone()
    if row is None:
        raise ScoringUnavailable("The live scoring ledger has no authorized limit.")
    spent, = db.execute("SELECT COALESCE(SUM(amount),0) FROM requests").fetchone()
    return min(row[0], budget_limit()), spent, bool(row[1])


def worst_cost(output_tokens):
    # Reserve the entire possible input, including all image tokens and message
    # overhead. This requires no tokenizer assumptions, and cached input costs less.
    return CONTEXT_TOKENS * INPUT_NANODOLLARS + output_tokens * OUTPUT_NANODOLLARS


def check_funds(db, amount):
    ceiling, spent, frozen = totals(db)
    if frozen:
        raise ScoringUnavailable("Live scoring is paused because the provider returned unexpected billing information.")
    if spent + amount > ceiling:
        raise ScoringUnavailable("Live scoring has reached its spending limit. Each request needs up to two cents of headroom.")


def check_ready():
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        raise ScoringUnavailable("Set the OpenAI API key on the scoring server to enable live scoring.")
    with database() as db:
        check_funds(db, worst_cost(MAX_OUTPUT_TOKENS))


def reserve(output_tokens):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        amount = worst_cost(output_tokens)
        check_funds(db, amount)
        return db.execute("INSERT INTO requests(amount) VALUES (?)", (amount,)).lastrowid


def reconcile(request_id, reply, output_tokens):
    usage = reply.get("usage")
    if not isinstance(usage, dict):
        raise ScoringUnavailable("Usage was unavailable. The maximum charge remains reserved. Retry the analysis when ready.")
    n_in, n_out = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if (type(n_in) is not int or not 0 < n_in <= CONTEXT_TOKENS
            or type(n_out) is not int or not 0 <= n_out <= output_tokens
            or usage.get("total_tokens", n_in+n_out) != n_in+n_out
            or reply.get("model") != MODEL or reply.get("service_tier") != "default"):
        with database() as db:
            db.execute("UPDATE budget SET frozen=1 WHERE id=1")
        raise ScoringUnavailable("Unexpected model, billing tier or usage. The maximum charge remains reserved and live scoring is paused.")
    with database() as db:
        db.execute("UPDATE requests SET amount=? WHERE id=?", (n_in*INPUT_NANODOLLARS+n_out*OUTPUT_NANODOLLARS, request_id))


def send_request(key, payload):
    # Fixed TLS origin. No redirect following, SDK retries or browser-supplied endpoint.
    conn = http.client.HTTPSConnection("api.openai.com", timeout=180)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(payload).encode(), {
            "Authorization": "Bearer " + key, "Content-Type": "application/json",
        })
        response = conn.getresponse()
        if response.status != 200:
            raise ScoringUnavailable(f"OpenAI returned HTTP {response.status}. Check the server key, billing and model access. The maximum charge remains reserved.")
        return json.loads(response.read(1_000_000))
    except (http.client.HTTPException, OSError, ValueError, UnicodeError):
        raise ScoringUnavailable("The OpenAI response could not be confirmed. The maximum charge remains reserved.") from None
    finally:
        conn.close()


def assess(content, output_tokens):
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise ScoringUnavailable("The scoring server needs an OpenAI API key.")
    if type(output_tokens) is not int or not 0 < output_tokens <= MAX_OUTPUT_TOKENS:
        raise ScoringUnavailable("The requested response exceeds the live scorer's limit.")
    payload = {"model":MODEL, "service_tier":"default", "store":False, "temperature":0,
               "max_completion_tokens":output_tokens, "response_format":{"type":"json_object"},
               "messages":[{"role":"user","content":content}]}
    request_id = reserve(output_tokens)
    reply = send_request(key, payload)
    if not isinstance(reply, dict):
        raise ScoringUnavailable("OpenAI returned an unreadable response. The maximum charge remains reserved.")
    reconcile(request_id, reply, output_tokens)
    try:
        choice = reply["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError()
        result = json.loads(choice["message"]["content"])
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (KeyError, TypeError, ValueError, IndexError):
        raise ScoringUnavailable("OpenAI returned an incomplete assessment. Usage was recorded. Completed episodes can be reused on retry.") from None


def admin(command):
    if command == "init-budget":
        path, ceiling = budget_path(), budget_limit()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.close(os.open(path, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600))
        except FileExistsError:
            raise ScoringUnavailable("The budget ledger already exists. Use status or set-budget to retain its history.") from None
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE budget(id INTEGER PRIMARY KEY CHECK(id=1), ceiling INTEGER NOT NULL, frozen INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE requests(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount>=0))")
            db.execute("INSERT INTO budget(id,ceiling) VALUES(1,?)", (ceiling,))
    elif command == "set-budget":
        with database() as db:
            db.execute("UPDATE budget SET ceiling=? WHERE id=1", (budget_limit(),))
    with database() as db:
        ceiling, spent, frozen = totals(db)
    print(f"Effective limit ${ceiling/1e9:.2f}. Model usage and pending reservations ${spent/1e9:.6f}.")
    if frozen:
        print("Live scoring is paused for billing verification.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init-budget","set-budget","status"))
    try:
        admin(parser.parse_args().command)
    except (ScoringUnavailable, OSError) as err:
        sys.exit(str(err))
