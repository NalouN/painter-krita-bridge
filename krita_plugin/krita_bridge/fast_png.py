"""Écriture PNG rapide pour les aperçus Live (module pur, sans Qt ni Krita).

Un aperçu est presque entièrement noir : ses lignes noires sont compressées une fois pour toutes, et seules
les autres passent dans zlib à chaque envoi."""
import functools
import struct
import zlib

ADLER_BASE = 65521


def _deflate(data):
    """Morceau deflate indépendant des autres : on peut les mettre bout à bout."""
    encoder = zlib.compressobj(1, zlib.DEFLATED, -15)
    return encoder.compress(data) + encoder.flush(zlib.Z_FULL_FLUSH)


@functools.lru_cache(maxsize=64)
def _zeros(size):
    return _deflate(bytes(size))


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def encode(pixels, width, height, bytes_per_line, channels):
    """Fichier PNG 8 bits à partir de lignes de ``bytes_per_line`` octets. ``channels`` : 1 (gris) ou 3 (RGB)."""
    size = width * channels
    if len(pixels) < bytes_per_line * (height - 1) + size:
        raise ValueError("not enough pixels")
    black = bytes(size)
    parts, adler, y = [b"\x78\x01"], 1, 0
    while y < height:
        start, rows = y, []
        while y < height and pixels[y * bytes_per_line:y * bytes_per_line + size] == black:
            y += 1
        count = y - start
        if count:
            # Par puissances de deux, pour retrouver les mêmes morceaux d'un envoi à l'autre.
            parts.extend(_zeros((size + 1) << bit) for bit in range(count.bit_length()) if count >> bit & 1)
            low, high = adler & 0xFFFF, adler >> 16
            adler = (high + count * (size + 1) * low) % ADLER_BASE << 16 | low
        while y < height:
            row = pixels[y * bytes_per_line:y * bytes_per_line + size]
            if row == black:
                break
            rows += (b"\0", row)  # 0 : ligne sans filtre
            y += 1
        if rows:
            data = b"".join(rows)
            parts.append(_deflate(data))
            adler = zlib.adler32(data, adler)
    parts.append(b"\x03\x00" + struct.pack(">I", adler))  # bloc final vide, puis somme de contrôle
    header = struct.pack(">IIBBBBB", width, height, 8, 0 if channels == 1 else 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", b"".join(parts))
            + _chunk(b"IEND", b""))
