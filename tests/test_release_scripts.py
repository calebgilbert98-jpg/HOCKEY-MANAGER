"""The scripts the release build runs, and the rights its jobs hold."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packaging"))


def _workflow(name):
    with open(os.path.join(ROOT, ".github", "workflows", name),
              encoding="utf-8") as fh:
        return fh.read()


def test_bundle_check_names_every_missing_module(monkeypatch):
    import validate_bundle as check
    monkeypatch.chdir(ROOT)
    want = check.expected_modules()
    assert {"game_manager", "native_ui.updater", "native_ui.screens.draft",
            "native_ui.dialogs.modal"} <= want
    setup = {"native_ui", "native_ui.launcher_app", "native_ui.launcher_core",
             "native_ui.launcher_content", "native_ui.updater",
             "native_ui.app_icon", "native_ui.brand", "user_paths",
             "crash_report"}
    assert check.problems(want, setup) == []
    bad = " ".join(check.problems(
        want - {"game_manager"} | {"native_ui.screens.stray"},
        setup - {"user_paths"}))
    assert "game_manager" in bad and "stray" in bad and "user_paths" in bad


def test_discord_words_and_long_posts():
    import post_to_discord as discord
    ui, ai = discord.CATEGORIES["ui"][1], discord.CATEGORIES["gameplay"][1]
    assert not discord.matches("Rebuild the suite guide", ui)
    assert not discord.matches("Fix the main menu again", ai)
    assert discord.matches("UI: two screens tidied", ui)
    lines = [f"- commit {i} " + "x" * 90 for i in range(60)]
    posts = discord.messages("v1 UI updates:", lines)
    assert len(posts) > 1 and max(map(len, posts)) <= 2000
    assert sum(p.count("- commit") for p in posts) == 60
    assert discord.payload("@everyone")["allowed_mentions"] == {"parse": []}


def test_actions_are_pinned_and_only_the_release_job_can_write():
    for name in ("build-native.yml", "tests.yml"):
        uses = re.findall(r"uses: (actions\S+|softprops\S+)", _workflow(name))
        assert uses and all(re.search(r"@[0-9a-f]{40}$", u) for u in uses)
    build = _workflow("build-native.yml")
    assert build.count("contents: write") == 1
    release = build[build.index("\n  release:"):build.index("\n  announce:")]
    assert "contents: write" in release
    assert "--prerelease=false --latest" in release
    assert "pip install" not in release
