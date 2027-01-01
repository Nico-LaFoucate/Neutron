#!/usr/bin/env python3
"""A static apt repository (suite "stable", component "main", amd64) from the *.deb files in a folder.

    make-apt-repo.py DEBS OUT KEY_ID                        writes OUT/apt/

Needs gpg. The index is signed (InRelease, Release.gpg) and holds the sha256 of every file. By-Hash is on: a
client that has the new InRelease never gets an older Packages file from a cache, and the other way round. A stable link,
apt/neutron-repository.deb, is what people download first."""
import glob
import gzip
import hashlib
import io
import lzma
import os
import shutil
import subprocess
import sys
import tarfile
import time


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def control_of(deb):
    """The control file of a .deb (an ar archive: debian-binary, control.tar.*, data.tar.*)."""
    with open(deb, "rb") as f:
        if f.read(8) != b"!<arch>\n":
            sys.exit(deb + ": not a Debian package")
        while head := f.read(60):
            name, size = head[:16].decode().strip().rstrip("/"), int(head[48:58])
            if name.startswith("control.tar"):
                with tarfile.open(fileobj=io.BytesIO(f.read(size))) as tar:
                    return tar.extractfile("./control").read().decode()
            f.seek(size + size % 2, 1)
    sys.exit(deb + ": no control file")


def main(debs, out, key):
    root = os.path.join(out, "apt")
    shutil.rmtree(root, ignore_errors=True)
    pool = os.path.join(root, "pool")
    dist = os.path.join(root, "dists", "stable")
    idx = os.path.join(dist, "main", "binary-amd64")
    os.makedirs(pool)
    os.makedirs(os.path.join(idx, "by-hash", "SHA256"))

    stanzas = []
    for deb in sorted(glob.glob(os.path.join(debs, "*.deb"))):
        name = os.path.basename(deb)
        shutil.copyfile(deb, os.path.join(pool, name))
        control = control_of(deb).strip("\n")
        head, desc = control.split("\nDescription:", 1)
        stanzas.append("%s\nFilename: pool/%s\nSize: %d\nSHA256: %s\nDescription:%s\n"
                       % (head, name, os.path.getsize(deb), digest(deb), desc))
        if name.startswith("neutron-repository_"):
            shutil.copyfile(deb, os.path.join(root, "neutron-repository.deb"))
    packages = "\n".join(stanzas).encode()

    lines = []
    for name, data in (("Packages", packages), ("Packages.gz", gzip.compress(packages, 9, mtime=0)),
                       ("Packages.xz", lzma.compress(packages))):
        sha = hashlib.sha256(data).hexdigest()
        for path in (os.path.join(idx, name), os.path.join(idx, "by-hash", "SHA256", sha)):
            with open(path, "wb") as f:
                f.write(data)
        lines.append(" %s %d main/binary-amd64/%s" % (sha, len(data), name))
    now = time.gmtime(int(os.environ.get("SOURCE_DATE_EPOCH") or time.time()))
    release = "\n".join(["Origin: Neutron Project", "Label: Neutron", "Suite: stable", "Codename: stable",
                         "Date: " + time.strftime("%a, %d %b %Y %H:%M:%S UTC", now),
                         "Architectures: amd64", "Components: main", "Acquire-By-Hash: yes",
                         "Description: Neutron for Debian, Ubuntu and their relatives", "SHA256:"] + lines) + "\n"
    rel = os.path.join(dist, "Release")
    with open(rel, "w") as f:
        f.write(release)
    sign = ["gpg", "--batch", "--yes", "--digest-algo", "SHA512", "--local-user", key + "!"]
    subprocess.run(sign + ["--clearsign", "-o", os.path.join(dist, "InRelease"), rel], check=True)
    subprocess.run(sign + ["--armor", "--detach-sign", "-o", rel + ".gpg", rel], check=True)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
