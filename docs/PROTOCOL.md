# Protocole Krita → Painter

Transport : TCP sur `127.0.0.1`. Painter écoute sur le premier port libre entre **52817 et 52836** et l'écrit
dans `session.json` (`port`).

Une connexion = **une requête**. Le client envoie un objet JSON en UTF-8, sur une seule ligne terminée par `\n`.
Painter répond par une ligne `{"ok": bool, "message": str}\n`, puis ferme la connexion. Tout ce qui suit la première
ligne est ignoré.

Taille maximale d'une requête : 64 Kio. Les images ne transitent jamais par le socket : on n'envoie que leur chemin.

## Actions

### `ping`
```json
{"action": "ping"}
```
→ `{"ok": true, "message": "Painter est connecté."}` (dans la langue de l'interface). Aucun jeton requis.

### `apply_uv_paintover` / `apply_view_paintover`
```json
{
  "action": "apply_uv_paintover",
  "session_id": "20261221-180351-6eac55",
  "token": "<session.json:token>",
  "image": "C:\\...\\sessions\\20261221-180351-6eac55\\krita_return_1797872583700.png"
}
```
L'action dépend de `session.json:mode` (`uv` → `apply_uv_paintover`, `view` → `apply_view_paintover`).

`image` : PNG RGBA non prémultiplié, à la taille du document (sinon il est redimensionné). L'alpha devient le masque.

`mask` (facultatif, mode UV) : PNG niveaux de gris du même dossier de session, blanc là où l'utilisateur a peint.
Quand il est présent, `image` est la couleur pleine (opaque) vue dans Krita, Base Color comprise, et son alpha
est ignoré : cela évite le liseré sombre qu'un fond noir transparent produirait une fois l'image redimensionnée.
Il est soumis au même contrôle de chemin que `image`.

`layers` (facultatif, mode vue 3D) : `[{"image": "<chemin>", "blend": "color"}, ...]`, de bas en haut, 64 au maximum.
Une image RGBA par calque ayant un mode de fusion ; les calques Normal qui se suivent sont réunis. `blend` est
l'identifiant Krita, traduit par `blend_modes.py`. Quand `layers` est présent, `image` est ignorée ; sinon `image`
est appliquée en Normal. Chaque chemin est soumis au même contrôle que `image`.

### `live_uv_paintover`
Désactivé dans la 0.2.0 (`LIVE_AVAILABLE` dans `docker.py`, action non routée dans `__init__.py` de Painter) : à tester avant activation.

Mêmes champs que `apply_uv_paintover`, mais `mask` est obligatoire. Aperçu envoyé après chaque trait (mode Live, UV
uniquement) : `image` (RGB) et `mask` (niveaux de gris) sont réduits à 1K ou 2K et importés tels quels, comme
ressources de **session**. Un masque vide est accepté (tout a été effacé). Si Painter est occupé, seul le dernier
aperçu est appliqué ; un `apply_uv_paintover` annule l'aperçu en attente.

### Réponses
`ok: true` avec un message de réussite. Si Painter est occupé, la réponse est aussi `ok: true` et
l'application est différée (le résultat est alors écrit dans le log Painter).

## Contrôles de sécurité (côté Painter)

| Contrôle | Message d'erreur |
|---|---|
| `session_id` sans `/ \ . :` et le dossier existe | `Identifiant de session invalide.` / `Session inconnue : …` |
| `token` identique à `session.json` | `Jeton de session invalide.` |
| Le projet ouvert est celui de la session (`project_uuid`) | `Le projet Painter de cette session n'est plus ouvert.` |
| `image` est un fichier situé **directement** dans le dossier de session | `Chemin d'image refusé : …` |
| `layers` : liste d'objets, 64 au maximum | `Liste de calques invalide …` |
| `action` correspond au `mode` de la session | `Ce message ne correspond pas au mode de la session.` |
| JSON valide et objet, 64 Kio au maximum | `Message invalide : …` / `Message trop long` |

Le jeton empêche un autre programme local d'appliquer une image sans connaître la session. La restriction de
chemin empêche d'importer un fichier arbitraire dans le projet.

## Tester sans Krita

```powershell
python tools/fake_krita.py ping
python tools/fake_krita.py send                 # mire sur la dernière session
python tools/fake_krita.py send --bad-token     # doit répondre "Jeton de session invalide."
```

## Faire évoluer le protocole

- Nouvelle action : l'ajouter dans `handlers` (`painter_plugin/krita_bridge/__init__.py`), côté Krita dans
  `send_to_painter()` (`krita_plugin/krita_bridge/docker.py`), dans `tools/fake_krita.py`, puis la documenter ici.
- Nouveau champ dans `session.json` : il doit rester facultatif pour le plugin Krita, et `version` doit être
  incrémenté si l'ancien plugin Krita ne peut plus fonctionner.
