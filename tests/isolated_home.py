"""The suite's base setup: every test runs with HOME and the XDG folders in a throwaway folder (2026-11-21, fix222).

The CLI reads HOME and XDG_*_HOME once, when it is loaded (DATA_HOME, CONFIG_HOME, CACHE_HOME, and every path built on
them), and the subprocesses tests start inherit the environment. A suite run used to see the developer's own folders:
  * it WROTE there: `_apply_app_env` makes a vkd3d-proton cache folder under the cache home, and every test that builds
    an app's environment without its own cache home left one in ~/.cache/neutron/vkd3d-proton (165 empty folders on
    the dev box after the 2026-11-21 suite runs);
  * it READ there: `resolve_wine()` found the newest runtime in ~/.local/share/neutron/runtimes, so five
    test_fonts.FontsVerdict tests failed or passed by what that runtime ships (its icon font);
  * through PATH it RAN the developer's own programs (`neutron report` ran ~/.local/bin/mudhut), and through
    XDG_RUNTIME_DIR, WAYLAND_DISPLAY, DISPLAY and the session bus it queried the live desktop.
Importing this module, FIRST in every test file (before the CLI is loaded or a test helper module is imported), points
all of that at one folder made for this run and removed at exit:
  HOME, XDG_DATA_HOME, XDG_CONFIG_HOME, XDG_CACHE_HOME, XDG_STATE_HOME  -> <root>/home/...
  XDG_RUNTIME_DIR                                                       -> <root>/run (mode 0700, empty)
  WAYLAND_DISPLAY, DISPLAY, DBUS_SESSION_BUS_ADDRESS, WINEPREFIX          unset
  PATH, XDG_DATA_DIRS, XDG_CONFIG_DIRS                                    entries inside the real home dropped
  PATH                                                                    <root>/bin first: a `wineserver` that exits
The CLI runs `wineserver -w` beside the wine it was given, else the one on PATH; with a test's fake wine that was the
system's wineserver, which made /tmp/.wine-<uid>/server-<dev>-<inode>/lock for every throwaway prefix (89 of them in one
run). With no server running, `wineserver -w` returns at once, and so does <root>/bin/wineserver.
A test that needs a folder of its own still makes one (tempfile); it lands under the system temp folder, not here.
tests/test_home_isolation.py fails when a test file does not import this module first, or when the loaded CLI's
folders are not inside the root.
"""
import atexit
import os
import pwd
import shutil
import tempfile


def _real_homes():
    homes = {os.environ.get("HOME", "")}
    try:
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        pass
    homes = {h for h in homes if h and h != "/"}
    return sorted(homes | {os.path.realpath(h) for h in homes})


def _inside(path, roots):
    """True when `path`, as given or resolved, is one of `roots` or inside one."""
    if not path:
        return False
    for p in {os.path.abspath(path), os.path.realpath(path)}:
        if any(p == r or p.startswith(r.rstrip("/") + "/") for r in roots if r):
            return True
    return False


def _drop_home_entries(var, roots):
    value = os.environ.get(var)
    if value is None:
        return
    kept = [d for d in value.split(":") if d and not _inside(d, roots)]
    if kept:
        os.environ[var] = ":".join(kept)
    else:
        del os.environ[var]


_inherited = os.environ.get("NEUTRON_TEST_ISOLATED_ROOT", "")
if os.path.basename(_inherited).startswith("neutron-tests-home-") and os.path.isdir(_inherited):
    ROOT = _inherited                                      # a test's subprocess: its parent set this up
    REAL_HOMES = os.environ.get("NEUTRON_TEST_REAL_HOMES", "").split(":")
else:
    REAL_HOMES = _real_homes()
    ROOT = os.path.realpath(tempfile.mkdtemp(prefix="neutron-tests-home-"))
    atexit.register(shutil.rmtree, ROOT, True)
    _drop_home_entries("PATH", REAL_HOMES)
    _drop_home_entries("XDG_DATA_DIRS", REAL_HOMES)
    _drop_home_entries("XDG_CONFIG_DIRS", REAL_HOMES)
    for _var in ("WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WINEPREFIX"):
        os.environ.pop(_var, None)
    os.environ["NEUTRON_TEST_ISOLATED_ROOT"] = ROOT
    os.environ["NEUTRON_TEST_REAL_HOMES"] = ":".join(REAL_HOMES)

HOME = os.path.join(ROOT, "home")
DIRS = {
    "HOME": HOME,
    "XDG_DATA_HOME": os.path.join(HOME, ".local", "share"),
    "XDG_CONFIG_HOME": os.path.join(HOME, ".config"),
    "XDG_CACHE_HOME": os.path.join(HOME, ".cache"),
    "XDG_STATE_HOME": os.path.join(HOME, ".local", "state"),
    "XDG_RUNTIME_DIR": os.path.join(ROOT, "run"),
}
for _var, _path in DIRS.items():
    os.makedirs(_path, exist_ok=True)
    os.environ[_var] = _path
os.chmod(DIRS["XDG_RUNTIME_DIR"], 0o700)

BIN = os.path.join(ROOT, "bin")
WINESERVER = os.path.join(BIN, "wineserver")
if not os.path.isfile(WINESERVER):
    os.makedirs(BIN, exist_ok=True)
    with open(WINESERVER, "w") as _f:
        _f.write("#!/bin/sh\n# tests/isolated_home.py: never the system's wineserver; no server runs here.\nexit 0\n")
    os.chmod(WINESERVER, 0o755)
if os.environ.get("PATH", "").split(":")[0] != BIN:
    os.environ["PATH"] = BIN + (":" + os.environ["PATH"] if os.environ.get("PATH") else "")


def inside_root(path):
    """True when `path` is inside this run's folder."""
    return _inside(path, [ROOT])


def inside_real_home(path):
    """True when `path` is inside the home folder the suite was started with."""
    return _inside(path, REAL_HOMES)
