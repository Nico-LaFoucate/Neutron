#!/usr/bin/env bash
# Build neutron-collider-<version>-x86_64.pkg.tar.zst, or write the AUR folder. Run on Arch as a normal user.
#   build.sh OUT [--from DIR]          the package, into OUT. DIR: the three released files (no download)
#   build.sh OUT --aur                 OUT becomes the AUR repository's content: neutron-collider-bin, with .SRCINFO
set -euo pipefail
HERE=$(dirname "$(realpath "$0")"); PKG=$(dirname "$HERE")
OUT=$(realpath -m "$1"); shift
FROM=; NAME=neutron-collider; CHANNEL=pacman
while [ $# -gt 0 ]; do case $1 in
  --from) FROM=$(realpath "$2"); shift 2;;
  --aur) NAME=neutron-collider-bin; CHANNEL=aur; shift;;
  *) echo "unknown option $1" >&2; exit 2;;
esac; done
python3 "$PKG/sources.py" pkgbuild --check
eval "$(python3 "$PKG/sources.py" env)"

W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
cp "$HERE/PKGBUILD" "$HERE/neutron-collider.install" "$PKG"/common/* "$W/"
python3 "$PKG/sources.py" marker "$CHANNEL" "$NAME" > "$W/packaged.json"
cd "$W"
mkdir -p "$OUT"
if [ "$CHANNEL" = aur ]; then
  sed -i -e "s/^pkgname=.*/pkgname=$NAME/" -e "s/^provides=.*/provides=('neutron-collider')/" \
      -e "s/^conflicts=('neutron-collider-bin'/conflicts=('neutron-collider'/" PKGBUILD
  # The AUR shows the recipe to everyone before they build: its own files get checksums too.
  for f in packaged.json neutron-collider.desktop neutron-collider.sh neutron-ntsync.conf layout.sh; do
    sed -i "0,/'SKIP'/s//'$(sha256sum "$f" | cut -d' ' -f1)'/" PKGBUILD
  done
  makepkg --nodeps --printsrcinfo > .SRCINFO
  cp -r ./. "$OUT/"
  exit
fi
if [ -n "$FROM" ]; then
  python3 "$PKG/sources.py" fetch "$W/in" --from "$FROM"
  mv in/neutron "neutron-$CLI"; mv in/mudhut "mudhut-$MUDHUT"; mv in/Collider-x86_64.AppImage "Collider-$COLLIDER.AppImage"
fi
# --nodeps: nothing is compiled, so the packages it depends on are not needed here.
# Strong compression: every user downloads this file.
printf '%s\n' '. /etc/makepkg.conf' 'COMPRESSZST=(zstd -c -T0 -19 -)' 'PKGEXT=.pkg.tar.zst' > "$W/makepkg.conf"
PKGDEST=$OUT makepkg --config "$W/makepkg.conf" --nodeps --force --clean
