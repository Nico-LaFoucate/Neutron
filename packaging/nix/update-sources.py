#!/usr/bin/env python3
"""Rewrite packaging/nix/sources.json for a set of releases, from the sha256 digests GitHub publishes for each
release asset (no asset is downloaded). Run by the release automation in the job that waits for the owner's approval;
by hand:

    python3 packaging/nix/update-sources.py --cli v1.0.0-beta.51 --mudhut v0.3.14 --collider v0.1.21

A part left out keeps its current entry. "package"/"revision" (Arch's pkgrel, Debian's revision) starts at 1 with every
new CLI version and goes up by one when only Mud Hut or Collider changed. Run `sources.py pkgbuild` afterwards.
GITHUB_TOKEN, when set, is sent (higher API rate limit)."""
import argparse
import base64
import json
import os
import sys
import urllib.request

OWNER = "Nico-LaFoucate"
# part -> (repository, release asset name)
PARTS = {"cli": ("Neutron", "neutron"), "mudhut": ("Mud-Hut", "mudhut"),
         "collider": ("Collider", "Collider-x86_64.AppImage")}
HERE = os.path.dirname(os.path.abspath(__file__))


def release(repo, tag):
    req = urllib.request.Request("https://api.github.com/repos/%s/%s/releases/tags/%s" % (OWNER, repo, tag),
                                 headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", "Bearer " + os.environ["GITHUB_TOKEN"])
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def entry(part, tag):
    repo, name = PARTS[part]
    rel = release(repo, tag)
    if rel.get("draft") or rel.get("prerelease") and part != "cli":
        sys.exit("%s %s is a draft or pre-release: not packaged" % (repo, tag))
    asset = next((a for a in rel.get("assets", []) if a.get("name") == name), None)
    digest = (asset or {}).get("digest") or ""
    if not digest.startswith("sha256:"):
        sys.exit("%s %s: no asset %s with a sha256 digest" % (repo, tag, name))
    sri = "sha256-" + base64.b64encode(bytes.fromhex(digest.split(":", 1)[1])).decode()
    return {"version": tag[1:] if tag.startswith("v") else tag, "url": asset["browser_download_url"], "hash": sri}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for part in PARTS:
        ap.add_argument("--" + part, metavar="TAG")
    ap.add_argument("--file", default=os.path.join(HERE, "sources.json"))
    args = ap.parse_args()
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    before = {part: dict(data[part]) for part in PARTS}
    for part in PARTS:
        tag = getattr(args, part)
        if tag:
            data[part] = entry(part, tag)
    if data["cli"]["version"] != before["cli"]["version"]:
        data["package"] = {"revision": 1}
    elif any(data[part] != before[part] for part in PARTS):
        data["package"] = {"revision": data.get("package", {}).get("revision", 1) + 1}
    with open(args.file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    print(json.dumps({p: data[p]["version"] for p in PARTS}))


if __name__ == "__main__":
    main()
