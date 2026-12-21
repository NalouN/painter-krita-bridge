"""Construit le zip distribuable (GitHub Releases, Gumroad).

    python tools/make_release.py 0.1.0          # -> dist/krita-bridge-0.1.0.zip

Le zip contient uniquement ce qu'il faut à un artiste : les deux plugins, install.ps1, README, LICENSE,
CHANGELOG et docs/. Les outils de dev, les tests et les caches Python en sont exclus.
"""
import argparse
import os
import zipfile

import _common as c

INCLUDE = ["painter_plugin", "krita_plugin", "docs", "install.ps1", "README.md", "LICENSE", "CHANGELOG.md"]
SKIP_DIRS = {"__pycache__"}
SKIP_EXT = {".pyc", ".pyo"}


def iter_files():
    for entry in INCLUDE:
        path = os.path.join(c.ROOT, entry)
        if os.path.isfile(path):
            yield path
            continue
        for folder, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                if os.path.splitext(name)[1] not in SKIP_EXT:
                    yield os.path.join(folder, name)


def main():
    c.utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="ex. 0.1.0")
    args = ap.parse_args()

    top = "krita-bridge-{}".format(args.version)
    out_dir = os.path.join(c.ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, top + ".zip")
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in iter_files():
            rel = os.path.relpath(path, c.ROOT).replace("\\", "/")
            z.write(path, top + "/" + rel)
            count += 1
    print("{} fichiers -> {} ({:.0f} Ko)".format(count, out, os.path.getsize(out) / 1024))


if __name__ == "__main__":
    main()
