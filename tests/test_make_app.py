import plistlib
import subprocess
import sys

import pytest

from tools.make_app import REPO, make_app


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac app")
def test_makes_an_app_that_runs_this_checkout(tmp_path):
    app = make_app(tmp_path)
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleName"] == "Metaforic" and info["CFBundleExecutable"] == "Metaforic"
    assert (contents / "Resources" / "Metaforic.icns").is_file()
    assert (contents / "MacOS" / "python").resolve() == (REPO / ".venv/bin/python").resolve()
    assert str(REPO) in (contents / "MacOS" / "Metaforic").read_text()
    # Python started from inside the bundle still finds the checkout's packages.
    found = subprocess.run([contents / "MacOS" / "python", "-c",
                            "import metaforic, PySide6; print(metaforic.__file__)"],
                           capture_output=True, text=True, check=True).stdout
    assert found.strip() == str(REPO / "metaforic" / "__init__.py")
