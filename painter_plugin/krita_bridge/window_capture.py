"""Image d'une fenêtre Windows, même recouverte par une autre (ctypes seul, sans Qt ni Krita)."""
import ctypes
from ctypes import wintypes

PW_CLIENTONLY, PW_RENDERFULLCONTENT = 1, 2  # le second est nécessaire pour un rendu Vulkan / OpenGL
HALFTONE, SRCCOPY = 4, 0x00CC0020

_functions = {}


def _api():
    """Fonctions Windows avec leurs types. Copies privées : d'autres plugins utilisent aussi ctypes."""
    if not _functions:
        user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        integer, pointer, handle = ctypes.c_int, ctypes.c_void_p, wintypes.HANDLE
        for library, name, result, arguments in (
                (user, "IsWindow", integer, [handle]),
                (user, "IsIconic", integer, [handle]),
                (user, "GetClientRect", integer, [handle, pointer]),
                (user, "GetDC", handle, [handle]),
                (user, "ReleaseDC", integer, [handle, handle]),
                (user, "PrintWindow", integer, [handle, handle, wintypes.UINT]),
                (gdi, "CreateCompatibleDC", handle, [handle]),
                (gdi, "CreateCompatibleBitmap", handle, [handle, integer, integer]),
                (gdi, "SelectObject", handle, [handle, handle]),
                (gdi, "SetStretchBltMode", integer, [handle, integer]),
                (gdi, "SetBrushOrgEx", integer, [handle, integer, integer, pointer]),
                (gdi, "StretchBlt", integer, [handle] + [integer] * 4 + [handle] + [integer] * 4 + [wintypes.DWORD]),
                (gdi, "GetDIBits", integer, [handle, handle, wintypes.UINT, wintypes.UINT, pointer, pointer,
                                             wintypes.UINT]),
                (gdi, "DeleteObject", integer, [handle]),
                (gdi, "DeleteDC", integer, [handle])):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
            _functions[name] = function
    return _functions


def fit(width, height, max_width, max_height):
    """Plus grande taille aux mêmes proportions qui tient dans le cadre, sans agrandir l'image."""
    scale = min(1.0, max_width / width, max_height / height)
    return max(1, int(width * scale)), max(1, int(height * scale))


def crop(area, max_width, max_height):
    """Partie centrale de ``area`` aux proportions du cadre, pour le remplir sans bande vide."""
    x, y, width, height = area
    ratio = max(1, max_width) / max(1, max_height)
    new_width, new_height = min(width, round(height * ratio)), min(height, round(width / ratio))
    return x + (width - new_width) // 2, y + (height - new_height) // 2, max(1, new_width), max(1, new_height)


def is_open(window):
    return bool(_api()["IsWindow"](window))


def is_minimized(window):
    return bool(_api()["IsIconic"](window))


def grab(window, area, max_width, max_height):
    """(pixels BGRX, largeur, hauteur) de ``area`` = (x, y, largeur, hauteur) dans la fenêtre, réduit
    pour tenir dans le cadre donné. None si la capture échoue."""
    api = _api()
    client = wintypes.RECT()
    if not api["GetClientRect"](window, ctypes.byref(client)) or client.right <= 0 or client.bottom <= 0:
        return None
    x, y = max(0, area[0]), max(0, area[1])
    source = min(area[0] + area[2], client.right) - x, min(area[1] + area[3], client.bottom) - y
    if source[0] <= 0 or source[1] <= 0:
        return None
    width, height = fit(source[0], source[1], max_width, max_height)
    window_dc = api["GetDC"](window)
    if not window_dc:
        return None
    contexts, bitmaps = [], []
    try:
        for size in ((client.right, client.bottom), (width, height)):
            context = api["CreateCompatibleDC"](window_dc)
            contexts.append(context)
            bitmap = api["CreateCompatibleBitmap"](window_dc, *size)
            bitmaps.append((bitmap, api["SelectObject"](context, bitmap)))
        if not api["PrintWindow"](window, contexts[0], PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            return None
        api["SetStretchBltMode"](contexts[1], HALFTONE)
        api["SetBrushOrgEx"](contexts[1], 0, 0, None)
        if not api["StretchBlt"](contexts[1], 0, 0, width, height, contexts[0], x, y, *source, SRCCOPY):
            return None
        # GetDIBits demande un bitmap qui n'est plus sélectionné dans un contexte.
        api["SelectObject"](contexts[1], bitmaps[1][1])
        # BITMAPINFOHEADER : 32 bits, hauteur négative = première ligne en haut.
        header = (ctypes.c_uint32 * 10)(40, width, -height & 0xFFFFFFFF, 1 | 32 << 16)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if api["GetDIBits"](window_dc, bitmaps[1][0], 0, height, pixels, header, 0) != height:
            return None
        return pixels.raw, width, height
    finally:
        for context, (bitmap, previous) in zip(contexts, bitmaps):
            api["SelectObject"](context, previous)
            api["DeleteObject"](bitmap)
        for context in contexts:
            api["DeleteDC"](context)
        api["ReleaseDC"](window, window_dc)
