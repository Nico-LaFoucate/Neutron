#!/usr/bin/env bash
# Build neutron-collider_<version>_amd64.deb: one package for Ubuntu 24.04 and newer, Linux Mint 22, Pop!_OS 24.04 and
# Debian 13. Needs dpkg-deb and python3 (3.11 or newer); compiles nothing.
#   build-deb.sh OUT [--from DIR]      DIR: the three released files (no download)
# DEB_MAINTAINER: the address in the package's Maintainer field.
set -euo pipefail
HERE=$(dirname "$(realpath "$0")"); PKG=$(dirname "$HERE")
OUT=$(realpath -m "$1"); shift
eval "$(python3 "$PKG/sources.py" env)"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
IN=$W/in; R=$W/root; mkdir -p "$IN" "$R/DEBIAN" "$OUT"
python3 "$PKG/sources.py" fetch "$IN" "$@"
cp "$PKG"/common/* "$IN/"
python3 "$PKG/sources.py" marker apt neutron-collider > "$IN/packaged.json"
bash "$PKG/common/layout.sh" "$IN" "$R"

D=$R/usr/share/doc/neutron-collider
install -Dm644 "$HERE/copyright" "$D/copyright"
install -Dm644 "$HERE/lintian-overrides" "$R/usr/share/lintian/overrides/neutron-collider"
MAINT=${DEB_MAINTAINER:-noreply@neutronproject.org}
WHEN=$(date -R ${SOURCE_DATE_EPOCH:+-d "@$SOURCE_DATE_EPOCH"})
printf 'neutron-collider (%s) stable; urgency=medium\n\n  * CLI %s, Mud Hut %s, Collider %s.\n    Changes: https://github.com/Nico-LaFoucate/Neutron/releases\n\n -- Neutron Project <%s>  %s\n' \
  "$DEB_VERSION" "$CLI" "$MUDHUT" "$COLLIDER" "$MAINT" "$WHEN" | gzip -9n > "$D/changelog.Debian.gz"
chmod 644 "$D/changelog.Debian.gz"

find "$R" -type d -exec chmod 755 {} +
SIZE=$(du -sk --apparent-size "$R" | cut -f1)
sed -e "s/@VERSION@/$DEB_VERSION/" -e "s/@MAINTAINER@/$MAINT/" -e "s/@SIZE@/$SIZE/" "$HERE/control.in" |
  awk '/^Description:/{d=1} !d&&/^ /{printf "%s",$0; next} {if(NR>1)printf "\n"; printf "%s",$0} END{print ""}' \
  > "$R/DEBIAN/control"   # Depends on one line, as dpkg wants it in a built package
install -m755 "$HERE/postinst" "$HERE/prerm" "$R/DEBIAN/"
(cd "$R" && find . -path ./DEBIAN -prune -o -type f -printf '%P\0' | sort -z | xargs -0 md5sum > DEBIAN/md5sums)
# No "~" in the file name: GitHub turns it into "." in a release asset's name. apt does not care about the name.
dpkg-deb --root-owner-group -Zxz -z9 --build "$R" "$OUT/neutron-collider_${DEB_VERSION/\~/-}_amd64.deb"
