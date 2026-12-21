"""Vérifie un fichier .ora (structure OpenRaster attendue par Krita) et affiche ses calques.

    python tools/inspect_ora.py                 # .ora de la dernière session
    python tools/inspect_ora.py chemin.ora
    python tools/inspect_ora.py --extract DOSSIER   # extrait les PNG des calques
"""
import argparse
import io
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

import _common as c

errors = []


def fail(msg):
    errors.append(msg)
    print("[FAIL]", msg)


def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def walk(node, z, depth, w, h, extract):
    for child in node:
        indent = "  " * depth
        name = child.get("name")
        if child.tag == "stack":
            print("{}[groupe] {} opacity={} {}".format(indent, name, child.get("opacity"), child.get("visibility")))
            walk(child, z, depth + 1, w, h, extract)
        elif child.tag == "layer":
            src = child.get("src")
            try:
                data = z.read(src)
            except KeyError:
                fail("calque '{}' : {} absent de l'archive".format(name, src))
                continue
            size = png_size(data)
            info = ""
            try:
                from PIL import Image
                img = Image.open(io.BytesIO(data))
                alpha = img.getchannel("A") if "A" in img.getbands() else None
                bbox = alpha.getbbox() if alpha else (0, 0) + img.size
                info = " mode={} pixels peints bbox={}".format(img.mode, bbox)
            except ImportError:
                pass
            print("{}[calque] {} src={} {}x{}@({},{}) opacity={} {}{}{}".format(
                indent, name, src, *(size or ("?", "?")), child.get("x"), child.get("y"), child.get("opacity"), child.get("visibility"),
                " selected" if child.get("selected") == "true" else "", info))
            if size is None:
                fail("calque '{}' : {} n'est pas un PNG".format(name, src))
            else:
                # Krita réenregistre les calques rognés avec un décalage x/y : c'est valide.
                x, y = int(child.get("x", 0)), int(child.get("y", 0))
                if x < 0 or y < 0 or x + size[0] > w or y + size[1] > h:
                    fail("calque '{}' : {}x{} en ({}, {}) dépasse l'image {}x{}".format(name, *size, x, y, w, h))
            if extract:
                os.makedirs(extract, exist_ok=True)
                safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in name)
                with open(os.path.join(extract, safe + ".png"), "wb") as f:
                    f.write(data)


def main():
    c.utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?")
    ap.add_argument("--extract", metavar="DOSSIER")
    args = ap.parse_args()
    path = args.path
    if path is None:
        _, folder = c.load_session()
        path = c.find_ora(folder)
        if path is None:
            raise SystemExit("Pas de .ora dans {}".format(folder))
    print(path)

    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if not infos or infos[0].filename != "mimetype":
            fail("'mimetype' doit être le premier fichier")
        elif infos[0].compress_type != zipfile.ZIP_STORED:
            fail("'mimetype' doit être non compressé")
        elif z.read("mimetype") != b"image/openraster":
            fail("mimetype = {!r}".format(z.read("mimetype")))
        for required in ("stack.xml", "mergedimage.png"):
            if required not in z.namelist():
                fail("{} manquant".format(required))
        root = ET.fromstring(z.read("stack.xml"))
        w, h = int(root.get("w")), int(root.get("h"))
        print("Image {}x{}, version {}".format(w, h, root.get("version")))
        walk(root.find("stack"), z, 0, w, h, args.extract)
    print("OK" if not errors else "{} problème(s)".format(len(errors)))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
