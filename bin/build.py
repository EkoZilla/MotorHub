"""Build the standalone app for the OS this runs on (PyInstaller cannot cross-compile).

    pip install -r requirements.txt pyinstaller
    python bin/build.py [0.2.0]  ->  dist/motortown  (Linux)  or  dist/motortown.exe  (Windows), in the project folder

The version comes from the release tag: GitHub Actions builds a pushed tag v0.2.0 as version 0.2.0. A local
build takes it as the argument; without one (or a tag) the app is "dev". It is written to bin/_version.py
for the build only and removed afterwards, so running from source stays "dev".
The result bundles Python, the MCP library, pywebview (Windows) and the data files: users install nothing.
On Linux the app window uses the system's GTK/WebKitGTK; without it the dashboard opens in the browser.
"""
import os
import re
import sys

DATA = ("dashboard.html", "overlay.html", "tires.js", "TUNING_GUIDE.md", "parts.csv")
HERE = os.path.dirname(os.path.abspath(__file__))              # bin/; PyInstaller reads paths relative to the spec, so all absolute
ROOT = os.path.dirname(HERE)
VERSION_FILE = os.path.join(HERE, "_version.py")


def version(argv, env):
    """0.2.0 from the argument or a pushed v0.2.0 tag (GitHub Actions), else "dev"."""
    tag = argv[1] if len(argv) > 1 else env.get("GITHUB_REF_NAME") if env.get("GITHUB_REF_TYPE") == "tag" else ""
    v = tag[1:] if tag.startswith("v") else tag
    if v and not re.fullmatch(r"\d+(\.\d+){1,2}", v):
        sys.exit(f"version {tag!r} must look like v0.2.0 or 0.2.0")
    return v or "dev"


def main():
    import PyInstaller.__main__
    v = version(sys.argv, os.environ)
    print("building MotorHub", v)
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        f.write(f'VERSION = "{v}"\n')
    try:
        PyInstaller.__main__.run([
            os.path.join(HERE, "motortown.py"), "--name", "motortown", "--onefile", "--clean", "--noconfirm",
            "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"), "--specpath", os.path.join(ROOT, "build"),
            *[f"--add-data={os.path.join(HERE, f)}{os.pathsep}." for f in DATA],
            "--hidden-import", "_version", "--exclude-module", "test_connector",
        ])
    finally:
        os.remove(VERSION_FILE)


if __name__ == "__main__":
    main()
