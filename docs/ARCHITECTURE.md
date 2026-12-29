# Architecture

Krita Bridge, ce sont deux plugins indépendants qui ne partagent aucun code. Ils communiquent par des
**fichiers** (un dossier de session) et par **un message TCP local** (voir [PROTOCOL.md](PROTOCOL.md)).

```
Substance 3D Painter (PySide6)                         Krita (PyQt5)
┌──────────────────────────────┐   .ora + session.json   ┌───────────────────────────┐
│ __init__.py  panneau, routage│ ──────────────────────► │ docker.py                  │
│ uv_paintover.py   mode UV    │   (launch.py lance      │  - docker "Krita Bridge"   │
│ view_paintover.py mode vue 3D│    krita.exe <ora>)     │  - envoi auto sur Ctrl+S   │
│ bridge_server.py  QTcpServer │ ◄────────────────────── │  - export en PNG de tous   │
│ obj_uv / ora / reproject /   │  JSON 127.0.0.1:52817   │    les calques visibles,   │
│ blend_modes (Python pur)     │  + krita_return_*.png   │    sauf les références     │
└──────────────────────────────┘                         └───────────────────────────┘
```

## Fichiers

| Fichier | Rôle | Dépendances |
|---|---|---|
| `painter_plugin/krita_bridge/__init__.py` | Panneau Painter, chemin de Krita, routage des actions TCP | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/bridge_server.py` | Serveur TCP local, une ligne JSON par connexion | PySide6 |
| `painter_plugin/krita_bridge/background.py` | Travaux longs dans un thread, résultat rendu dans le thread principal | PySide6 |
| `painter_plugin/krita_bridge/uv_paintover.py` | Mode UV, et code partagé avec la vue 3D : sessions, contrôles des messages, `apply_texture()` (fill layer + masque) | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/view_paintover.py` | Mode vue 3D : capture, caméra, alignement du mesh, reprojection | PySide6, `substance_painter`, numpy |
| `painter_plugin/krita_bridge/updates.py` | Recherche d'une nouvelle release sur GitHub (une fois par jour au plus) | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/version.py` | `VERSION` du plugin, comparaison de versions | aucune |
| `*/krita_bridge/texts.py` (un par plugin) | Traductions de l'interface (`tr`) | aucune |
| `painter_plugin/krita_bridge/blend_fix.py` | Écart de rendu entre Krita (mélange en sRGB) et Painter (mélange en linéaire, modes de couleur en HSV) | numpy |
| `painter_plugin/krita_bridge/blend_modes.py` | Modes de fusion Krita → Painter, ordre des calques d'une session | aucune |
| `painter_plugin/krita_bridge/obj_uv.py` | Lecture d'OBJ (arêtes UV, mesh triangulé) | aucune |
| `painter_plugin/krita_bridge/ora.py` | Écriture d'OpenRaster multi-calques | aucune |
| `painter_plugin/krita_bridge/brush_cursor.py` | Masque le pinceau de Painter pendant le travail dans Krita | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/orbit.py` | Tourner, déplacer et cadrer la caméra de Painter depuis Krita | aucune |
| `painter_plugin/krita_bridge/reproject.py` | Caméra, rastérisation, z-buffer, projection écran → UV | numpy |
| `painter_plugin/krita_bridge/icons.py` | Icônes du panneau, dessinées au trait | PySide6 |
| `painter_plugin/krita_bridge/generators.py` | « Matériau Paintover » et « Roughness depuis la Base Color » : calques Substance calculés par Painter (`materials/*.sbsar`) | `substance_painter` |
| `painter_plugin/krita_bridge/normal_from_color.py` | « Normal depuis la Base Color » : export des maps, fenêtre de réglages, fill layer | PySide6, `substance_painter` |
| `painter_plugin/krita_bridge/mirror.py` | « Appliquer un miroir » : choix d'une session vue 3D et projection de l'autre côté | `substance_painter` |
| `painter_plugin/krita_bridge/relief_view.py` | Aperçu de cette fenêtre : zoom, déplacement, direction de la lumière | PySide6 |
| `painter_plugin/krita_bridge/panel_style.py` | Couleurs, boutons et blocs communs au panneau et à ses fenêtres | PySide6 |
| `painter_plugin/krita_bridge/normal_map.py` | Calcul du relief et des normals | numpy |
| `krita_plugin/krita_bridge/icons.py` | Icônes du panneau Krita, même style que dans Painter | PyQt5 |
| `krita_plugin/krita_bridge/normal_picker.py` | Sphère du panneau Krita, qui donne sa couleur au pinceau | PyQt5, `krita` |
| `krita_plugin/krita_bridge/normal_color.py` | Direction ↔ couleur d'une normal map | aucune |
| `fast_png.py` (le même fichier dans les deux plugins) | Mode Live : écriture rapide des aperçus, par bandes | aucune |
| `krita_plugin/krita_bridge/references.py` | Reconnaît les calques de référence, à ne pas envoyer | aucune |
| `krita_plugin/krita_bridge/live_area.py` | Mode Live : taille de l'aperçu et zones à relire | aucune |
| `krita_plugin/krita_bridge/view_docker.py` | Panneau « Vue Painter » | PyQt5, `krita` |
| `window_capture.py` (le même fichier dans les deux plugins) | Image d'une fenêtre Windows, même recouverte | ctypes |
| `krita_plugin/krita_bridge/docker.py` | Docker Krita, extension (action + envoi sur sauvegarde) | PyQt5, `krita` |

Règle : les modules purs (`obj_uv`, `ora`, `reproject`, `normal_map`, `blend_modes`, `storage`, `texts`, `version`) n'importent ni Qt ni l'API d'un logiciel, pour rester testables
(`tests/`, `tools/`).

## Mode UV

1. `start_uv_paintover()` : texture set actif (refus si UDIM ou sans le canal choisi dans « Canal » : `CHANNELS`).
2. Export du canal (Base Color, Roughness ou Normal), à la taille choisie dans le panneau (8K par défaut), avec un preset d'export temporaire (`export_project_textures`) et export du mesh en
   OBJ (`export_mesh`, mis en cache par projet dans `%TEMP%\KritaBridge\mesh\`).
3. Tracé du wireframe UV (`obj_uv.read_uv_edges`) filtré sur le matériau du texture set ; si le nom n'existe pas
   dans l'OBJ, toutes les UV sont tracées (avertissement dans le log).
4. Écriture de `uv_paintover_<texture set>.ora` : groupe `PaintOver` › `Paint 1`, `UV Guide` (masqué), `Base Color (Painter)`
   (ou `Roughness (Painter)`, avec `_Roughness` à la fin du nom du fichier).
5. `session.json` est écrit, puis Krita est lancé sur le `.ora`.
6. Dans Krita, `_export_images()` masque le guide UV, puis `_read_uv()` et `_render_uv()` (partagés avec le Live) préparent une couleur opaque et
   un masque :
   - calques tous en mode Normal : la peinture seule, prolongée de 7 pixels autour des traits (`_spread_color`), et son
     alpha. Painter fait le mélange : les bords adoucis suivent la texture si elle change ensuite ;
   - avec des modes de fusion : en plus, une couleur et un masque par calque (les Normal qui se suivent sont réunis), dans
     `layers`. Painter crée un fill layer par image, avec le mode équivalent. `_uv_layers()` retrouve chaque calque d'un
     envoi à l'autre (`blend_modes.match_layers` : identifiant Krita, sinon nom et mode, car un `.ora` rouvert change les
     identifiants). Ceux qui gardent leur ordre restent en place ; l'API de Painter ne sachant pas déplacer un calque, les
     autres sont recréés avec leur opacité, leur visibilité et leur mode. `_match_krita()` ajoute tout en haut un calque
     Multiply et un calque Divide pour retrouver l'image de Krita, calculés à 2K (1K en Live) sur la texture de départ du
     document. Pas en Roughness : Painter y mélange les valeurs brutes, comme Krita ;
   - sinon, et comme image complète de secours (calque de filtre, alpha hérité, style de calque, calque sous l'image de départ :
     `_separable_units`) : l'image vue à l'écran, image de départ comprise, et un masque blanc là où un calque est peint.
7. Retour : `handle_return()` prépare les images dans un thread (`_prepare`), puis `_apply()` importe la couleur et le masque
   comme ressources du projet, dans le thread principal, puis crée ou met à jour le fill layer **Krita Paint Over**, actif sur ce seul canal. Roughness : l'image est convertie
   en gris et lue en données brutes (`_use_raw_values`), dans **Krita Paint Over (Roughness)**.

### Canal Normal (UV seulement)

Mesuré dans Painter 12.2 :
- le canal exporté (`documentMap` `normal`) est au format du projet (OpenGL ou DirectX) et ne contient pas la normal bakée, que Painter
  ajoute au rendu et à l'export. Ne jamais la mettre dans un calque : elle compterait deux fois ;
- l'API ne donne pas ce format. L'espace de couleur par défaut d'une image non plus : `NormalXYZLeft` même dans un projet OpenGL.
  `normals_are_directx()` exporte donc en 128 pixels un calque provisoire de direction connue ;
- un calque ou un dossier neuf y est en `NormalMapDetail`, pas en `Normal` : le mode est donc toujours réglé à la création.

Dans Krita, la normal est toujours en OpenGL (`_flip_green`), comme ses pinceaux « Tangent normal ». Au retour, `set_opengl()` indique ce
format et Painter convertit. Seuls les modes Normal et `combine_normal` sont envoyés calque par calque (`NORMAL_MAP_MODES`) ; avec un autre,
Painter reçoit l'image vue dans Krita. Pas de vue 3D : ces couleurs dépendent du sens des UV, pas de l'écran.

### Envoi en arrière-plan

- Krita : `_send()` lit le document dans le thread principal (`prepare_send`), puis `FullSender` calcule, écrit les PNG et attend
  Painter dans un thread, dans les deux modes. Un envoi à la fois ; un nouvel envoi remplace celui de la même session encore en
  attente. Le Live de cette session attend la fin, pour qu'un aperçu plus récent n'arrive pas avant.
- À la fermeture, `_finish_sending()` attend l'envoi en cours (120 s au plus) : le thread s'arrêterait avec Krita.
- Painter : `background.run()` (`background.py`) exécute la préparation hors du thread principal. Rien de ce qui y tourne ne doit
  utiliser `substance_painter`. Le projet est contrôlé de nouveau ensuite, et un envoi dépassé par un plus récent
  (`_latest`) est abandonné. `run_send()` est commun aux deux modes : `_prepare()` en UV, `_project()` en vue 3D. Une projection
  peut durer près d'une minute : `check()` l'interrompt si le plugin s'arrête ou si un envoi plus récent arrive.

### Live

Dans les deux modes. En vue 3D, voir aussi « Live en vue 3D » plus bas.

`LiveSender` (Krita) surveille les relâchements de stylet, de souris et de touche. Après une pause aussi longue que la
dernière lecture du document (entre 30 et 150 ms ; 30 ms si des traits enchaînés attendent depuis 0,3 s et que lire prend moins de 60 ms) :

1. le guide UV est masqué, puis le document est verrouillé avec `tryBarrierLock()` (si Krita travaille encore, nouvel
   essai plus tard ; `waitForDone()` validerait une transformation en cours) ;
2. `_LiveDocument.read()` compare le document à la lecture précédente, par carrés de 512 pixels, et ne copie que les zones
   changées (`live_area.regions`). S'il n'y a qu'un calque, il compare ce calque ; sinon, l'image à l'écran, qui montre
   aussi une annulation sur un autre calque, et le calque actif, car un trait de la couleur du dessous ne se voit pas à l'écran.
   Tout est relu si un calque ou un de ses réglages change (`_signature`). Les pixels comparés restent en mémoire, pour un seul
   document : jusqu'à 512 Mo en 8K ;
3. un thread réduit ces zones à 1K ou 2K et les met en place dans l'aperçu (`render_new()`). Si l'image a changé, il écrit les
   PNG (`fast_png` reprend les bandes identiques à l'envoi précédent) et envoie `live_uv_paintover`. Un seul envoi à la
   fois : les traits posés entre-temps partent ensemble ensuite ;
4. Painter importe les images comme ressources de session (`_apply_live`), pour ne pas alourdir le projet. Avec des modes de
   fusion, `_match_krita()` est calculé avant, dans un thread.

Ctrl+S, *Envoyer* ou désactiver Live remplace l'aperçu par un envoi normal. Une erreur arrête le Live.

## Mode vue 3D

1. Si l'utilisateur a détaché la vue 3D, `_detached_view()` la reconnaît à sa fenêtre sans titre contenant un rendu ;
   les fenêtres séparées sont notées dans le log. Sinon, `_docked_view()` prend le widget `Viewer3D` de la zone centrale, y compris en split 2D/3D.
   Si la vue 3D est cachée (2D seule), ou en mode Baking ou Rendering, `_ViewSwitch` repasse en mode peinture, choisit l'entrée
   interne `Layout3DOnly` du menu de disposition, puis attend que la vue soit stable. La disposition n'est pas remise ensuite.
   Si Painter ne nomme pas ses vues ainsi, `find_viewport_rect()` cherche la zone écran du rendu 3D : widgets et fenêtres natives de la zone centrale, classés
   par type de rendu puis par taille. À défaut, la zone centrale sans ses barres d'outils. Les candidats sont dans le log.
2. Les texture sets de moins de 4K passent en 4K (`_raise_resolutions`). Painter ne signale pas la fin du recalcul :
   `_DeferredCapture` compare des captures successives et garde l'image quand le viewport est stable. Les résolutions
   d'origine sont remises dans tous les cas (erreur, arrêt du plugin).
3. `capture_rect()` photographie la fenêtre de Painter (`window_capture.py`, `PrintWindow`), jamais l'écran : une fenêtre passée
   devant n'apparaît pas dans la capture. L'image est agrandie selon le réglage
   « Échelle vue 3D » (8K au plus), pour peindre plus finement que l'écran.
4. `camera_dict()` lit `sp.display.Camera.get_default_camera()` (voir [CAMERA_CALIBRATION.md](CAMERA_CALIBRATION.md)).
5. Le mesh exporté est aligné sur la scène (`reproject.scene_alignment`) : gardé tel quel si l'échelle est la même,
   sinon mis à l'échelle et recentré. Au-delà de 2 % d'écart de proportions, un avertissement va dans le log.
6. Chaque texture set (sans UDIM) est associé à ses matériaux OBJ (`_texture_targets`). En Roughness, ceux sans ce canal sont écartés.
7. Le `.ora` contient `PaintOver` › `Paint 1`, puis les références : maillage visible, contrôle d'alignement
   (masqué par défaut), capture. En Roughness, un calque `Roughness (Painter)` cache la capture : le canal exporté, plaqué sur
   le modèle sans éclairage (`reproject.render_textures`), pour voir et prélever les vraies valeurs. Le panneau Krita les affiche ou les masque (`GUIDES` suit l'ordre de `reference_layers`).
8. Dans Krita, les calques de l'utilisateur partent seuls, sur fond transparent. Si l'un d'eux a un mode de fusion,
   `_blend_passes()` crée une image par mode, de bas en haut (les calques Normal qui se suivent sont réunis). Un calque de filtre
   est appliqué par Krita s'il n'a que des calques Normal dessous (`_split_at_filters`), sinon ignoré.
9. Retour (`_project`, dans un thread) : z-buffer écran, puis rastérisation de chaque texture set en espace UV, à au moins 2x sa
   résolution (au plus le réglage « Projection », 8K par défaut, mais jamais moins que le texture set). Les triangles et les texels loin
   de la peinture sont écartés tout de suite (`_painted_triangles`, `_near_paint`), avant le calcul des normales. Chaque texel visible prend la couleur du paint over (mipmaps contre le crénelage), avec un
   fondu sur les angles rasants (75° → 85°). Le résultat est étendu de 2 texels, puis de 8 texels de couleur sans
   alpha : sans eux, les bords s'assombrissent quand Painter redimensionne la texture.
10. Dans le thread principal, `_apply()` puis `apply_texture()` crée ou met à jour un fill layer **Krita View Paint Over** par texture set et par image, avec le
    mode de fusion Painter équivalent (`blend_modes.py`). `update_layers()` est commun aux deux modes : chaque calque est
    reconnu d'un envoi à l'autre et garde ses réglages. Les calques qui n'ont plus d'image sont supprimés.
    S'il y a des modes de fusion, `_match_krita()` ajoute au-dessus les mêmes calques Multiply et Divide qu'en UV
    (`color_fixes`), sauf en Roughness, calculés à 2K sur la Base Color exportée à la capture (`_export_bases`). Si elle
    manque, le premier envoi l'exporte, tant qu'aucun calque de la session n'est dans le projet.

### Live en vue 3D

- Krita lit les calques un par un (`_LiveDocument`), jamais l'image à l'écran, qui contient la capture.
- Painter projette dans un thread (`_project_live`). `reproject.ProjectionMap` retient quel pixel écran voit chaque texel : environ
  1 s à préparer au premier aperçu. `project(key=...)` garde la dernière projection de chaque calque et ne refait que ce qui a
  changé : environ 25 ms pour un petit trait en 2K, contre 750 ms pour une grande zone entière (mesuré sur un cube). Une seule
  session est gardée en mémoire (`_live_maps`), avec 12 projections au plus (`LIVE_FAST_LAYERS`) ; les calques en plus sont refaits en entier.
- Un texture set sans peinture mais qui a déjà un calque reçoit un masque vide, pour ne pas perdre le calque et son dossier à
  chaque annulation. L'envoi normal supprime ceux des texture sets sans peinture, sauf si plus rien n'est peint du tout.

## Matériau Paintover et Roughness depuis la Base Color

Sans Krita, ni session, ni numpy (`generators.py`). Painter calcule tout avec deux fichiers Substance, réglés dans *Properties* :
- `paintover.sbsar` : fill layer en mode matériau, posé sous tous les calques du plugin (`below_all_plugin_layers()`). Painter branche lui-même les maps bakées. Un nouveau
  calque à chaque clic ;
- `basecolor_to_roughness.sbsar` : filtre dans un paint layer vide, en `Passthrough` sur Base Color **et** Roughness (sinon il ne voit que
  ce calque), actif sur la seule Roughness. Vérifié sur 12.2 : il reçoit la Base Color en sRGB et ne change aucun autre canal. Un seul par
  pile, retrouvé par la clé `generated_roughness`.

Le filtre ne voit que les calques du dessous : `_new_group_position()` crée donc sous lui les dossiers de peinture Base Color, sauf si un
calque de l'utilisateur est au-dessus du filtre. Réimporter un `.sbsar` identique n'ajoute rien au projet.

## Normal depuis la Base Color

Sans Krita ni session. `normal_from_color.start()` :
1. exporte la Base Color, l'AO, la Curvature, la World Space Normal et la normal bakées dans un dossier temporaire (4K au plus) ;
2. ouvre `NormalDialog`, qui laisse Painter utilisable. L'aperçu est calculé en 1K dans un thread, un calcul à la fois, et posé sur la
   normal bakée. `ModelPreview` le montre aussi dans le calque (ressources de session) et remet l'ancien contenu si on annule. Un projet
   enregistré pendant le réglage contient l'aperçu : Painter est déjà verrouillé à `ProjectAboutToSave`. Au zoom, la partie visible
   est recalculée en 2K ou en pleine résolution, avec une marge (`reach()`) pour un résultat identique au calque final ;
3. recalcule en pleine taille dans un thread (environ 3 s en 4K) et écrit un PNG 16 bits ;
4. met à jour le fill layer du texture set, en `NormalMapDetail`. À la création, il va sous les dossiers de Krita en haut de la pile
   (`below_plugin_layers()`), pour que la peinture reste au-dessus.

Calcul (`normal_map.py`) : clarté de la Base Color, moins ce qu'une régression linéaire explique par les maps bakées (ombrage peint), moins sa
version floue (grandes formes), sans les écarts sous un seuil (« Ignorer le bruit »), adoucie, plus le relief de la Curvature et de l'AO. Les distances sont ramenées à une texture de 1024 pixels :
le relief est le même à toutes les résolutions.

## Appliquer un miroir

`mirror.start()` reprend le dernier envoi d'une session vue 3D (`storage.last_view_sent`) et passe par `run_send()` et `_project()`, avec
`session["mirror"]` (jamais écrit dans `session.json`) :
1. `reproject.symmetry_plane()` cherche le plan : part de la surface qui retombe sur le modèle une fois retournée, puis position exacte
   d'après les sommets qui ont un jumeau. Le centre du modèle ne suffit pas : une pièce d'un seul côté le décale (0,64 unité sur le fusil de test,
   épais de 5,7). Si plusieurs axes conviennent, celui de la caméra ;
2. `reproject.mirrored()` retourne le mesh en gardant ses UV, et la même peinture est projetée dessus avec la même caméra ;
3. `reproject.without_painted()` retire ce que la peinture d'origine couvre déjà, pour ne pas épaissir les traits transparents.

Les calques vont dans un dossier à part, sous celui de la session. Un envoi suivant de Krita ne les change pas.

Dossier de l'utilisateur (`mirror.folders()`, `start_folder()`) : les paint over visibles qu'il contient sont traités l'un après l'autre.
`_add_group()` crée leurs dossiers dans un seul dossier « <nom> - mirror », sous le dossier entier : un miroir ne cache ainsi aucune
peinture d'origine. L'API ne sait pas déplacer un calque : un miroir fait seul auparavant reste où il est.

## Reprendre un document et fermer Krita

- `existing_document()` (Painter) part des calques enregistrés dans les métadonnées du projet : la clé d'un calque UV est
  l'identifiant de sa session. Si le document n'a jamais été enregistré dans Krita (date du .ora égale à
  `ora_time`) ou est en retard sur Painter, `recover_document()` le reconstruit : image de départ de la session, et
  dernier envoi (`krita_return_*` ou `krita_live_*`) dans un calque « Peinture retrouvée ».
  En vue 3D, `documents()` propose les 5 plus récents. `view_paintover.recover_document()` refait le document à partir de
  `capture.png`, `mesh.obj` et la caméra, avec un calque par image du dernier envoi (`storage.last_view_sent`).
  Une session créée avant `capture.png` se rouvre, mais ne peut pas être reconstruite.
  `reopen_document()` réécrit `port` et `project_uuid`, qui peuvent changer quand Painter redémarre.
- `krita_open.txt` : le plugin Krita garde ce fichier ouvert tant que le document l'est. Painter sait donc s'il peut le
  rouvrir (suppression refusée par Windows = ouvert) et y lit la fenêtre de Krita.
- `unsaved_send.txt` : sa date est celle du dernier envoi d'une peinture pas enregistrée. Plus récente que le document,
  Painter avertit avant de le rouvrir.
- `_CloseWatcher` (Krita) reçoit la fermeture avant Krita : `_finish_previews()` enregistre le document si Live et `save_on_close` sont
  cochés, et envoie la pleine résolution si Painter n'a qu'un aperçu. Sans Live, Krita pose sa question habituelle.

## Nettoyage

`cleanup.py` (fenêtre) et `storage.work_files()` (choix des fichiers). Jamais touchés : les sessions ouvertes dans Krita ou
utilisées depuis moins de 10 minutes, le dernier envoi s'il n'est pas dans le document enregistré (il sert à
`recover_document()`), l'image de départ (même usage), et une copie `.ora~` dont le `.ora` est illisible. Les documents vont à la Corbeille, sauf ceux liés à un calque du projet ouvert ;
ceux où rien n'a été peint (`is_unused()`) y vont avec les fichiers de travail.

## Panneau « Vue Painter » (Krita)

Caché à chaque démarrage de Krita, même s'il était ouvert à la fermeture (`_wanted`) : il s'ouvre avec le bouton ou le
menu des panneaux de Krita.

`view_docker.py` montre la vue 3D de Painter, dans les deux modes. Tant que le panneau est visible, un thread :
1. demande à Painter où se trouve la vue (`locate_view`), toutes les 3 s ;
2. photographie la fenêtre de Painter environ 6 fois par seconde (`window_capture.py`, `PrintWindow`), réduite à la
   taille du panneau, et ne transmet l'image que si elle a changé.

L'image est rognée aux proportions du panneau. Les gestes de souris sont cumulés puis envoyés par le même thread
(`move_view`) ; Painter calcule la nouvelle caméra dans `orbit.py`.

Vérifié sur Painter 12.2 (Vulkan) : la vue continue de se redessiner quand Krita recouvre tout Painter. Une fenêtre
réduite n'est pas dessinée.

Painter dessine son pinceau sous la souris même quand il est caché. `brush_cursor.py` sélectionne donc le calque de
Krita (un calque de remplissage n'a pas de pinceau) tant que Painter n'est pas au premier plan, puis remet la sélection
d'origine. Avant le premier envoi, ce calque n'existe pas encore et le pinceau reste visible.

## Session

Dossier : `%LOCALAPPDATA%\KritaBridge\sessions\<AAAAMMJJ-HHMMSS-hex6>\`. Jusqu'à la 0.2.0, c'était `%TEMP%\KritaBridge\sessions` :
`storage.py` déplace ces sessions au démarrage de Painter, sauf celles ouvertes dans Krita, qui restent utilisables là.

| Fichier | Créé par | Contenu |
|---|---|---|
| `session.json` | Painter | voir ci-dessous |
| `uv_paintover_<ts>.ora` / `view_paintover.ora` (ou `view_paintover_Roughness.ora`) | Painter | document ouvert dans Krita |
| `basecolor.png`, `roughness.png` ou `normal.png` (OpenGL) | Painter (UV) | canal exporté |
| `base_<ts>.png` | Painter (vue 3D) | canal peint au moment de la capture : Base Color (2K au plus) pour les calques « match Krita », Roughness (4K au plus) pour la montrer sur le modèle |
| `capture.png` | Painter (vue 3D) | image de départ, pour reconstruire le document |
| `mesh.obj` | Painter (vue 3D) | copie du mesh au moment de la capture |
| `krita_return_<ms>.png` | Krita | UV : couleur pleine vue dans Krita (guide masqué) ; vue 3D : calques hors références (RGBA) |
| `krita_return_<ms>_<n>.png`, `krita_return_<ms>_mask_<n>.png` (et `krita_live_...`) | Krita | UV : calques ayant un mode de fusion |
| `krita_return_<ms>_1_fix_<mode>.png`, `..._fix_white.png` (et `krita_live_...`) | Painter | calques « match Krita » et leur masque |
| `krita_return_<ms>_<n>.png` | Krita | vue 3D : images suivantes quand des calques ont un mode de fusion |
| `krita_return_<ms>_mask.png` | Krita | UV : masque (alpha de la peinture, ou blanc là où l'utilisateur a peint) |
| `krita_live_<ms>.png`, `krita_live_<ms>_mask.png` | Krita | aperçus du mode Live (les 20 derniers) |
| `krita_return_<ms>.json`, `krita_live_<ms>.json` | Krita | vue 3D : liste des images de l'envoi, avec leur mode et leur nom |
| `live_timings.csv` | Krita | Live : horodatage, taille, lecture (Krita bloqué), calcul et écriture, réponse de Painter (ms) |
| `return_color_*.png`, `return_mask_*.png` | Painter | images importées comme ressources (en vue 3D : la peinture reprojetée en UV ; en UV : copie de l'image de Krita si la taille convient) |
| `projected_live_<ms>_*.png` | Painter (vue 3D) | aperçus Live projetés (les 20 derniers) |
| `projected_<ts>_fix_<mode>.png`, `..._fix_white.png` | Painter (vue 3D) | calques « match Krita » et leur masque |

`session.json` commun : `version` (1), `mode` (`"uv"` \| `"view"`), `session_id`, `token` (32 hex), `port`,
`paint_group` (`"PaintOver"`, informatif), `project_uuid`, `reference_layers` (noms des calques à ne pas envoyer,
sauf dans le groupe `PaintOver`, dont tout le contenu visible est envoyé ;
en UV, l'ordre compte : le guide, puis l'image de départ).

- UV : `texture_set`, `stack`, `channel` (`"BaseColor"` \| `"Roughness"` \| `"Normal"`, `BaseColor` si absent), `width`, `height` (taille du document Krita).
- Vue 3D : `channel` (comme en UV, sauf `"Normal"`), `camera` (position, rotation, field_of_view, focal_length, sensor_mm, orthographic_height, perspective,
  width, height, euler_order, fov_axis, zbuffer_size, document_scale, orthographic_scale), `alignment` (scale, offset,
  mismatch, radius ; réutilisé au retour), `targets` (`[{texture_set, stack, materials, width, height}]`),
  `viewport_widget`.

Krita retrouve la session grâce au `session.json` placé à côté du document ouvert. Il faut donc enregistrer
dans ce même dossier (Ctrl+S, pas « Enregistrer sous » ailleurs).

Le .ora ne garde ni les masques ni certains calques (`NOT_KEPT_IN_ORA` dans `docker.py`). `_offer_kra()` propose alors un
`.kra` dans le même dossier, après un enregistrement ou à la fermeture ; la fermeture avec Live le fait sans
question, sauf pour les calques déjà refusés. Le `.ora` reste, et `latest_document()` rouvre le plus récent des deux.

## Persistance côté Painter

- Métadonnées du projet, contexte `krita_bridge`, clé `removed` : `{clé de calque sans "#n": [{ids, name, blend, settings}]}`, réglages des
  calques retirés, redonnés s'ils reviennent.
- Métadonnées du projet, contexte `krita_bridge`, clé `layers` (avec aussi `ids` et `name` du calque Krita) : `{clé: {layer: uid, mask_fill: uid, blend: mode,
  digest, images}}`. `digest` et `images` (absents après un aperçu Live) évitent de réimporter un envoi identique au précédent.
  La clé vaut `session_id` en mode UV, `session_id/texture_set` en vue 3D (`#1`, `#2`... pour les images suivantes), `session_id~mirror/texture_set` pour son miroir.
  Un nouvel envoi de la même session met donc à jour les mêmes calques. Un calque supprimé est recréé.
- Même contexte, clé `groups` : `{clé: uid}`, dossier Painter de chaque session (clé : celle du calque, sans `#n`). Créé par
  `_group_position()` au premier envoi, en `Passthrough` (nom réel dans 12.2, la doc écrit `PassThrough`) : en Normal, le
  réglage par défaut, les modes de fusion n'agiraient pas sur les calques sous le dossier. Une session qui a déjà des
  calques hors dossier n'en reçoit pas. L'API ne permet pas de choisir la couleur d'un calque.
- Même contexte, clé `mirror_folders` : `{uid du dossier de l'utilisateur: uid du dossier de ses miroirs}`.
- Même contexte, clé `generated_normals` : `{uid: uid}` (la clé était `texture set/stack` dans les premières versions), calque « Normal from Base Color ».
- Même contexte, clé `generated_roughness` : `{uid: uid}`, calque « Roughness from Base Color ».
- Même contexte, clé `generated_normals_settings` : `{uid du calque: réglages}`, relus quand on reclique sur le bouton. Jusqu'à la 0.5.0, `baked` réglait à la fois `edges` et `cavities` : il est encore lu.
- Même contexte, clé `sends` : envois importés depuis le dernier rappel sur la taille du projet (`size_hint()`). L'API de
  Painter ne permet pas de supprimer les anciennes images.
- QSettings `KritaBridge/SubstancePainter` (registre `HKCU\Software\KritaBridge\SubstancePainter`) :
  - réglages du panneau : `krita_path`, `uv_channel`, `uv_resolution`, `view_scale`, `capture_resolution`, `projection_limit`,
    `settings_open` (section Réglages dépliée) ;
  - fenêtre « Normal depuis la Base Color » : `normal_strength`, `normal_detail`, `normal_noise`,
    `normal_softness`, `normal_edges`, `normal_cavities`, `normal_invert`, `normal_unshade`, `normal_live`, `normal_window` (taille) ;
  - mise à jour : `latest_version` (dernière release connue), `update_checked` (heure de la dernière vérification) ;
  - sans interface : `projection_scale` (2 par défaut), `euler_order`, `fov_axis`.
- Côté Krita (kritarc, groupe `krita_bridge`) : `auto_send`, `docker_shown`, `live_size`, `save_on_close`.
