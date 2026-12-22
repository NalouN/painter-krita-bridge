"""Version du plugin et comparaison avec la dernière release GitHub (module pur).

``VERSION`` est à changer à chaque release : ``tools/make_release.py`` refuse une version différente.
"""
import json
import re

VERSION = "0.3.0"


def parse(text):
    """``"v0.2.0"`` -> ``(0, 2, 0)``, ou None si ce n'est pas un numéro de version à trois nombres."""
    match = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", str(text).strip())
    return tuple(int(n) for n in match.groups()) if match else None


def is_newer(latest, current=VERSION):
    latest, current = parse(latest), parse(current)
    return latest is not None and current is not None and latest > current


def latest_from_reply(data):
    """Numéro de version (``"0.2.0"``) dans la réponse JSON de l'API GitHub. ValueError si illisible."""
    reply = json.loads(data)
    version = parse(reply.get("tag_name", "")) if isinstance(reply, dict) else None
    if version is None:
        raise ValueError("no version number in the reply")
    return "{}.{}.{}".format(*version)
