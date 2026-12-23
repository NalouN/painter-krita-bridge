# Krita Bridge (painter-krita-bridge)

Paint over entre Substance 3D Painter 12.2 et Krita 5.3 : un mode UV (stable) et un mode vue 3D avec
reprojection (expérimental). Licence MIT, open source, déjà public sur GitHub. README.md (anglais) et README.fr.md =
pages de présentation, à garder synchronisées et lisibles par un artiste qui ne code pas.

## Où trouver quoi
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) : rôle de chaque fichier, déroulé des deux modes, contenu des
  sessions et de `session.json`, persistance (métadonnées projet, QSettings).
- [docs/PROTOCOL.md](docs/PROTOCOL.md) : messages TCP Krita → Painter et contrôles de sécurité.
- [docs/CAMERA_CALIBRATION.md](docs/CAMERA_CALIBRATION.md) : conventions caméra de la vue 3D (ordre d'Euler et
  vue orthographique vérifiés sur 12.2, axe du FOV à confirmer) et comment les tester.
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) : chaque message d'erreur → cause → solution.
- [docs/TESTING.md](docs/TESTING.md) : tests automatiques + checklist manuelle dans Painter/Krita.
- [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md).

## Structure
- `painter_plugin/krita_bridge/` : plugin Painter (PySide6, `substance_painter`). `__init__.py` (panneau,
  routage), `bridge_server.py` (TCP), `uv_paintover.py` (mode UV + code partagé : sessions, contrôles des
  messages, `apply_texture`), `view_paintover.py` (mode vue 3D). Modules purs : `obj_uv.py`, `ora.py`, `blend_modes.py`,
  `storage.py`, `texts.py`, `version.py`, `orbit.py` (caméra), `reproject.py` (numpy). `background.py` : préparation des images dans un thread (sans l'API Painter). `cleanup.py` : fenêtre « Nettoyer ». `updates.py` : recherche d'une nouvelle release GitHub.
- `krita_plugin/krita_bridge/` : docker Krita (PyQt5, `krita`) qui renvoie tous les calques visibles sauf les
  références (`reference_layers` de `session.json`, ignorées dans le groupe `PaintOver` : `references.py`, module pur). `live_area.py`, `fast_png.py` : modules purs du mode Live (`LiveSender`).
  `view_docker.py` + `window_capture.py` : panneau « Vue Painter » (image de la vue 3D).
- `Install.bat` / `Uninstall.bat` : lancent `install.ps1` (activation dans les deux logiciels, numpy dans `_vendor/`,
  chemin de Krita). `install.ps1` reste en ASCII ; messages anglais/français via `T`.
- `install.ps1` : en clone git (ou `-Link`), jonctions vers les dossiers de plugins, et redémarrer les logiciels
  suffit après modification ; depuis un zip (ou `-Copy`), copie avec un marqueur `.installed_by_krita_bridge`.
- Sessions : `%LOCALAPPDATA%\KritaBridge\sessions\<id>\` (`storage.py`) ; logs : `%LOCALAPPDATA%\Adobe\Adobe Substance 3D Painter\log.txt`
  et `%LOCALAPPDATA%\krita.log`.

## Outils de dev (Python système, numpy + Pillow)
- `python -m unittest discover -s tests -v` : tests des modules purs.
- `python tools/bridge_doctor.py` : installation, serveur Painter (ping), logs filtrés, sessions UV et vue 3D
  (`--logs N`, `--clean-older JOURS`).
- `python tools/fake_krita.py ping|send` : simule le retour Krita vers Painter (mire, `--image`, `--bad-token`,
  `--session`). Attention : `send` modifie le projet Painter ouvert.
- `python tools/fake_krita.py live --count 10` : mesure le mode Live côté Painter (modifie aussi le projet ouvert).
- `python tools/inspect_ora.py [fichier.ora] [--extract DOSSIER]` : valide un .ora (y compris réenregistré par
  Krita, calques rognés avec décalage x/y) et liste ses calques.
- `python tools/reproject_preview.py --session <id> --out test.png [--paint capture.png] [--euler-order ZYX]
  [--fov-axis horizontal]` : rejoue une projection vue 3D hors Painter, avec un contrôle de silhouettes.
  Aussi utilisable avec `--obj --camera --paint`.
- Tester le plugin Painter sans l'ouvrir : `resources\pythonsdk\python.exe` de Painter contient PySide6. Il faut
  `os.add_dll_directory(<dossier de Painter>)`, `QT_PLUGIN_PATH=<dossier de Painter>\PlugIns`,
  `QT_QPA_PLATFORM=offscreen` et un faux module `substance_painter` (MagicMock).
- `python tools/render_panels.py` : redessine `docs/images/panel-*.png` (README) avec les vrais widgets des deux
  plugins, sans ouvrir les logiciels. À relancer après un changement des panneaux ou de version.
- `python tools/make_release.py <version>` : zip distribuable dans `dist/` (plugins, installeur, numpy, README,
  LICENSE, CHANGELOG, docs ; sans tools/tests). Télécharge numpy dans `vendor/` la première fois.

## Agents
- `dcc-api-researcher` : vérifier une API Painter/Krita dans la doc officielle avant de l'utiliser.
- `bridge-reviewer` : relire une modification (Qt, thread, protocole, sécurité, pixels) et lancer tests + doctor.

## Règles
- Ne pas mélanger PySide6 (Painter, enums qualifiés) et PyQt5 (Krita). Les modules purs n'importent aucun des deux.
- GitHub principalement en anglais : README.md, CONTRIBUTING.md, CHANGELOG.md, description, releases. `docs/`
  en français, sauf TROUBLESHOOTING.md (+ `.fr.md`). Interface : `tr("English")` + français dans le `texts.py` de
  chaque plugin (Windows en français = français) ; logs en anglais, préfixés `[Krita Bridge]` ; erreurs prévisibles = `BridgeError`
  avec un message compréhensible par un artiste.
- Toute nouvelle erreur visible par l'utilisateur va dans docs/TROUBLESHOOTING.md et TROUBLESHOOTING.fr.md.
- Tout changement de protocole ou de `session.json` met à jour docs/PROTOCOL.md et docs/ARCHITECTURE.md.
- Tout changement visible par l'utilisateur ajoute une ligne à CHANGELOG.md (section « Unreleased »).
- Nouvelle logique testable hors logiciel : la mettre dans un module pur et ajouter un test dans `tests/`.
- Release : changer `VERSION` dans `painter_plugin/krita_bridge/version.py`, `make_release.py <version>`, puis `gh release create v<version>` avec le zip renommé `krita-bridge.zip`
  (les README pointent vers `releases/latest/download/krita-bridge.zip`) ; déplacer « Unreleased » dans le CHANGELOG.
- Diffusion : dépôt GitHub public `NalouN/painter-krita-bridge` + le même zip sur Gumroad à prix libre
  (https://naloun.gumroad.com/). Auteur : Jeremy Roman (Nosense Studio), licence MIT.
- Ne rien publier (git push, release, dépôt) sans le feu vert explicite de l'utilisateur.
