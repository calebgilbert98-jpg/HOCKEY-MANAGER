"""Announce a release in the Quickmuck #dev-updates forum.

The Releases thread always gets the announcement. The other threads get the
commits since the last release that match their words, and nothing when none
do. A Discord failure warns and never fails the release.
"""
import json
import os
import re
import subprocess
import urllib.request

LIMIT = 2000   # Discord's longest message

THREADS = {
    "releases": "1557519153404055593",
    "gameplay": "1557494907105443873",
    "playtest": "1557494914927824898",
    "ui": "1557494927116476526",
}

CATEGORIES = {
    "ui": ("UI", ["ui", "hub", "screen", "launcher", "panel", "theme",
                  "visual"]),
    "gameplay": ("Gameplay", ["sim", "blocker", "roster", "trade", "ai",
                              "exploit", "mechanic", "gameplay"]),
    "playtest": ("Playtest", ["bot", "playtest", "730", "sim run"]),
}


def matches(subject, words):
    """Whole words only: "ui" must not find "build"."""
    return any(re.search(rf"\b{re.escape(word)}s?\b", subject, re.I)
               for word in words)


def messages(heading, lines):
    """``lines`` under ``heading``, split where Discord would cut them."""
    out, text = [], heading
    for line in lines:
        line = line[:LIMIT - len(heading) - 1]
        if len(text) + 1 + len(line) > LIMIT:
            out.append(text)
            text = heading
        text += "\n" + line
    return out + [text]


def payload(content):
    # Commit subjects can hold an @name; nobody is pinged by them.
    return {"content": content, "allowed_mentions": {"parse": []}}


def post(token, thread, content):
    request = urllib.request.Request(
        f"https://discord.com/api/v10/channels/{thread}/messages",
        data=json.dumps(payload(content)).encode("utf-8"),
        headers={"Authorization": f"Bot {token}",
                 "Content-Type": "application/json",
                 "User-Agent": "PuckDynastyBot/1.0"},
        method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30):
            print(f"Posted to thread {thread}")
    except Exception as error:
        print(f"::warning::Discord post to {thread} failed: {error}")


def _git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True,
                          timeout=120)
    if done.returncode:
        print(f"::warning::git {args[0]} failed: {done.stderr.strip()}")
        return []
    return [line.strip() for line in done.stdout.splitlines()
            if line.strip()]


def commits_since_last_release(version):
    """Subjects since the newest release tag before this one. Needs the
    tags and history (checkout with fetch-depth: 0)."""
    tags = [tag for tag in _git("tag", "--list", "native-v*",
                                "--sort=-v:refname")
            if tag != f"native-v{version}"]
    if not tags:
        print("::warning::no earlier release tag; thread posts skipped")
        return []
    return _git("log", f"{tags[0]}..HEAD", "--oneline", "--no-decorate")


def main():
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        print("::warning::DISCORD_BOT_TOKEN is not set; nothing posted")
        return
    version = os.environ["APP_VERSION"]
    repo = os.environ["GITHUB_REPOSITORY"]
    post(token, THREADS["releases"],
         f"v{version} is live! Download: https://github.com/{repo}"
         f"/releases/tag/native-v{version}")
    commits = commits_since_last_release(version)
    for key, (label, words) in CATEGORIES.items():
        found = [f"- {commit}" for commit in commits
                 if matches(commit, words)]
        if found:
            for text in messages(f"v{version} {label} updates:", found):
                post(token, THREADS[key], text)


if __name__ == "__main__":
    main()
