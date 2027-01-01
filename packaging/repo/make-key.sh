#!/usr/bin/env bash
# Makes the key that signs Neutron's packages. Run once, in your own terminal; gpg asks for a password you choose.
#   make-key.sh DIR      DIR: a new folder outside of every repository. Result in it:
#   primary-secret.asc   the main key, locked with the password. Needed only to replace the signing key.
#   revoke.asc           takes the key back if it is ever stolen
#   neutron.asc          the public half, for the website
#   gnupg/               only the signing subkey (two years), also locked with the password
# Nothing is uploaded. Keep a second copy of the folder in another place.
set -euo pipefail
umask 077
[ $# = 1 ] || { sed -n 2,8p "$0"; exit 2; }
D=$(realpath -m "$1"); NAME="Neutron Project (packages)"
[ ! -e "$D" ] || { echo "$D exists already. Nothing was changed."; exit 1; }
W=$(mktemp -d); trap 'GNUPGHOME=$W/g gpgconf --kill all 2>/dev/null || true; rm -rf "$W"' EXIT
mkdir -m700 "$W/g" "$W/s"; export GNUPGHOME=$W/g; GPG_TTY=$(tty || true); export GPG_TTY
ask=(); [ -z "${KEY_TEST_PASSWORD_FILE:-}" ] || ask=(--batch --pinentry-mode loopback --passphrase-file "$KEY_TEST_PASSWORD_FILE")
echo "Choose a password for the key. gpg asks for it now, and may ask again a few times. Always use the same one."
echo "Write it down on paper: nobody can reset it."
gpg "${ask[@]}" --quiet --quick-gen-key "$NAME" ed25519 cert 0
F=$(gpg --batch --with-colons --list-keys | awk -F: '$1=="fpr"{print $10; exit}')
gpg "${ask[@]}" --quiet --quick-add-key "$F" ed25519 sign 2y
S=$(gpg --batch --with-colons --list-keys | awk -F: '$1=="sub"{s=1} $1=="fpr"&&s{print $10; exit}')
gpg "${ask[@]}" --quiet --armor --export-secret-keys "$F" > "$W/primary-secret.asc"
gpg "${ask[@]}" --quiet --armor --export-secret-subkeys "$S!" > "$W/sub.asc"
gpg --batch --armor --export "$F" > "$W/neutron.asc"
cp "$W/g/openpgp-revocs.d/$F.rev" "$W/revoke.asc"
gpgconf --kill all
export GNUPGHOME=$W/s
gpg "${ask[@]}" --batch --quiet --import "$W/sub.asc"
echo test > "$W/t"; echo "Checking that it signs. Same password once more."
gpg "${ask[@]}" --quiet --local-user "$S!" --detach-sign "$W/t"
gpg --batch --quiet --trust-model always --verify "$W/t.sig" "$W/t" 2>/dev/null || { echo "THE CHECK FAILED. Nothing was kept."; exit 1; }
gpgconf --kill all
mkdir -p "$(dirname "$D")"; mkdir "$D"; cp "$W/primary-secret.asc" "$W/revoke.asc" "$W/neutron.asc" "$D/"; cp -r "$W/s" "$D/gnupg"
find "$D/gnupg" -type s -delete; echo "$F" > "$D/fingerprint.txt"; echo "$S" > "$D/signing-subkey.txt"
echo; echo "Done. The key is in $D"; echo "Fingerprint: $F"
echo "Now keep a second copy of that folder in another place."
