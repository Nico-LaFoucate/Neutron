#!/usr/bin/env bash
# One release of the package repository, from the three released files to the website's folder. Runs on Arch as a normal
# user, needs podman. It uploads nothing and asks nothing but the key's password (gpg does, in its own window).
#   make-release.sh SRC SITE OUT TAG PUBLIC_KEY.asc SUBKEY
#     SRC      folder with neutron, mudhut and Collider-x86_64.AppImage (their checksums are checked)
#     SITE     the website's folder (public/ of the packages repository); changed in place
#     OUT      new folder: OUT/assets = the files for the GitHub release TAG
#     SUBKEY   the signing subkey's fingerprint; GNUPGHOME says where it lives
# KEY_DATE: version of the two key packages (default 20270101); change it only when the key or the address changes.
# PREVIOUS: folder with the files of the last release. Its two key packages are used again, and a file with an old name but
#   other content stops the release: computers keep package files, so a name never gets new content (raise the revision).
# DEB_IMAGE: a local container image with dpkg-deb and python3.
set -euo pipefail
HERE=$(dirname "$(realpath "$0")"); PKG=$(dirname "$HERE")
SRC=$(realpath "$1"); SITE=$(realpath -m "$2"); OUT=$(realpath -m "$3"); TAG=$4; PUB=$(realpath "$5"); SUB=$6
URL=${REPO_URL:-https://packages.neutronproject.org}; REL=${RELEASE_BASE:-https://github.com/Nico-LaFoucate/neutron-packages/releases/download}/$TAG
IMG=${DEB_IMAGE:-localhost/collider-release:ubuntu24.04}; DATE=${KEY_DATE:-20270101}
[ ! -e "$OUT" ] || { echo "$OUT exists already" >&2; exit 1; }
if grep -q 'PRIVATE KEY' "$PUB"; then echo "$PUB holds a PRIVATE key: stop" >&2; exit 1; fi
mkdir -p "$OUT"/{arch,deb,repo} "$SITE"; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -m700 "$T/gpg"
GNUPGHOME=$T/gpg gpg --batch --quiet --import "$PUB"; GNUPGHOME=$T/gpg gpg --batch --export > "$T/neutron.gpg"
FPR=$(GNUPGHOME=$T/gpg gpg --batch --with-colons --list-keys | awk -F: '$1=="fpr"{print $10; exit}')

echo "1. packages"
( bash "$PKG/arch/build.sh" "$OUT/arch" --from "$SRC"; bash "$HERE/build-repo-packages.sh" arch "$OUT/arch" "$PUB" "$URL" "$DATE" ) > "$OUT/arch.log" 2>&1 & A=$!
podman run --rm --network none --userns=keep-id --user "$(id -u)" --security-opt label=disable -v "$PKG:/pkg:ro" -v "$SRC:/src:ro" -v "$T/neutron.gpg:/key.gpg:ro" -v "$OUT/deb:/out" \
  -e KEY_FPR="$FPR" -e DEB_MAINTAINER="${DEB_MAINTAINER:-noreply@neutronproject.org}" "$IMG" \
  sh -c "bash /pkg/debian/build-deb.sh /out --from /src && bash /pkg/repo/build-repo-packages.sh deb /out /key.gpg $URL $DATE" > "$OUT/deb.log" 2>&1 & D=$!
wait $A || { tail -5 "$OUT/arch.log"; exit 1; }; wait $D || { tail -5 "$OUT/deb.log"; exit 1; }

OLD=${PREVIOUS:+$(realpath "$PREVIOUS")}
if [ -n "$OLD" ]; then
  for f in "$OUT/arch/neutron-keyring-$DATE-1-any.pkg.tar.zst" "$OUT/deb/neutron-repository_${DATE}_all.deb"; do
    if [ -e "$OLD/$(basename "$f")" ]; then cp "$OLD/$(basename "$f")" "$f"; fi
  done
fi

echo "2. signed index"
bash "$HERE/make-pacman-repo.sh" "$OUT/arch" "$OUT/repo" "$SUB" > "$OUT/pacman.log" 2>&1
python3 "$HERE/make-apt-repo.py" "$OUT/deb" "$OUT/repo" "$SUB"
cp "$PUB" "$OUT/repo/neutron.asc"
python3 "$HERE/split-site.py" "$OUT/repo" "$REL" "$SITE" "$OUT/assets"
cp "$PUB" "$SITE/neutron.asc"

echo "3. check"
if [ -n "$OLD" ]; then
  for f in "$OUT"/assets/*; do
    n=$(basename "$f"); case $n in *.sig) continue;; esac
    if [ -e "$OLD/$n" ] && ! cmp -s "$f" "$OLD/$n"; then echo "$n is in the last release with other content: raise the revision" >&2; exit 1; fi
  done
fi
python3 "$HERE/check-site.py" "$SITE" "$OUT/assets" "$REL" "$T/gpg"
echo "Release $TAG first, with every file of $OUT/assets. Only then the website."
