"""CI: build update payload zip + update.json manifest from dist/.
Usage: python packaging/make_update_manifest.py <version> [dist_dir]
Produces dist/PuckDynasty-v<version>-update.zip and dist/update.json
(the in-app updater verifies the payload against the manifest hash).
"""
import hashlib, json, os, sys, zipfile

version = sys.argv[1]
dist = sys.argv[2] if len(sys.argv) > 2 else "dist"
src = os.path.join(dist, "PuckDynasty")
payload = os.path.join(dist, f"PuckDynasty-v{version}-update.zip")
with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in
                   ("saves", "logs", ".rollback", "user_data")]
        for f in files:
            if f == "settings.json":
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, src)
            if rel == "VERSION":
                continue  # written once below, exactly <version>
            z.write(p, rel)
    # Updater reads install-root VERSION. Write the manifest version
    # itself, never the repo VERSION file: a working-tree bump that
    # does not match <version> would ship a payload whose VERSION
    # disagrees with update.json (and duplicate a dist-root VERSION).
    z.writestr("VERSION", version + "\n")
h = hashlib.sha256(open(payload, "rb").read()).hexdigest()
manifest = {"version": version, "payload_name": os.path.basename(payload),
            "sha256": h, "size": os.path.getsize(payload)}
# payload_url filled by updater from the release asset of the same name.
json.dump(manifest, open(os.path.join(dist, "update.json"), "w"), indent=2)
print(payload, h)
