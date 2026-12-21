"""Modes de fusion Krita -> Painter et suivi des calques d'une session vue 3D (module pur)."""

# Identifiants Krita (node.blendingMode()) -> noms de substance_painter.layerstack.BlendingMode.
KRITA_TO_PAINTER = {
    "normal": "Normal",
    "multiply": "Multiply",
    "screen": "Screen",
    "overlay": "Overlay",
    "darken": "Darken",
    "lighten": "Lighten",
    "add": "LinearDodge",
    "linear_dodge": "LinearDodge",
    "linear_burn": "LinearBurn",
    "burn": "ColorBurn",
    "dodge": "ColorDodge",
    "soft_light": "SoftLight",
    "soft_light_svg": "SoftLight",
    "hard_light": "HardLight",
    "vivid_light": "VividLight",
    "linear_light": "LinearLight",
    "pin_light": "PinLight",
    "diff": "Difference",
    "exclusion": "Exclusion",
    "subtract": "Subtract",
    "inverse_subtract": "InverseSubtract",
    "divide": "Divide",
}
# Krita a plusieurs variantes (HSY sans suffixe, HSI, HSL, HSV) ; Painter une seule.
for _suffix in ("", "_hsi", "_hsl", "_hsv"):
    KRITA_TO_PAINTER["color" + _suffix] = "Color"
    KRITA_TO_PAINTER["hue" + _suffix] = "Tint"
    KRITA_TO_PAINTER["saturation" + _suffix] = "Saturation"
KRITA_TO_PAINTER.update({"luminize": "Value", "intensity": "Value", "lightness": "Value", "value": "Value"})


def painter_mode(krita_mode):
    """Nom du mode Painter, ou None s'il n'a pas d'équivalent."""
    return KRITA_TO_PAINTER.get(str(krita_mode).strip().lower().replace(" ", "_"))


def layers_to_delete(existing, needed):
    """Numéros des calques Painter à supprimer avant de mettre à jour une session.

    ``existing`` / ``needed`` : numéros (ordre de bas en haut) déjà présents / à obtenir. Un calque
    créé arrive toujours en haut de la pile : s'il en manque un sous un calque déjà présent, on
    recrée les calques situés au-dessus pour garder l'ordre de Krita.
    """
    existing, needed = set(existing), set(needed)
    delete = existing - needed
    missing = needed - existing
    if missing:
        delete |= {i for i in existing if i > min(missing)}
    return delete
