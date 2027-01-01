#!/usr/bin/env bash
# Lay out the files of the neutron-collider package. Used by the Arch and the Debian package, so both install the same.
#   layout.sh IN DEST    IN: neutron, mudhut, Collider-x86_64.AppImage (released files, already checked against
#                        nix/sources.json), packaged.json (the marker for this package) and the files of common/
# Fetches nothing. The Wine runtime, Microsoft's and Adobe's files are never part of a package.
set -euo pipefail
IN=$(realpath "$1"); DEST=$(realpath -m "$2")

install -Dm755 "$IN/neutron" "$DEST/usr/bin/neutron"
install -Dm755 "$IN/mudhut" "$DEST/usr/bin/mudhut"
install -Dm755 "$IN/neutron-collider.sh" "$DEST/usr/bin/neutron-collider"
install -Dm644 "$IN/packaged.json" "$DEST/usr/share/neutron/packaged.json"
install -Dm644 "$IN/neutron-collider.desktop" "$DEST/usr/share/applications/neutron-collider.desktop"
install -Dm644 "$IN/neutron-ntsync.conf" "$DEST/usr/lib/modules-load.d/neutron-ntsync.conf"

# Collider, unpacked from the AppImage. --appimage-extract always writes ./squashfs-root.
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
install -m755 "$IN/Collider-x86_64.AppImage" "$T/collider.AppImage"
(cd "$T" && ./collider.AppImage --appimage-extract >/dev/null)
mkdir -p "$DEST/opt"
cp -a "$T/squashfs-root" "$DEST/opt/neutron-collider"
find "$DEST/opt/neutron-collider" -type d -empty -delete   # icon folders without icons
chmod -R u=rwX,go=rX "$DEST/opt/neutron-collider"

# The icon name that the CLI's menu entries and Collider's own entry use.
for s in 32 128 512; do
  install -Dm644 "$DEST/opt/neutron-collider/usr/share/icons/hicolor/${s}x${s}/apps/collider.png" \
    "$DEST/usr/share/icons/hicolor/${s}x${s}/apps/neutron-collider.png"
done
