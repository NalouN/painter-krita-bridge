# Krita Bridge — Substance 3D Painter ⇄ Krita

**Peins dans Krita, retrouve ton paint over dans Substance 3D Painter, en un clic.**

Krita Bridge est un plugin gratuit et open source qui relie Substance 3D Painter et Krita pour le *paint over* :
tu envoies ta texture (ou ta vue 3D) dans Krita, tu peins avec tes brosses habituelles, et Painter récupère
automatiquement le résultat sous forme de calque éditable. Plus besoin d'exporter, de réimporter et de recaler
les textures à la main.

> *English summary — A free, open-source bridge between Substance 3D Painter and Krita for paint-overs.
> Send your Base Color (with UV wireframe) or a capture of the 3D viewport to Krita, paint, hit Ctrl+S, and the
> result comes back into Painter as a masked fill layer. The 3D mode reprojects the paint-over onto the UVs of
> every visible texture set. The UI and docs are in French for now.*

<!-- Ajouter ici une capture ou un GIF : Painter à gauche, Krita à droite, puis le calque qui apparaît. -->

| Mode | Ce que ça fait | État |
|---|---|---|
| **UV Paint Over** | Ouvre la Base Color + le wireframe UV dans Krita ; le retour devient un fill layer masqué | ✅ v1 (Base Color, sans UDIM) |
| **3D View Paint Over** | Capture la vue 3D, tu peins dessus, le plugin reprojette sur les UV de chaque texture set | 🧪 expérimental (nécessite numpy) |

## Pour qui ?

Les artistes texture et les concept artists qui préfèrent les brosses, les outils de dessin ou la tablette de
Krita pour les retouches, les détails peints à la main, les annotations ou les corrections de couleur, sans
quitter le flux de travail Painter.

## Comment ça marche

```
 Substance 3D Painter                                   Krita
 ┌───────────────────────┐   1. texture/vue + calques   ┌──────────────────────┐
 │ panneau Krita Bridge  │ ───────────────────────────► │ document .ora prêt   │
 │                       │                              │ à peindre            │
 │ fill layer + masque   │ ◄─────────────────────────── │ docker Krita Bridge  │
 └───────────────────────┘   2. Ctrl+S = renvoi auto    └──────────────────────┘
```

- **Aller** : Painter exporte la texture (ou capture la vue 3D), prépare un fichier OpenRaster multi-calques et
  lance Krita dessus.
- **Retour** : à chaque enregistrement, le docker Krita envoie le groupe `PaintOver` à Painter par une
  connexion locale (127.0.0.1, protégée par un jeton de session). Painter crée ou met à jour un fill layer
  Base Color dont le masque vient de l'alpha.
- Tout reste sur ta machine : aucun service en ligne.

## Prérequis

- Windows 10/11
- Substance 3D Painter **12.2** (d'autres versions 12.x devraient fonctionner, mais n'ont pas été testées)
- Krita **5.3**
- Pour la vue 3D : numpy installé pour le Python de Painter (voir plus bas)

## Téléchargement

- **[Gumroad](https://naloun.gumroad.com/)** : le zip prêt à installer, à prix libre (0 € accepté). Un don aide à
  faire avancer le projet.
- **[GitHub Releases](https://github.com/NalouN/painter-krita-bridge/releases)** : le même zip, gratuit.
- Ou le code source directement : `git clone https://github.com/NalouN/painter-krita-bridge`

## Installation

1. Décompresse le zip, puis lance dans PowerShell depuis le dossier décompressé :

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

   Les plugins sont copiés dans les dossiers de Painter et de Krita : tu peux ensuite supprimer le dossier
   décompressé. Pour mettre à jour, décompresse la nouvelle version et relance le script.

   *Depuis un clone git, le script crée des liens au lieu de copier : un `git pull` suffit alors à mettre à jour.*

2. **Painter** : menu *Python* → cocher `krita_bridge`. Le panneau *Krita Bridge* apparaît (sinon *Window > Views*).
   Vérifie le chemin de `krita.exe` dans le panneau.
3. **Krita** : *Settings > Configure Krita > Python Plugin Manager* → cocher *Krita Bridge*, redémarrer Krita,
   puis *Settings > Dockers > Krita Bridge*.

### numpy (requis pour la vue 3D)

Painter n'embarque pas numpy. Installe-le dans le dossier de modules Python de Painter :

```powershell
python -m pip install numpy --target "$env:USERPROFILE\Documents\Adobe\Adobe Substance 3D Painter\python\modules" --only-binary=:all: --python-version 3.13 --platform win_amd64 --implementation cp
```

## Utilisation

### UV Paint Over

1. Dans Painter, sélectionne le texture set, puis clique **UV Paint Over → Krita**.
2. Krita s'ouvre sur un `.ora` contenant :
   - `PaintOver` (groupe) › `Paint 1` : un calque prêt à peindre. Tu peux ajouter autant de calques que tu veux,
     dans le groupe ou ailleurs : **tous les calques visibles sont envoyés**, sauf les calques de référence ;
   - `UV Guide` : le wireframe UV ;
   - `Base Color (Painter)` : la texture actuelle.
3. Clique **Envoyer vers Painter** dans le docker, ou fais simplement **Ctrl+S** si l'envoi auto est coché.
4. Painter crée en haut de la pile un fill layer **Krita Paint Over** (Base Color + masque issu de l'alpha).
   Chaque nouvel envoi de la même session met à jour ce calque.

### 3D View Paint Over

1. Dans Painter, passe en **vue 3D seule** (pas de split 2D/3D), cadre ton modèle, puis clique
   **3D View Paint Over → Krita**.
   Avec le réglage « Texture pendant la capture » (4K par défaut), les texture sets plus petits passent
   quelques secondes en 4K le temps de la capture, puis reviennent à leur résolution d'origine.
2. Krita s'ouvre avec :
   - `PaintOver` › `Paint 1` : un calque prêt à peindre (tous tes calques visibles sont envoyés, sauf les références) ;
   - `Contrôle alignement` : la silhouette du mesh calculée par le plugin (en rose). Elle doit tomber pile sur le
     modèle de la capture, sinon la projection sera décalée (voir [calibration](docs/CAMERA_CALIBRATION.md)) ;
   - `Vue 3D (Painter)` : la capture du viewport.
3. Envoie (bouton ou Ctrl+S). Painter projette sur chaque texture set visible et crée un fill layer
   **Krita View Paint Over** par texture set. Les zones cachées et les faces de dos ne reçoivent rien, et les
   angles rasants (75° à 85°) sont atténués.

> Bouger la caméra de Painter entre la capture et l'envoi ne pose pas de problème, car la caméra est enregistrée
> dans la session. La garder fixe rend simplement le résultat plus facile à vérifier.

## Limites actuelles

- Base Color uniquement, pas d'UDIM.
- Vue 3D : les conventions de la caméra (ordre des rotations, axe du FOV) restent à valider avec le calque de contrôle.
- Le document Krita doit rester en RGBA 8 bits.
- Modes de fusion (Color, Multiply...) : en **UV**, Painter reçoit ce que tu vois dans Krita (Base Color
  comprise), limité à la zone où tes calques ont des pixels ; le groupe `PaintOver` s'ouvre en pass-through.
  En **vue 3D**, chaque calque ayant un mode de fusion devient un fill layer Painter séparé avec le mode
  équivalent, appliqué sur ta vraie Base Color (la capture, qui contient l'éclairage, n'est pas envoyée). Le
  rendu peut différer un peu de Krita, et chaque calque de ce type ajoute un temps de projection. Un calque de remplissage couvre toute la texture.
- Windows uniquement pour l'instant.
- Les sessions sont stockées dans `%TEMP%\KritaBridge` : garde une copie du `.ora` si tu veux le conserver.

Pistes pour la suite : autres canaux (roughness, normal…), UDIM, macOS et Linux.

## Documentation

| Document | Contenu |
|---|---|
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Messages d'erreur et solutions |
| [docs/CAMERA_CALIBRATION.md](docs/CAMERA_CALIBRATION.md) | Vérifier et régler l'alignement de la vue 3D |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Fonctionnement interne, sessions, fichiers |
| [docs/PROTOCOL.md](docs/PROTOCOL.md) | Protocole Krita → Painter |
| [docs/TESTING.md](docs/TESTING.md) | Tests automatiques et checklist manuelle |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contribuer au projet |
| [CHANGELOG.md](CHANGELOG.md) | Historique des versions |

## Développement

Outils utilisables sans Painter ni Krita (Python 3 + numpy + Pillow) :

```powershell
python -m unittest discover -s tests -v   # tests des modules purs
python tools/bridge_doctor.py             # installation, serveur Painter, logs, sessions
python tools/fake_krita.py send           # simule un retour Krita vers Painter
python tools/inspect_ora.py               # vérifie le .ora de la dernière session
python tools/reproject_preview.py --session <id> --out test.png   # rejoue une projection 3D
python tools/make_release.py 0.1.0        # construit le zip à distribuer (dist/)
```

## Projets proches

- [painter-plugin-KRITA-tools](https://github.com/Happyrobot33/painter-plugin-KRITA-tools) : export de Painter vers Krita (un .kra par canal), sans retour.
- [Blender Layer](https://github.com/Yuntokon/BlenderLayer) : la vue 3D de Blender dans Krita avec reprojection, l'équivalent côté Blender du paint over 3D.

## Auteur

Créé par **Jeremy Roman**, artiste 3D chez **Nosense Studio**.

- Site : [naloun.com](https://www.naloun.com/)
- Gumroad : [naloun.gumroad.com](https://naloun.gumroad.com/)

Le projet t'est utile ? Le meilleur soutien est un don sur Gumroad, une étoile sur GitHub, ou un retour (bug,
idée, test sur ta version de Painter ou de Krita) dans les *Issues*.

## Licence

[MIT](LICENSE) © Jeremy Roman. Gratuit, y compris pour un usage commercial.

Projet indépendant et non officiel, sans lien avec Adobe ni avec la fondation Krita.
Substance 3D Painter est une marque d'Adobe. Krita est une marque de la Stichting Krita Foundation.
