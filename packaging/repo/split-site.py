#!/usr/bin/env python3
"""Split a finished repository into a small website (index, key) and the package files, which go to a GitHub release.

    split-site.py REPO RELEASE_URL SITE ASSETS
        REPO         what make-pacman-repo.sh and make-apt-repo.py wrote (arch/, apt/), plus neutron.asc
        RELEASE_URL  https://github.com/OWNER/REPOSITORY/releases/download/TAG
        SITE         the website's folder. Its _redirects is kept and extended, so a computer with yesterday's index
                     still finds yesterday's packages.
        ASSETS       new folder with the files to attach to the release

It only writes these two folders; it uploads nothing. The release has to be public before the website changes: an index
must never name a file that is not there yet. _redirects and _headers are Cloudflare's (Pages and Workers static
assets); one redirect line for each package file, 2,000 lines at most."""
import os
import shutil
import sys

HEADERS = """/*
  Cache-Control: no-cache
  X-Content-Type-Options: nosniff
"""


def is_package(rel):
    if rel == "arch/neutron-keyring.pkg.tar.zst":   # the stable link stays on the website, like apt/neutron-repository.deb
        return False
    return rel.startswith("apt/pool/") or rel.endswith((".pkg.tar.zst", ".pkg.tar.zst.sig"))


def main(repo, url, site, assets):
    if not url.startswith("https://github.com/") or "/releases/download/" not in url:
        sys.exit("not the download address of a GitHub release: " + url)
    os.makedirs(assets)
    rules = {}
    old = os.path.join(site, "_redirects")
    if os.path.exists(old):
        with open(old, encoding="utf-8") as f:
            rules = {line.split()[0]: line.split()[1] for line in f if line.strip()}
    for part in ("arch", "apt"):
        shutil.rmtree(os.path.join(site, part), ignore_errors=True)
    for folder, _dirs, files in os.walk(repo):
        for name in files:
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, repo)
            if is_package(rel):
                if "~" in name:
                    sys.exit("%s: GitHub changes ~ in the name of a release asset" % name)
                if os.path.exists(os.path.join(assets, name)):
                    sys.exit("%s: two package files with this name" % name)
                shutil.copyfile(path, os.path.join(assets, name))
                rules["/" + rel] = url.rstrip("/") + "/" + name
            else:
                out = os.path.join(site, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                shutil.copyfile(path, out)
    if len(rules) > 2000:
        sys.exit("more than 2,000 redirects: drop the oldest lines of _redirects")
    with open(old, "w", encoding="utf-8") as f:
        f.writelines("%s %s 302\n" % r for r in sorted(rules.items()))
    with open(os.path.join(site, "_headers"), "w", encoding="utf-8") as f:
        f.write(HEADERS)
    with open(os.path.join(site, "404.html"), "w", encoding="utf-8") as f:   # else Pages answers with a page and "200"
        f.write("<!doctype html><title>Not found</title><p>Not found\n")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
