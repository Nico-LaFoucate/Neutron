# Packages for Linux distributions

| Folder | What it makes | For |
| :--- | :--- | :--- |
| `nix/` | the flake's package and module | NixOS, Nix |
| `arch/` | `neutron-collider`, and the folder for the AUR (`neutron-collider-bin`) | Arch, CachyOS, EndeavourOS, Manjaro |
| `debian/` | `neutron-collider_…_amd64.deb`, one file for all | Ubuntu 24.04 and newer, Linux Mint 22, Pop!_OS 24.04, Debian 13 |
| `repo/` | the signed pacman and apt repositories | |
| `common/` | files the Arch and Debian packages share | |

Every package holds the released `neutron`, `mudhut` and Collider, unchanged, and a marker file that tells them the
package manager updates them. The Wine runtime, Microsoft's components and Adobe's files are never in a package:
`neutron setup` downloads them into the user's home folder.

## A new version

`nix/sources.json` is the only place with versions and checksums.

```
python3 packaging/nix/update-sources.py --cli v… --mudhut v… --collider v…
python3 packaging/sources.py pkgbuild
python3 tests/test_packaging_files.py
```

## Building

```
bash packaging/arch/build.sh OUT            # on Arch, as a normal user
bash packaging/arch/build.sh OUT --aur      # the AUR folder
bash packaging/debian/build-deb.sh OUT      # needs dpkg-deb
```

`--from DIR` takes the three released files from a folder. Their checksums are checked either way.

## The repository

```
bash packaging/repo/make-key.sh KEYS                                     # once: the key that signs everything
GNUPGHOME=KEYS/gnupg \
  bash packaging/repo/make-release.sh SRC SITE OUT TAG neutron.asc SUBKEY   # each release; uploads nothing
```

`make-release.sh` builds all packages from the three released files, signs them and both indexes, splits the result into
the website (`SITE`) and the files for a GitHub release (`OUT/assets`), and checks every signature, checksum and redirect
(`check-site.py`). It needs Arch and podman.

`arch/neutron-keyring.pkg.tar.zst` and `apt/neutron-repository.deb` are stable links: people download these first.

`PREVIOUS=DIR` names the files of the last release: the key packages are taken from there, and a package whose content
changed but not its name stops the release. Raise `revision` in `nix/sources.json` for a change of packaging only.

The key packages change only when the key or the address does. Packages go online first, the index last. Index files must
not be cached (`Cache-Control: no-cache`); package files never change and may be cached for good.

## The signing key

- A **primary key** that can only certify. It is locked with a password, and a second copy is kept in another place. Users
  trust its fingerprint.
- A **signing subkey**, valid for two years. Only this one signs repositories. It is locked with the same password, so
  every release needs the owner. `make-key.sh` makes both.
- **Rotation**, at least three months before the subkey ends: add a subkey with the primary, ship it in `neutron-keyring`
  and `neutron-repository` while the old one still signs, and sign with the new one some weeks later. A computer that
  updated in between notices nothing. One that did not runs the setup steps again.
- **Subkey stolen:** revoke it with the primary, ship key packages and a `neutron.asc` with a new subkey at once, sign
  everything again and tell users to run the setup steps again. A computer accepts the stolen subkey until it has the new
  key package.
- **Primary lost:** nothing breaks until the subkey ends. Make a new primary and ship it in the key packages before then.
- **Primary stolen:** a new key and a new fingerprint. Every user sets the repository up again.
