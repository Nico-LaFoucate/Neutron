#!/usr/bin/env bash
# The two small packages that let a computer trust our repository. They change only when the key or the address does.
#   build-repo-packages.sh deb  OUT PUBLIC_KEY.asc URL VERSION    neutron-repository_VERSION_all.deb (needs dpkg-deb, gpg)
#   build-repo-packages.sh arch OUT PUBLIC_KEY.asc URL VERSION    neutron-keyring-VERSION-1-any.pkg.tar.zst (on Arch)
# VERSION: the date, for example 20270115. PUBLIC_KEY.asc: only ever the public half.
set -euo pipefail
HERE=$(dirname "$(realpath "$0")"); PKG=$(dirname "$HERE")
KIND=$1; OUT=$(realpath -m "$2"); KEY=$(realpath "$3"); URL=${4%/}; VERSION=$5
mkdir -p "$OUT"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
if grep -q 'PRIVATE KEY' "$KEY"; then echo "$KEY holds a PRIVATE key: stop" >&2; exit 1; fi
if [ -n "${KEY_FPR:-}" ]; then   # KEY is already the binary form and its fingerprint is known (a build container without gpg)
  cp "$KEY" "$W/neutron.gpg"; FPR=$KEY_FPR
else
  export GNUPGHOME=$W/gpg; mkdir -m700 "$GNUPGHOME"
  gpg --batch --quiet --import "$KEY"
  gpg --batch --quiet --export > "$W/neutron.gpg"
  FPR=$(gpg --batch --with-colons --list-keys | awk -F: '$1=="pub"{p=1} $1=="fpr"&&p{print $10; p=0}')
fi
[ "$(wc -w <<<"$FPR")" = 1 ] || { echo "expected one key, got: $FPR" >&2; exit 1; }

case $KIND in
arch)
  cp "$PKG"/arch/keyring/* "$W/"; echo "$FPR:4:" > "$W/neutron-trusted"
  cd "$W"; KEYRING_VERSION=$VERSION PKGDEST=$OUT PKGEXT=.pkg.tar.zst makepkg --force ;;
deb)
  R=$W/root
  install -Dm644 "$W/neutron.gpg" "$R/usr/share/keyrings/neutron-archive-keyring.gpg"
  mkdir -p "$R/etc/apt/sources.list.d" "$R/DEBIAN" "$R/usr/share/doc/neutron-repository"
  sed "s|@URL@|$URL|" "$HERE/neutron.sources.in" > "$R/etc/apt/sources.list.d/neutron.sources"
  cp "$PKG/debian/copyright" "$R/usr/share/doc/neutron-repository/copyright"
  chmod 644 "$R/etc/apt/sources.list.d/neutron.sources" "$R/usr/share/doc/neutron-repository/copyright"
  echo /etc/apt/sources.list.d/neutron.sources > "$R/DEBIAN/conffiles"
  cat > "$R/DEBIAN/control" <<C
Package: neutron-repository
Version: $VERSION
Architecture: all
Maintainer: Neutron Project <${DEB_MAINTAINER:-noreply@neutronproject.org}>
Section: misc
Priority: optional
Homepage: https://neutronproject.org
Depends: apt (>= 2.4)
Description: adds Neutron's package repository to this computer
 Installs the repository's address and the key that signs it, and lets the system
 install 32-bit (i386) libraries, which Neutron's Wine runtime needs.
 .
 Key fingerprint: $FPR
C
  cat > "$R/DEBIAN/postinst" <<'P'
#!/bin/sh
set -e
# The same as: sudo dpkg --add-architecture i386. It installs nothing by itself.
if [ "$1" = configure ] && ! dpkg --print-foreign-architectures | grep -qx i386; then
  dpkg --add-architecture i386
fi
if [ "$1" = configure ] && [ -z "$2" ]; then
  echo "Neutron's repository is added. Next: sudo apt update && sudo apt install neutron-collider"
fi
P
  chmod 755 "$R/DEBIAN/postinst"
  dpkg-deb --root-owner-group -Zxz --build "$R" "$OUT/neutron-repository_${VERSION}_all.deb" ;;
*) echo "deb or arch" >&2; exit 2 ;;
esac
echo "key fingerprint: $FPR"
