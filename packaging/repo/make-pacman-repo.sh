#!/usr/bin/env bash
# A static pacman repository from the *.pkg.tar.zst files in PKGS. Needs repo-add (pacman) and gpg.
#   make-pacman-repo.sh PKGS OUT KEY_ID      writes OUT/arch/x86_64/ and OUT/arch/neutron-keyring.pkg.tar.zst, the stable
#                                            link that people download first
# Every package and the index are signed; a client with "SigLevel = Required" takes nothing else.
set -euo pipefail
PKGS=$(realpath "$1"); D=$(realpath -m "$2")/arch/x86_64; KEY=$3
rm -rf "$D"; mkdir -p "$D"; cd "$D"
cp "$PKGS"/*.pkg.tar.zst .
for p in *.pkg.tar.zst; do gpg --batch --yes --local-user "$KEY!" --detach-sign --no-armor "$p"; done
repo-add --quiet --include-sigs neutron.db.tar.gz ./*.pkg.tar.zst
# Real files instead of repo-add's links: a static host has no links. pacman asks for neutron.db and neutron.db.sig.
for i in db files; do
  rm -f "neutron.$i"; mv "neutron.$i.tar.gz" "neutron.$i"
  gpg --batch --yes --local-user "$KEY!" --detach-sign --no-armor "neutron.$i"
done
rm -f ./*.old
K=$(ls neutron-keyring-*.pkg.tar.zst | sort -V | tail -1)
cp "$K" ../neutron-keyring.pkg.tar.zst
