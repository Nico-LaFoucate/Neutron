#!/usr/bin/env python3
"""Would a user's computer accept this release? Checks the website's folder against the files for the GitHub release.

    check-site.py SITE ASSETS RELEASE_URL GNUPGHOME      GNUPGHOME: holds only the public key

Every signature, every checksum in both indexes, every redirect, no private key and no file above the host's limit."""
import hashlib
import os
import subprocess
import sys
import tarfile


def main(site, assets, url, home):
    bad = []

    def need(ok, what):
        if not ok:
            bad.append(what)

    def signed(args, what):
        r = subprocess.run(["gpg", "--homedir", home, "--batch", "--trust-model", "always", "--status-fd", "1", "--verify"] + args,
                           capture_output=True, text=True)
        need(r.returncode == 0 and "VALIDSIG" in r.stdout, "signature of " + what)

    def sha(path):
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    with open(os.path.join(site, "_redirects"), encoding="utf-8") as f:
        rules = {x.split()[0]: x.split()[1] for x in f if x.strip()}
    mine = {k: v for k, v in rules.items() if v.startswith(url + "/")}
    need(sorted(v.rsplit("/", 1)[1] for v in mine.values()) == sorted(os.listdir(assets)), "redirects and release files differ")

    def asset(path):
        need(path in mine, "no redirect for " + path)
        return os.path.join(assets, mine.get(path, "/-").rsplit("/", 1)[1])

    # pacman
    arch = os.path.join(site, "arch", "x86_64")
    for name in ("neutron.db", "neutron.files"):
        signed([os.path.join(arch, name + ".sig"), os.path.join(arch, name)], name)
    count = 0
    with tarfile.open(os.path.join(arch, "neutron.db")) as tar:
        for m in tar.getmembers():
            if not m.name.endswith("/desc"):
                continue
            d = tar.extractfile(m).read().decode().split("\n")
            name, want = d[d.index("%FILENAME%") + 1], d[d.index("%SHA256SUM%") + 1]
            path = asset("/arch/x86_64/" + name)
            need(os.path.isfile(path) and sha(path) == want, "checksum of " + name)
            signed([asset("/arch/x86_64/" + name + ".sig"), path], name)
            count += 1
    need(count == 2, "%d packages for pacman, expected 2" % count)

    # apt
    dist = os.path.join(site, "apt", "dists", "stable")
    signed([os.path.join(dist, "InRelease")], "InRelease")
    signed([os.path.join(dist, "Release.gpg"), os.path.join(dist, "Release")], "Release")
    with open(os.path.join(dist, "Release"), encoding="utf-8") as f:
        release = f.read()
    for line in release.split("SHA256:\n")[1].splitlines():
        want, size, name = line.split()
        path = os.path.join(dist, name)
        need(sha(path) == want and os.path.getsize(path) == int(size), name)
        need(sha(os.path.join(os.path.dirname(path), "by-hash", "SHA256", want)) == want, "by-hash of " + name)
    count = 0
    with open(os.path.join(dist, "main", "binary-amd64", "Packages"), encoding="utf-8") as f:
        for stanza in f.read().split("\n\n"):
            d = dict(x.split(": ", 1) for x in stanza.splitlines() if ": " in x and not x.startswith(" "))
            path = asset("/apt/" + d["Filename"])
            need(os.path.isfile(path) and sha(path) == d["SHA256"] and os.path.getsize(path) == int(d["Size"]), "checksum of " + d["Filename"])
            count += 1
    need(count == 2, "%d packages for apt, expected 2" % count)

    # the files people download first, and what must never be on the website
    for name in ("arch/neutron-keyring.pkg.tar.zst", "apt/neutron-repository.deb", "neutron.asc", "_headers", "404.html"):
        need(os.path.isfile(os.path.join(site, name)), name + " is missing")
    for folder, _dirs, files in os.walk(site):
        for name in files:
            path = os.path.join(folder, name)
            need(os.path.getsize(path) < 25 * 1024 * 1024, path + " is above 25 MiB")
            with open(path, "rb") as f:
                need(b"PRIVATE KEY" not in f.read(), path + " holds a PRIVATE KEY")
    if bad:
        sys.exit("NOT GOOD:\n  " + "\n  ".join(bad))
    print("all signatures, checksums and redirects are right (%d files for the release)" % len(os.listdir(assets)))


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
