"""Make Metaforic.app: a small Mac app that runs Metaforic from this checkout.

    .venv/bin/python tools/make_app.py [destination folder]

The app holds no copy of the code. It runs this checkout's .venv Python on the
metaforic package, so a change to the code shows the next time the app is
opened, with nothing to rebuild. Rebuild only if the checkout moves. The app is
put in ~/Applications unless another folder is given; it is never put in the
repository, since it names the checkout's place on this Mac.

macOS names an app, in the menu bar and the Dock, after the bundle its program
sits in. So Python is started through a link inside the bundle, and the bundle
is made into a view of the checkout's venv: links to its pyvenv.cfg and lib
folder, where Python looks for them, one folder up from itself.
"""

import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAME = "Metaforic"
IDENTIFIER = "io.github.danielhaden.metaforic"
LOG = "$HOME/Library/Logs/Metaforic.log"
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
              "LaunchServices.framework/Support/lsregister")

LAUNCHER = """#!/bin/sh
# Runs Metaforic from its checkout; made by tools/make_app.py.
REPO={repo}
# Racket's raco and other tools, which a Finder launch doesn't put on PATH.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [ ! -x "$REPO/.venv/bin/python" ]; then
    osascript -e 'display alert "Metaforic can'"'"'t start" message "There is no Python environment at '"$REPO"'/.venv. Make it with uv, then open Metaforic again."'
    exit 1
fi
cd "$REPO" || exit 1
mkdir -p "$HOME/Library/Logs"
# Python from inside the bundle, so macOS calls it Metaforic, not python.
exec "$(dirname "$0")/python" -m metaforic "$@" >>"{log}" 2>&1
"""


def quoted(text: str) -> str:
    return "'" + text.replace("'", "'\"'\"'") + "'"


def make_app(destination: Path) -> Path:
    version = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]
    app = destination / f"{NAME}.app"
    if app.exists():
        shutil.rmtree(app)
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    shutil.copy2(REPO / "metaforic" / "resources" / f"{NAME}.icns",
                 contents / "Resources" / f"{NAME}.icns")
    launcher = contents / "MacOS" / NAME
    launcher.write_text(LAUNCHER.format(repo=quoted(str(REPO)), log=LOG), encoding="utf-8")
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    venv = REPO / ".venv"
    (contents / "MacOS" / "python").symlink_to(venv / "bin" / "python")
    (contents / "pyvenv.cfg").symlink_to(venv / "pyvenv.cfg")
    (contents / "lib").symlink_to(venv / "lib")
    with open(contents / "Info.plist", "wb") as plist:
        plistlib.dump({
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleIdentifier": IDENTIFIER,
            "CFBundleExecutable": NAME,
            "CFBundleIconFile": NAME,
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "CFBundleInfoDictionaryVersion": "6.0",
            "LSMinimumSystemVersion": "12.0",
            "LSApplicationCategoryType": "public.app-category.education",
            "NSHighResolutionCapable": True,
        }, plist)
    # So Finder and the Dock show the new icon rather than a remembered one.
    os.utime(app)
    if Path(LSREGISTER).exists():
        subprocess.run([LSREGISTER, "-f", str(app)], check=False)
    return app


if __name__ == "__main__":
    folder = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else Path.home() / "Applications"
    folder.mkdir(parents=True, exist_ok=True)
    print(make_app(folder))
