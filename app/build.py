"""Build the standalone app for the OS this runs on (PyInstaller cannot cross-compile).

    pip install -r app/requirements-build.txt
    python app/build.py [0.2.0]  ->  dist/motorhub  (Linux)  or  dist/motorhub.exe  (Windows), in the project folder

requirements-build.txt is what the released builds are made with: every package at one version with its SHA-256, so pip
refuses any other file. Made for Linux and Windows from requirements.txt plus PyInstaller, only from packages at least a
week old. To take newer ones (uv: https://docs.astral.sh/uv/), then run the tests and a build:
    echo pyinstaller | uv pip compile - app/requirements.txt --universal --python-version 3.12 --generate-hashes
        --no-annotate --upgrade --exclude-newer "7 days" -o app/requirements-build.txt

The version comes from the release tag: GitHub Actions builds a pushed tag v0.2.0 as version 0.2.0. A local
build takes it as the argument; without one (or a tag) the app is "dev". It is written to app/src/_version.py
for the build only and removed afterwards, so running from source stays "dev".
The result bundles Python, the MCP library, pywebview (Windows) and the data files: users install nothing.
On Linux the app window uses the system's GTK/WebKitGTK; without it the dashboard opens in the browser.
"""
import os
import re
import sys

DATA = ("dashboard.html", "overlay.html", "tires.js", "TUNING_GUIDE.md", "icon.svg", "icon.png", "icon.ico", "ingame")   # ingame: a folder
HERE = os.path.dirname(os.path.abspath(__file__))              # app/; PyInstaller reads paths relative to the spec, so all absolute
ROOT = os.path.dirname(HERE)
SRC = os.path.join(HERE, "src")
VERSION_FILE = os.path.join(SRC, "_version.py")


def version(argv, env):
    """0.2.0 from the argument or a pushed v0.2.0 tag (GitHub Actions), else "dev". A suffix such as -t (test build) is kept."""
    tag = argv[1] if len(argv) > 1 else env.get("GITHUB_REF_NAME") if env.get("GITHUB_REF_TYPE") == "tag" else ""
    v = tag[1:] if tag.startswith("v") else tag
    if v and not re.fullmatch(r"\d+(\.\d+){1,2}(-[0-9A-Za-z]+)?", v):
        sys.exit(f"version {tag!r} must look like v0.2.0, 0.2.0 or v0.2.0-t")
    return v or "dev"


def main():
    import PyInstaller.__main__
    v = version(sys.argv, os.environ)
    print("building MotorHub", v)
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        f.write(f'VERSION = "{v}"\n')
    try:
        PyInstaller.__main__.run([
            os.path.join(ROOT, "motorhub.pyw"), "--name", "motorhub", "--onefile", "--console", "--clean", "--noconfirm",
            "--paths", SRC,   # console: Claude's --mcp needs stdio; the app drops the console window itself
            "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"), "--specpath", os.path.join(ROOT, "build"),
            *[f"--add-data={os.path.join(SRC, f)}{os.pathsep}{f if os.path.isdir(os.path.join(SRC, f)) else '.'}" for f in DATA],
            "--hidden-import", "_version",
            *(["--icon", os.path.join(SRC, "icon.ico")] if os.name == "nt" else []),   # the exe's own icon (Windows only)
        ])
    finally:
        os.remove(VERSION_FILE)


if __name__ == "__main__":
    main()
