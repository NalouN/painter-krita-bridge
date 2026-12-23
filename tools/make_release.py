"""Construit le zip distribuable (GitHub Releases, Gumroad).

    python tools/make_release.py 0.1.0          # -> _dist/krita-bridge-0.1.0.zip

À la racine du zip : Install.bat, Uninstall.bat et la doc. Le reste est rangé dans files/, avec numpy (requis par
la vue 3D) pour que l'installation marche sans connexion. Les outils de dev et les tests en sont exclus.
"""
import argparse
import hashlib
import os
import urllib.request
import zipfile

import _common as c

c.use_pure_modules()
from version import VERSION  # noqa: E402

ROOT_ITEMS = ["Install.bat", "Uninstall.bat", "README.md", "README.fr.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", "docs"]
FILES_ITEMS = ["install.ps1", "painter_plugin", "krita_plugin"]
SKIP_DIRS = {"__pycache__", "_vendor"}
SKIP_EXT = {".pyc", ".pyo"}

# numpy pour le Python 3.13 de Painter 12.2. Même version que $numpyVersion dans install.ps1.
NUMPY_WHEEL = "numpy-2.2.6-cp313-cp313-win_amd64.whl"
NUMPY_URL = ("https://files.pythonhosted.org/packages/cb/3b/"
             "d58c12eafcb298d4e6d0d40216866ab15f59e55d148a5658bb3132311fcf/" + NUMPY_WHEEL)
NUMPY_SHA256 = "b0544343a702fa80c95ad5d3d608ea3599dd54d4632df855e4c8d24eb6ecfa1c"


def iter_files(items):
    for entry in items:
        path = os.path.join(c.ROOT, entry)
        if os.path.isfile(path):
            yield path
            continue
        if not os.path.isdir(path):
            raise SystemExit("Fichier manquant : " + entry)
        for folder, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                if os.path.splitext(name)[1] not in SKIP_EXT:
                    yield os.path.join(folder, name)


def numpy_wheel():
    """Chemin du wheel numpy, téléchargé une fois dans _vendor/ et vérifié à chaque fois."""
    path = os.path.join(c.ROOT, "_vendor", NUMPY_WHEEL)
    if not os.path.isfile(path):
        print("Téléchargement de", NUMPY_WHEEL)
        with urllib.request.urlopen(NUMPY_URL, timeout=60) as response:
            data = response.read()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    with open(path, "rb") as f:
        if hashlib.sha256(f.read()).hexdigest() != NUMPY_SHA256:
            raise SystemExit("Empreinte incorrecte, supprime ce fichier : " + path)
    return path


def main():
    c.utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="ex. 0.1.0")
    args = ap.parse_args()
    if args.version != VERSION:
        raise SystemExit("VERSION vaut {} dans painter_plugin/krita_bridge/version.py : mets {} avant de "
                         "construire le zip.".format(VERSION, args.version))

    top = "krita-bridge-{}".format(args.version)
    out_dir = os.path.join(c.ROOT, "_dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, top + ".zip")
    wheel = numpy_wheel()
    count = 1
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for prefix, items in (("", ROOT_ITEMS), ("files/", FILES_ITEMS)):
            for path in iter_files(items):
                rel = os.path.relpath(path, c.ROOT).replace("\\", "/")
                z.write(path, "{}/{}{}".format(top, prefix, rel))
                count += 1
        z.write(wheel, "{}/files/vendor/{}".format(top, NUMPY_WHEEL), zipfile.ZIP_STORED)
    print("{} fichiers -> {} ({:.1f} Mo)".format(count, out, os.path.getsize(out) / 1e6))


if __name__ == "__main__":
    main()
