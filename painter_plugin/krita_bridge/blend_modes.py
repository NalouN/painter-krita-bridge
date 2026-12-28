"""Modes de fusion Krita -> Painter et suivi des calques d'une session (module pur)."""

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
    "inverse_subtract": "LinearBurn",  # Krita : dessous + dessus - 1 ; Painter InverseSubtract : dessus - dessous
    "divide": "Divide",
}
# Krita a plusieurs variantes (HSY sans suffixe, HSI, HSL, HSV) ; Painter une seule.
for _suffix in ("", "_hsi", "_hsl", "_hsv"):
    KRITA_TO_PAINTER["color" + _suffix] = "Color"
    KRITA_TO_PAINTER["hue" + _suffix] = "Tint"
    KRITA_TO_PAINTER["saturation" + _suffix] = "Saturation"
KRITA_TO_PAINTER.update({"luminize": "Value", "intensity": "Value", "lightness": "Value", "value": "Value"})


# Seuls modes qui ont un sens sur des directions. « Combine Normal » de Krita prend le calque du dessous comme détail :
# mêmes valeurs que NormalMapInverseDetail (mesuré dans Krita 5.3.1 et Painter 12.2), pas que NormalMapDetail.
NORMAL_MAP_MODES = {"normal": "Normal", "combine_normal": "NormalMapInverseDetail"}


def painter_mode(krita_mode, normal_map=False):
    """Nom du mode Painter, ou None s'il n'a pas d'équivalent. ``normal_map`` : canal Normal."""
    return (NORMAL_MAP_MODES if normal_map else KRITA_TO_PAINTER).get(str(krita_mode).strip().lower().replace(" ", "_"))


def unsupported(krita_modes, gray=False, normal_map=False):
    """Modes Krita que Painter ne peut pas appliquer, triés. ``gray`` : canal en niveaux de gris, où les modes
    de couleur n'ont pas de sens. ``normal_map`` : canal Normal."""
    return sorted({str(mode) for mode in krita_modes if painter_mode(mode, normal_map) is None or
                   gray and painter_mode(mode) in ("Color", "Tint", "Saturation", "Value")})


def match_layers(old, new):
    """Retrouve chaque calque Krita dans l'envoi précédent : ``{numéro dans new: numéro dans old}``.

    Éléments : ``{"ids": [...], "name": ..., "blend": mode Painter}``. Krita change les identifiants en rouvrant un
    .ora : on compare alors le nom et le mode. Sans identifiants (envoi d'une seule image), le mode suffit."""
    def same_id(a, b):
        return bool(set(a.get("ids") or ()) & set(b.get("ids") or ()))

    def same_name(a, b):
        return bool(a.get("name")) and a.get("name") == b.get("name") and a.get("blend") == b.get("blend")

    def same_mode(a, b):
        return not (a.get("ids") and b.get("ids")) and a.get("blend") == b.get("blend")

    found = {}
    for same in (same_id, same_name, same_mode):
        for i, wanted in enumerate(new):
            if i not in found:
                match = next((j for j, known in enumerate(old) if j not in found.values() and same(known, wanted)), None)
                if match is not None:
                    found[i] = match
    return found


def longest_in_order(pairs):
    """Plus longue suite de couples ``(nouveau, ancien)``, triés par nouveau, dont l'ancien numéro augmente : les
    calques qui peuvent rester en place."""
    best = []  # best[k] : meilleure suite qui finit par le couple k
    for new, old in pairs:
        previous = max((chain for chain in best if chain[-1][1] < old), key=len, default=[])
        best.append(previous + [(new, old)])
    return max(best, key=len, default=[])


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
