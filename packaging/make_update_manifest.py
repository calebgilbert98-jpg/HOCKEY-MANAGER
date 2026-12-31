"""CI: build update payload zip + update.json manifest from dist/.
Usage: python packaging/make_update_manifest.py <version> [dist_dir]
Produces dist/PuckDynasty-v<version>-update.zip and dist/update.json
(the in-app updater verifies the payload against the manifest hash).

Lane K (2026-12-30): stamps the source commit into the payload
(BUILD.json at the install root) and the manifest, so a crash/bug
report names the exact build and a release tag can be checked
against the code that was actually built. Commit comes from
$PD_BUILD_COMMIT, else $GITHUB_SHA, else `git rev-parse HEAD`,
else "unknown" (never guessed). Also refuses to build a payload
whose version disagrees with the repo VERSION files -- a tag/version
mismatch must fail CI, not ship.
"""
import hashlib, json, os, subprocess, sys, zipfile

version = sys.argv[1]
dist = sys.argv[2] if len(sys.argv) > 2 else "dist"
src = os.path.join(dist, "PuckDynasty")
payload = os.path.join(dist, f"PuckDynasty-v{version}-update.zip")

# Version consistency: every version stamp in the repo must agree
# with the version being released.
for _vf in ("VERSION", os.path.join("native_ui", "VERSION")):
    try:
        _v = open(_vf).read().strip()
    except OSError:
        continue
    if _v != version:
        raise SystemExit(
            f"version mismatch: {_vf} says {_v!r}, releasing "
            f"{version!r} -- bump every VERSION file or fix the "
            f"release version; refusing to build the payload")


def _commit():
    for env in ("PD_BUILD_COMMIT", "GITHUB_SHA"):
        if os.environ.get(env):
            return os.environ[env].strip()
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True,
            text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    return "unknown"


commit = _commit()
build_stamp = {"version": version, "commit": commit}
with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED,
                    compresslevel=9) as z:
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in
                   ("saves", "logs", ".rollback", "user_data")]
        for f in files:
            if f == "settings.json":
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, src)
            if rel in ("VERSION", "BUILD", "BUILD.json"):
                continue  # written once below, exactly <version>
            z.write(p, rel)
    # Updater reads install-root VERSION. Write the manifest version
    # itself, never the repo VERSION file: a working-tree bump that
    # does not match <version> would ship a payload whose VERSION
    # disagrees with update.json (and duplicate a dist-root VERSION).
    z.writestr("VERSION", version + "\n")
    z.writestr("BUILD.json", json.dumps(build_stamp, indent=2) + "\n")
    z.writestr("BUILD", commit + "\n")
h = hashlib.sha256(open(payload, "rb").read()).hexdigest()
manifest = {"version": version, "commit": commit,
            "payload_name": os.path.basename(payload),
            "sha256": h, "size": os.path.getsize(payload)}
# payload_url filled by updater from the release asset of the same name.
json.dump(manifest, open(os.path.join(dist, "update.json"), "w"), indent=2)
print(payload, h, commit)
