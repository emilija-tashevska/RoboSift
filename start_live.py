"""Interactive launcher for live scoring on this computer. The key stays in memory."""
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
PORT = 8766
APP = f"http://127.0.0.1:{PORT}/"


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Open Start Live Scoring.command in a terminal to enter your settings privately.")
    try:
        with urlopen(APP + "api/health", timeout=2) as response:
            info = json.load(response)
    except URLError:
        info = None
    if info is not None:
        if info.get("scoring_provider") == "openai":
            print("Live scoring is already running. Close its original terminal window to change the key or spending limit.")
            webbrowser.open(APP + "workspace.html#import")
            return
        raise SystemExit("Another service is using port 8766. Close it before starting live scoring.")

    os.umask(0o077)
    support = Path.home() / "Library" / "Application Support"
    directory = support / "RoboSift"
    ledger = directory / "live-budget.sqlite3"
    previous = support / "Takecheck" / ledger.name
    if previous.is_file() and not ledger.exists():
        ledger = previous
    print("Live scoring sends sampled camera frames and the task instruction to OpenAI.")
    print("The sample report is free to open. Charges begin only when a new dataset is scored.")
    if ledger.exists():
        print("This computer already has a budget. Previous spending still counts toward the total you enter.")
    limit = input("Total USD allowed for this app (for example 2.00): ").strip()
    if not limit:
        raise SystemExit("No limit entered. Live scoring was not started.")
    key = getpass.getpass("OpenAI API key (hidden while typing): ").strip()
    if not key:
        raise SystemExit("No key entered. Live scoring was not started.")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dict(os.environ, ROBOSIFT_SCORER="openai", ROBOSIFT_BUDGET_USD=limit,
               ROBOSIFT_BUDGET_DB=str(ledger))
    # Configure the ledger before handing the key to the scoring process.
    env.pop("OPENAI_API_KEY", None)
    operation = "set-budget" if ledger.exists() else "init-budget"
    subprocess.run([sys.executable, str(ROOT / "live_scoring.py"), operation], env=env, check=True)
    env["OPENAI_API_KEY"] = key
    print("Live scoring is ready. Closing this window stops the service and clears its key.", flush=True)
    os.execve(sys.executable, [sys.executable, str(ROOT / "server.py"), "--port", str(PORT), "--open"], env)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nSetup cancelled.")
