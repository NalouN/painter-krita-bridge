"""Écriture d'un fichier OpenRaster (.ora) multi-calques, que Krita ouvre nativement.

Pur Python : les images sont fournies sous forme d'octets PNG déjà encodés.
"""
import zipfile
from xml.sax.saxutils import quoteattr


def _layer_xml(item, files, counter):
    if item["type"] == "group":
        inner = "".join(_layer_xml(child, files, counter) for child in item["children"])
        # isolation="auto" : Krita ouvre le groupe en mode pass-through (les modes de fusion de
        # ses calques agissent sur ce qui est sous le groupe) ; "isolate" : groupe isolé.
        return "<stack name={} opacity=\"{:.3f}\" visibility=\"{}\" isolation=\"{}\">{}</stack>".format(
            quoteattr(item["name"]),
            item.get("opacity", 1.0),
            "visible" if item.get("visible", True) else "hidden",
            "auto" if item.get("pass_through") else "isolate",
            inner,
        )
    counter[0] += 1
    src = "data/layer{}.png".format(counter[0])
    files[src] = item["png"]
    attrs = [
        "name={}".format(quoteattr(item["name"])),
        "src=\"{}\"".format(src),
        "x=\"0\" y=\"0\"",
        "opacity=\"{:.3f}\"".format(item.get("opacity", 1.0)),
        "visibility=\"{}\"".format("visible" if item.get("visible", True) else "hidden"),
        "composite-op=\"{}\"".format(item.get("composite", "svg:src-over")),
    ]
    if item.get("selected"):
        attrs.append("selected=\"true\"")
    return "<layer {}/>".format(" ".join(attrs))


def write_ora(path, width, height, tree, merged_png, thumbnail_png):
    """Écrit ``path``.

    ``tree`` est une liste du calque le plus haut au plus bas. Chaque élément est soit
    ``{"type": "layer", "name", "png", "opacity", "visible", "composite", "selected"}``
    soit ``{"type": "group", "name", "children": [...]}``.
    """
    files = {}
    counter = [0]
    body = "".join(_layer_xml(item, files, counter) for item in tree)
    stack_xml = (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        "<image version=\"0.0.5\" w=\"{}\" h=\"{}\" xres=\"72\" yres=\"72\">"
        "<stack>{}</stack></image>\n"
    ).format(width, height, body)

    with zipfile.ZipFile(path, "w") as z:
        # Le type MIME doit être le premier fichier, non compressé.
        z.writestr(zipfile.ZipInfo("mimetype"), "image/openraster", compress_type=zipfile.ZIP_STORED)
        z.writestr("stack.xml", stack_xml, compress_type=zipfile.ZIP_DEFLATED)
        for name, data in files.items():
            # Les PNG sont déjà compressés.
            z.writestr(name, data, compress_type=zipfile.ZIP_STORED)
        z.writestr("mergedimage.png", merged_png, compress_type=zipfile.ZIP_STORED)
        z.writestr("Thumbnails/thumbnail.png", thumbnail_png, compress_type=zipfile.ZIP_STORED)
