"""Calques de référence, à ne pas envoyer vers Painter (module pur, sans Qt ni Krita)."""

PAINT_GROUP = "PaintOver"  # même nom dans uv_paintover.py, côté Painter


def _named(name, wanted):
    # startswith : Krita ajoute un suffixe aux copies (« ... Copy »).
    return name == wanted or name.startswith(wanted + " ")


def is_reference(name, parents, references):
    """``parents`` : noms des groupes qui contiennent le calque.

    Dans le groupe PaintOver, tout est de la peinture, même la copie d'une référence qui a gardé son nom."""
    return (any(_named(name, ref) for ref in references) and
            not any(_named(parent, PAINT_GROUP) for parent in parents))
