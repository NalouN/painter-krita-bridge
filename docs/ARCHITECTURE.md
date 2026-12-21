# Architecture

Krita Bridge, ce sont deux plugins indépendants qui ne partagent aucun code. Ils communiquent par des
**fichiers** (un dossier de session) et par **un message TCP local** (voir [PROTOCOL.md](PROTOCOL.md)).

```
Substance 3D Painter (PySide6)                         Krita (PyQt5)
┌──────────────────────────────┐   .ora + session.json   ┌───────────────────────────┐
│ __init__.py  panneau, routage│ ──────────────────────► │ docker.py                  │
│ uv_paintover.py   mode UV    │   (QProcess lance       │  - docker "Krita Bridge"   │
│ view_paintover.py mode vue 3D│    krita.exe <ora>)     │  - envoi auto sur Ctrl+S   │
│ bridge_server.py  QTcpServer │ ◄────────────────────── │  - export du groupe        │
│ obj_uv / ora / reproject     │  JSON 127.0.0.1:52817   │    PaintOver en PNG        │
│   (Python pur, testables)    │  + krita_return_*.png   │                            │
└──────────────────────────────┘                         └───────────────────────────┘
```

## Fichiers

| Fichier | Rôle | Dépendances |
|---|---|---|
| `painter_plugin/krita_bridge/__init__.py` | Panneau Painter, chemin de Krita, routage des actions TCP | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/bridge_server.py` | Serveur TCP local, une ligne JSON par connexion | PySide6 |
| `painter_plugin/krita_bridge/uv_paintover.py` | Mode UV + `apply_texture()` (fill layer + masque), partagé avec la vue 3D | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/view_paintover.py` | Mode vue 3D : capture, caméra, alignement du mesh, reprojection | PySide6, `substance_painter`, numpy |
| `*/krita_bridge/texts.py` (un par plugin) | Traductions de l'interface (`tr`) | aucune |
| `painter_plugin/krita_bridge/blend_modes.py` | Modes de fusion Krita → Painter, ordre des calques d'une session | aucune |
| `painter_plugin/krita_bridge/obj_uv.py` | Lecture d'OBJ (arêtes UV, mesh triangulé) | aucune |
| `painter_plugin/krita_bridge/ora.py` | Écriture d'OpenRaster multi-calques | aucune |
| `painter_plugin/krita_bridge/reproject.py` | Caméra, rastérisation, z-buffer, projection écran → UV | numpy |
| `krita_plugin/krita_bridge/docker.py` | Docker Krita, extension (action + envoi sur sauvegarde) | PyQt5, `krita` |

Règle : les trois modules purs n'importent ni Qt ni l'API d'un logiciel, pour rester testables
(`tests/`, `tools/`).

## Mode UV

1. `start_uv_paintover()` : texture set actif (refus si UDIM ou sans Base Color).
2. Export de la Base Color avec un preset d'export temporaire (`export_project_textures`) et export du mesh en
   OBJ (`export_mesh`, mis en cache par projet dans `%TEMP%\KritaBridge\mesh\`).
3. Tracé du wireframe UV (`obj_uv.read_uv_edges`) filtré sur le matériau du texture set ; si le nom n'existe pas
   dans l'OBJ, toutes les UV sont tracées (avertissement dans le log).
4. Écriture de `uv_paintover_<texture set>.ora` : groupe `PaintOver` › `Paint 1`, `UV Guide`, `Base Color (Painter)`.
5. `session.json` est écrit, puis Krita est lancé sur le `.ora`.
6. Retour : `handle_return()` → `apply_texture()` sépare la couleur et l'alpha, importe les deux PNG comme
   ressources du projet, puis crée ou met à jour le fill layer **Krita Paint Over** et son masque.

## Mode vue 3D

1. `find_viewport_widget()` cherche le widget du rendu 3D (classes Qt + indices de nom), `capture_widget()`
   capture la zone à l'écran (ça marche aussi avec Vulkan ou OpenGL).
2. `camera_dict()` lit `sp.display.Camera.get_default_camera()`. L'ordre d'Euler et l'axe du FOV viennent de
   QSettings (voir [CAMERA_CALIBRATION.md](CAMERA_CALIBRATION.md)).
3. Le mesh exporté est recalé sur la boîte englobante de la scène (`reproject.scene_alignment`).
   Si l'écart de proportions dépasse 2 %, un avertissement est écrit dans le log.
4. Chaque texture set (sans UDIM) est associé à ses matériaux OBJ (`_texture_targets`).
5. Le `.ora` contient `PaintOver` › `Paint 1`, `Contrôle alignement` (silhouettes calculées) et `Vue 3D (Painter)`.
6. Retour : z-buffer écran, puis rastérisation de chaque texture set en espace UV. Chaque texel visible prend la
   couleur du paint over, avec un fondu sur les angles rasants (75° → 85°) et une dilatation de 2 texels. Le
   résultat passe par `apply_texture()` → un fill layer **Krita View Paint Over** par texture set.

## Session

Dossier : `%TEMP%\KritaBridge\sessions\<AAAAMMJJ-HHMMSS-hex6>\`

| Fichier | Créé par | Contenu |
|---|---|---|
| `session.json` | Painter | voir ci-dessous |
| `uv_paintover_<ts>.ora` / `view_paintover.ora` | Painter | document ouvert dans Krita |
| `basecolor.png` | Painter (UV) | Base Color exportée |
| `mesh.obj` | Painter (vue 3D) | copie du mesh au moment de la capture |
| `krita_return_<ms>.png` | Krita | UV : couleur pleine vue dans Krita (guide masqué) ; vue 3D : calques hors références (RGBA) |
| `krita_return_<ms>_<n>.png` | Krita | vue 3D : images suivantes quand des calques ont un mode de fusion |
| `krita_return_<ms>_mask.png` | Krita | UV : masque (blanc là où l'utilisateur a peint) |
| `return_color_*.png`, `return_mask_*.png` | Painter | images importées comme ressources |
| `projected_<ts>_<n>.png` | Painter (vue 3D) | paint over reprojeté en UV |

`session.json` commun : `version` (1), `mode` (`"uv"` \| `"view"`), `session_id`, `token` (32 hex), `port`,
`paint_group` (`"PaintOver"`), `project_uuid`.

- UV : `texture_set`, `stack`, `width`, `height`.
- Vue 3D : `camera` (position, rotation, field_of_view, focal_length, orthographic_height, perspective, width,
  height, euler_order, fov_axis, zbuffer_size, document_scale, orthographic_scale), `alignment` (scale, offset, mismatch, radius), `targets`
  (`[{texture_set, stack, materials, width, height}]`), `viewport_widget`.

Krita retrouve la session grâce au `session.json` placé à côté du document ouvert. Il faut donc enregistrer
dans ce même dossier (Ctrl+S, pas « Enregistrer sous » ailleurs).

## Persistance côté Painter

- Métadonnées du projet, contexte `krita_bridge`, clé `layers` : `{layer_key: {layer: uid, mask_fill: uid}}`.
  `layer_key` vaut `session_id` en mode UV et `session_id/texture_set` en vue 3D. Un nouvel envoi de la même
  session met donc à jour le même calque. Si le calque a été supprimé, il est recréé.
- QSettings `KritaBridge/SubstancePainter` (registre `HKCU\Software\KritaBridge\SubstancePainter`) :
  `krita_path`, `euler_order`, `fov_axis`.
- Côté Krita : réglage `krita_bridge/auto_send` (kritarc).
