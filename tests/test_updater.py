"""Simulated old->new update: preservation, hash refusal, rollback."""
import io, json, os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from native_ui import updater


def _mk(root, version, extra=""):
    os.makedirs(os.path.join(root, "_internal"), exist_ok=True)
    open(os.path.join(root, "PuckDynasty.exe"), "w").write(f"exe-{version}")
    open(os.path.join(root, "VERSION"), "w").write(version)
    open(os.path.join(root, "_internal", "lib.txt"), "w").write(extra or version)


def main():
    tmp = tempfile.mkdtemp()
    install = os.path.join(tmp, "Programs", "PuckDynasty")
    _mk(install, "0.26.77")
    os.makedirs(os.path.join(install, "saves"))
    open(os.path.join(install, "saves", "career.hm"), "w").write("CAREER")
    open(os.path.join(install, "settings.json"), "w").write('{"fog":true}')

    # Build new payload like CI does.
    new = os.path.join(tmp, "new"); _mk(new, "0.26.78")
    payload = os.path.join(tmp, "PuckDynasty-v0.26.78-update.zip")
    with zipfile.ZipFile(payload, "w") as z:
        for root, _, files in os.walk(new):
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.relpath(p, new))
    sha = updater.sha256(payload)

    # Hash mismatch refused, install untouched.
    try:
        updater.stage_payload(payload, "0" * 64); assert False
    except ValueError:
        pass
    assert open(os.path.join(install, "VERSION")).read() == "0.26.77"

    # Apply: version swaps, career + settings preserved, rollback kept.
    stage = updater.stage_payload(payload, sha)
    updater.apply_update(stage, install, relaunch=False)
    assert open(os.path.join(install, "VERSION")).read() == "0.26.78"
    assert open(os.path.join(install, "saves", "career.hm")).read() == "CAREER"
    assert json.load(open(os.path.join(install, "settings.json")))["fog"]
    assert os.path.isdir(os.path.join(install, ".rollback"))

    # Rollback restores old version, career still there.
    updater.cli(["x", "--rollback", install])
    assert open(os.path.join(install, "VERSION")).read() == "0.26.77"
    assert open(os.path.join(install, "saves", "career.hm")).read() == "CAREER"

    # Version parse + release check against a fake GitHub response.
    assert updater.parse_version("beta32-v0.26.77") == (0, 26, 77)
    rel = {"tag_name": "beta33-v0.26.78", "body": "notes", "assets": [
        {"name": "PuckDynasty-v0.26.78-update.zip",
         "browser_download_url": "https://x/p.zip",
         "digest": f"sha256:{sha}"}]}
    fake = lambda req, timeout=0: io.BytesIO(json.dumps(rel).encode())
    # urlopen returns context manager in real code; BytesIO supports it.
    m = updater.check_for_update("0.26.77", opener=fake)
    assert m["version"] == "0.26.78" and m["sha256"] == sha
    assert updater.check_for_update("0.26.78", opener=fake) is None
    print("test_updater: PASS (update, preserve, hash-refusal, rollback)")


def test_everything():
    assert not main()


if __name__ == "__main__":
    main()
