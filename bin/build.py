"""Build the standalone app for the OS this runs on (PyInstaller cannot cross-compile).

    pip install -r requirements.txt pyinstaller
    python bin/build.py      ->  dist/motortown  (Linux)  or  dist/motortown.exe  (Windows), in the project folder

The result bundles Python, the MCP library, pywebview (Windows) and the data files: users install nothing.
On Linux the app window uses the system's GTK/WebKitGTK; without it the dashboard opens in the browser.
"""
import os

import PyInstaller.__main__

DATA = ("dashboard.html", "TUNING_GUIDE.md", "parts.csv")
HERE = os.path.dirname(os.path.abspath(__file__))              # bin/; PyInstaller reads paths relative to the spec, so all absolute
ROOT = os.path.dirname(HERE)
PyInstaller.__main__.run([
    os.path.join(HERE, "motortown.py"), "--name", "motortown", "--onefile", "--clean", "--noconfirm",
    "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"), "--specpath", os.path.join(ROOT, "build"),
    *[f"--add-data={os.path.join(HERE, f)}{os.pathsep}." for f in DATA],
    "--exclude-module", "test_connector",
])
