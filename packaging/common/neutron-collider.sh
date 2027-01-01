#!/bin/sh
# Starts the packaged Collider: our released AppImage, unpacked (no FUSE needed).
# The package's own `neutron` comes first on PATH, so a copy that `neutron setup` once put into ~/.local/bin cannot run
# in its place. The two home folders are named because Collider puts them in FRONT of PATH when they are missing from it.
PATH="/usr/bin:$HOME/.local/bin:$HOME/bin:${PATH:-/usr/local/bin:/bin}"
export PATH
# Set when this is started from inside another program's AppImage (a terminal, a launcher): Collider would look there.
unset APPDIR APPIMAGE ARGV0 OWD
exec /opt/neutron-collider/AppRun "$@"
