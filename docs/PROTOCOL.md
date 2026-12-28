# Protocole Krita → Painter

Transport : TCP sur `127.0.0.1`. Painter écoute sur le premier port libre entre **52817 et 52836**, ou sur un port
choisi par Windows si toute la plage est prise ou réservée (Hyper-V, WSL, Docker), et l'écrit dans `session.json` (`port`).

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

### `locate_view`
`{"action": "locate_view"}` → `message` est un texte JSON `{"window": <HWND>, "area": [x, y, largeur, hauteur]}` : la
fenêtre de Painter (ou celle de la vue 3D détachée) et la zone de la vue 3D, en pixels depuis le coin intérieur de la fenêtre. Aucun jeton requis :
l'action ne lit et ne modifie rien dans le projet.

### `move_view`
```json
{"action": "move_view", "session_id": "...", "token": "...", "orbit": [-12.0, 4.5]}
```
Déplace la caméra de Painter. Champs facultatifs, cumulables, bornés côté Painter :
- `orbit` `[lacet, tangage]` : degrés, autour du centre de la scène ;
- `pan` `[droite, haut]` : déplacement de la caméra, en fraction de la hauteur visible ;
- `zoom` `[facteur]` : multiplie la distance (ou la hauteur orthographique) ; moins de 1 rapproche ;
- `frame` `[largeur, hauteur]` : cadre le modèle dans la partie centrale de la vue (fractions de 0 à 1).

Jeton et projet sont vérifiés comme pour un envoi ; les deux modes de session conviennent.

### `apply_uv_paintover` / `apply_view_paintover`
```json
{
  "action": "apply_uv_paintover",
  "session_id": "20261221-180351-6eac55",
  "token": "<session.json:token>",
  "image": "C:\\...\\sessions\\20261221-180351-6eac55\\krita_return_1797872583700.png"
}
```
Le canal visé n'est pas dans le message : Painter lit `session.json:channel`.
L'action dépend de `session.json:mode` (`uv` → `apply_uv_paintover`, `view` → `apply_view_paintover`).

`image` : PNG RGBA non prémultiplié, à la taille du document (sinon il est redimensionné). L'alpha devient le masque.

`mask` (facultatif, mode UV) : PNG niveaux de gris du même dossier de session, l'opacité de la peinture.
Quand il est présent, `image` est une couleur pleine (opaque) et son alpha est ignoré. Calques tous en mode Normal : couleur
de la peinture seule, prolongée autour des traits. Sinon : image vue dans Krita, image de départ comprise, avec un masque
blanc partout où un calque est peint. La couleur pleine évite le liseré sombre qu'un fond noir transparent produirait une fois l'image redimensionnée.
Il est soumis au même contrôle de chemin que `image`.

`layers` (facultatif) : `[{"image": "<chemin>", "blend": "color"}, ...]`, de bas en haut, 64 au maximum.
Chaque entrée a aussi `ids` (identifiants des calques Krita réunis, 20 au maximum) et `name` (nom du
premier), facultatifs, pour reconnaître un calque d'un envoi à l'autre. En mode UV et en Live, elle a aussi un `mask`, et `image` / `mask` à la racine restent obligatoires : c'est l'image
complète vue dans Krita, utilisée si un mode n'existe pas dans Painter et pour reconstruire un document perdu.
Une image RGBA par calque ayant un mode de fusion ; les calques Normal qui se suivent sont réunis. `blend` est
l'identifiant Krita, traduit par `blend_modes.py`. En vue 3D, quand `layers` est présent, `image` est ignorée ; sinon `image`
est appliquée en Normal. Canal Normal : images au format OpenGL ; seuls `normal` et `combine_normal` sont acceptés comme `blend`, sinon `image` est utilisée. Chaque chemin est soumis au même contrôle que `image`.

### `live_uv_paintover`
Mêmes champs que `apply_uv_paintover`, mais `mask` est obligatoire. Aperçu envoyé après chaque trait (mode Live, UV
uniquement) : `image` (RGB, ou niveaux de gris en Roughness) et `mask` (niveaux de gris) sont réduits à 1K ou 2K et importés tels quels, comme
ressources de **session**. Un masque vide est accepté (tout a été effacé). Si Painter est occupé, seul le
dernier envoi UV de la session (aperçu ou complet) est appliqué.

### `live_view_paintover`
Mêmes champs que `live_uv_paintover`, pour une session vue 3D. Si `layers` est présent, seules ses images sont utilisées ; sinon,
`image` et `mask` de la racine, en Normal. Les images ont les proportions du document et toutes la même taille : Painter les
projette sur des textures de 1K (image de 1024 pixels au plus) ou 2K. Le premier aperçu prépare la projection, les suivants la réutilisent.

Krita écrit aussi la liste des images de chaque envoi vue 3D dans `krita_return_<ms>.json` ou `krita_live_<ms>.json`. Elle n'est pas
dans le message : elle sert à reconstruire un document perdu (`storage.last_view_sent`).

### Réponses
La réponse à `apply_uv_paintover`, `apply_view_paintover` et `live_view_paintover` arrive une fois les images préparées et appliquées. Si un message plus récent de la même
session arrive pendant la préparation, l'envoi est abandonné : `ok: true`, `Remplacé par un envoi plus récent.`

`ok: true` avec un message de réussite. Si Painter est occupé, la réponse est aussi `ok: true` et
l'application est différée (le résultat est alors écrit dans le log Painter).

Pendant que Painter enregistre le projet, celui-ci est verrouillé : les quatre messages de peinture attendent la fin de
l'enregistrement avant d'être contrôlés et appliqués, et la réponse arrive ensuite.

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
python tools/fake_krita.py live --count 10      # mesure le mode Live côté Painter, sans Krita
python tools/fake_krita.py send --bad-token     # doit répondre "Jeton de session invalide."
```

## Faire évoluer le protocole

- Nouvelle action : l'ajouter dans `handlers` (`painter_plugin/krita_bridge/__init__.py`), côté Krita dans
  `send_to_painter()` (`krita_plugin/krita_bridge/docker.py`), dans `tools/fake_krita.py`, puis la documenter ici.
- Nouveau champ dans `session.json` : il doit rester facultatif pour le plugin Krita, et `version` doit être
  incrémenté si l'ancien plugin Krita ne peut plus fonctionner.
