#!/usr/bin/env python3
"""The versions and checksums of the released files for the Arch and Debian packages. Both read nix/sources.json, the one
place where they are pinned (nix/update-sources.py rewrites it).

    sources.py env                       shell variables (CLI, MUDHUT, COLLIDER, REVISION, ARCH_VERSION, DEB_VERSION)
    sources.py fetch DIR [--from DIR2]   put the three released files into DIR, each checked by sha256; --from takes
                                         them from a local folder and never downloads
    sources.py marker CHANNEL PACKAGE    packaged.json for a package (CHANNEL: pacman, aur, apt)
    sources.py pkgbuild                  rewrite the pinned lines of arch/PKGBUILD (--check: only compare)
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, "nix", "sources.json")
PKGBUILD = os.path.join(HERE, "arch", "PKGBUILD")
FILES = {"cli": "neutron", "mudhut": "mudhut", "collider": "Collider-x86_64.AppImage"}
COMMANDS = {   # channel: (update, remove)
    "pacman": ("sudo pacman -Syu", "sudo pacman -Rs %s"),
    "aur": ("paru -Syu (or: yay -Syu)", "sudo pacman -Rs %s"),
    "apt": ("sudo apt update && sudo apt install %s", "sudo apt remove %s"),
}


def load():
    with open(SOURCES, encoding="utf-8") as f:
        return json.load(f)


def sha256(entry):
    return base64.b64decode(entry["hash"].split("-", 1)[1]).hex()


def versions(src):
    """The CLI's version in each package manager's order: 1.0.0-beta.9 < 1.0.0-beta.64 < 1.0.0. The revision counts
    packages of the same CLI (a new Mud Hut or Collider)."""
    cli, rev = src["cli"]["version"], str(src.get("package", {}).get("revision", 1))
    m = re.fullmatch(r"(\d+(?:\.\d+)*)(?:-([a-z]+)\.?(\d*))?", cli)
    if not m:
        sys.exit("cannot turn the CLI version %r into a package version" % cli)
    base, word, n = m.group(1), m.group(2) or "", m.group(3) or ""
    return {"CLI": cli, "MUDHUT": src["mudhut"]["version"], "COLLIDER": src["collider"]["version"], "REVISION": rev,
            "ARCH_VERSION": base + word + n,
            "DEB_VERSION": base + ("~%s%s" % (word, "." + n if n else "") if word else "") + "-" + rev}


def fetch(src, dest, local):
    os.makedirs(dest, exist_ok=True)
    for part, name in FILES.items():
        out = os.path.join(dest, name)
        if local:
            shutil.copyfile(os.path.join(local, name), out)
        else:
            url = src[part]["url"]
            if not url.startswith("https://github.com/Nico-LaFoucate/"):
                sys.exit("%s: not one of our releases" % url)
            with urllib.request.urlopen(url, timeout=60) as r, open(out, "wb") as f:
                shutil.copyfileobj(r, f)
        with open(out, "rb") as f:
            got = hashlib.file_digest(f, "sha256").hexdigest()
        if got != sha256(src[part]):
            os.unlink(out)
            sys.exit("%s: sha256 is %s, sources.json pins %s" % (name, got, sha256(src[part])))


def marker(src, channel, package):
    with open(os.path.join(HERE, "packaged.json"), encoding="utf-8") as f:
        m = json.load(f)
    m.pop("_comment", None)
    fill = [c.replace("%s", package) for c in COMMANDS[channel]]
    m.update(channel=channel, package=package, update_command=fill[0], remove_command=fill[1],
             versions={"mudhut": src["mudhut"]["version"], "collider": src["collider"]["version"]})
    m["provides"].update(mudhut="/usr/bin/mudhut", collider="/usr/bin/neutron-collider", ntsync_autoload=True)
    return json.dumps(m, indent=2) + "\n"


def pkgbuild(src):
    """PKGBUILD's text with the pinned lines from sources.json."""
    v = versions(src)
    with open(PKGBUILD, encoding="utf-8") as f:
        text = f.read()
    for name, value in (("pkgver", v["ARCH_VERSION"]), ("pkgrel", v["REVISION"]), ("_cli", v["CLI"]),
                        ("_mudhut", v["MUDHUT"]), ("_collider", v["COLLIDER"]), ("_sha_cli", sha256(src["cli"])),
                        ("_sha_mudhut", sha256(src["mudhut"])), ("_sha_collider", sha256(src["collider"]))):
        text, n = re.subn(r"(?m)^%s=.*$" % name, "%s=%s" % (name, value), text)
        if n != 1:
            sys.exit("PKGBUILD: %d lines set %s" % (n, name))
    return text


def main(a):
    src = load()
    if a[:1] == ["env"]:
        print("\n".join("%s='%s'" % kv for kv in versions(src).items()))
    elif a[:1] == ["fetch"] and len(a) in (2, 4):
        fetch(src, a[1], a[3] if a[2:3] == ["--from"] else None)
    elif a[:1] == ["marker"] and len(a) == 3 and a[1] in COMMANDS:
        sys.stdout.write(marker(src, a[1], a[2]))
    elif a[:1] == ["pkgbuild"]:
        text = pkgbuild(src)
        if a[1:] == ["--check"]:
            with open(PKGBUILD, encoding="utf-8") as f:
                sys.exit(0 if f.read() == text else "arch/PKGBUILD does not match nix/sources.json: run sources.py pkgbuild")
        with open(PKGBUILD, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
