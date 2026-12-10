"""Fetch the configured PR head without changing any existing dirty checkout."""
import os
import subprocess
from pathlib import Path
from dotenv import load_dotenv
from tools.github_pr_client import github_get
import json

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)

def git(*args):
    subprocess.run(["git", *args], check=True)

def main():
    pr = json.loads(github_get()[0])
    if pr["state"] != "open":
        raise RuntimeError("Use an open pull request.")
    repo = os.environ["GITHUB_REPOSITORY"]
    number = int(os.environ["GITHUB_PR_NUMBER"])
    target = ROOT / "repository"
    if target.exists():
        raise RuntimeError("repository/ already exists. Move it aside or check out the correct PR commit manually.")
    git("clone", "--no-checkout", f"https://github.com/{repo}.git", str(target))
    git("-C", str(target), "fetch", "origin", f"refs/pull/{number}/head")
    git("-C", str(target), "checkout", "--detach", pr["head"]["sha"])

if __name__ == "__main__":
    main()
