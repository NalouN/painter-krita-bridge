"""Écriture PNG rapide pour les aperçus Live (module pur, sans Qt ni API). Même fichier dans les deux plugins.

Un aperçu est presque entièrement noir et change peu d'un trait à l'autre : l'image est compressée par bandes. Les
bandes noires sont compressées une fois pour toutes, et celles qui n'ont pas changé sont reprises de l'envoi précédent."""
import functools
import struct
import zlib

ADLER_BASE = 65521
BAND = 64  # lignes par bande


def _deflate(data):
    """Morceau deflate indépendant des autres : on peut les mettre bout à bout."""
    encoder = zlib.compressobj(1, zlib.DEFLATED, -15)
    return encoder.compress(data) + encoder.flush(zlib.Z_FULL_FLUSH)


@functools.lru_cache(maxsize=64)
def _zeros(size):
    return _deflate(bytes(size))


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _join_adler(first, second, length):
    """Somme de contrôle de deux morceaux mis bout à bout ; ``length`` : taille du second."""
    low = (first & 0xFFFF) + (second & 0xFFFF) - 1
    high = (first >> 16) + (second >> 16) + length * ((first & 0xFFFF) - 1)
    return high % ADLER_BASE << 16 | low % ADLER_BASE


def encode(pixels, width, height, bytes_per_line, channels, cache=None):
    """Fichier PNG 8 bits à partir de lignes de ``bytes_per_line`` octets. ``channels`` : 1 (gris) ou 3 (RGB).

    ``cache`` : dictionnaire à redonner pour l'image suivante de la même suite. Il est vérifié octet par octet."""
    size = width * channels
    if len(pixels) < bytes_per_line * (height - 1) + size:
        raise ValueError("not enough pixels")
    shape = width, height, bytes_per_line, channels
    if cache is None or cache.get("shape") != shape:
        cache = {} if cache is None else cache
        cache.clear()
        cache["shape"] = shape
    parts, adler = [b"\x78\x01"], 1
    for y in range(0, height, BAND):
        count = min(BAND, height - y)
        raw = pixels[y * bytes_per_line:(y + count) * bytes_per_line]
        known = cache.get(y)
        if known is None or known[0] != raw:
            rows = []
            for start in range(0, count * bytes_per_line, bytes_per_line):
                rows += (b"\0", raw[start:start + size])  # 0 : ligne sans filtre
            data = b"".join(rows)
            packed = _zeros(len(data)) if data == bytes(len(data)) else _deflate(data)
            known = cache[y] = raw, packed, zlib.adler32(data), len(data)
        parts.append(known[1])
        adler = _join_adler(adler, known[2], known[3])
    parts.append(b"\x03\x00" + struct.pack(">I", adler))  # bloc final vide, puis somme de contrôle
    header = struct.pack(">IIBBBBB", width, height, 8, 0 if channels == 1 else 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", b"".join(parts))
            + _chunk(b"IEND", b""))
