# Krita Bridge — Substance 3D Painter ⇄ Krita

[English](README.md) · **Français**

**Peins dans Krita, retrouve ton paint over dans Substance 3D Painter avec Ctrl+S.**

Krita Bridge est un plugin gratuit et open source qui relie Substance 3D Painter et Krita pour le *paint over*.
Tu envoies ta texture (ou ta vue 3D) dans Krita, tu peins avec tes brosses habituelles, et Painter récupère le
résultat sous forme de calque éditable. Plus besoin d'exporter, de réimporter et de recaler les textures à la main.

| Mode | Ce que ça fait | État |
|---|---|---|
| **UV Paint Over** | Ouvre la Base Color et le wireframe UV dans Krita ; le retour devient un fill layer masqué | ✅ Fonctionne (Base Color, sans UDIM) |
| **3D View Paint Over** | Capture la vue 3D, tu peins dessus, le plugin projette sur les UV de chaque texture set | 🧪 Expérimental |

## Installation

Il faut Windows 10/11, Substance 3D Painter **12.2** et Krita **5.3**. Les autres versions n'ont pas été testées.

1. **[Télécharge le zip](https://github.com/NalouN/painter-krita-bridge/archive/refs/heads/main.zip)** et
   décompresse-le (clic droit > *Extraire tout*).
2. Ferme Painter et Krita.
3. Double-clique sur **`Install.bat`**.

C'est tout. Ouvre un projet dans Painter : le panneau *Krita Bridge* est là. S'il est caché, passe par
*Window > Views > Krita Bridge*.

L'interface est en français si Windows est en français, sinon en anglais.

L'installeur active le plugin dans les deux logiciels, trouve Krita et ajoute numpy, nécessaire à la vue 3D (il peut
télécharger environ 13 Mo). Tu peux ensuite supprimer le dossier décompressé.

- **Windows affiche un avertissement bleu ?** Le fichier n'est pas signé. Clique sur *Informations complémentaires >
  Exécuter quand même*. Le script est lisible : [install.ps1](install.ps1).
- **Mettre à jour :** télécharge la nouvelle version et relance `Install.bat`.
- **Désinstaller :** double-clique sur `Uninstall.bat`. Tes projets Painter ne sont pas modifiés.

## Utilisation

### UV Paint Over

1. Dans Painter, sélectionne le texture set, puis clique sur **UV Paint Over → Krita**.
2. Krita s'ouvre avec un calque `Paint 1` prêt à peindre. Ajoute autant de calques que tu veux : **tous les calques
   visibles sont envoyés**, sauf les références (`UV Guide` et `Base Color (Painter)`).
3. Fais **Ctrl+S**, ou clique sur **Envoyer vers Painter** dans le panneau de Krita.
4. Un fill layer **Krita Paint Over** apparaît en haut de la pile dans Painter. Chaque envoi le met à jour.

### 3D View Paint Over

1. Dans Painter, passe en **vue 3D seule** (pas de split 2D/3D), cadre ton modèle, puis clique sur
   **3D View Paint Over → Krita**. Les petits texture sets passent quelques secondes en 4K pour une capture plus
   nette, puis reviennent à leur résolution d'origine.
2. Dans Krita, vérifie que le contour rose du calque `Contrôle alignement` tombe pile sur ton modèle. Sinon, voir la
   [calibration de la caméra](docs/CAMERA_CALIBRATION.md).
3. Peins, puis fais **Ctrl+S**. Painter crée un calque **Krita View Paint Over** sur chaque texture set peint. Les
   zones cachées et les faces de dos ne reçoivent rien, et les angles rasants sont atténués.

Tu peux bouger la caméra de Painter après la capture : la caméra d'origine est enregistrée avec la session.

### Modes de fusion

- **UV :** Painter reçoit ce que tu vois dans Krita, limité aux zones peintes.
- **Vue 3D :** chaque calque ayant un mode de fusion (Color, Multiply...) devient un fill layer séparé dans Painter,
  avec le mode équivalent, appliqué sur ta vraie Base Color. Le rendu peut différer un peu de Krita, et chaque calque
  de ce type rallonge l'envoi.

## Limites actuelles

- Base Color uniquement, pas d'UDIM.
- Le document Krita doit rester en RGBA 8 bits.
- Windows uniquement.
- Les sessions sont dans `%TEMP%\KritaBridge` : copie le fichier `.ora` ailleurs si tu veux le conserver.

Pistes pour la suite : autres canaux (roughness, normal...), UDIM, macOS et Linux.

## Comment ça marche

Painter exporte la texture (ou capture la vue 3D), prépare un fichier OpenRaster multi-calques et l'ouvre dans Krita.
À chaque enregistrement, le plugin Krita renvoie tes calques par une connexion locale (127.0.0.1, protégée par un
jeton de session). Tes images restent sur ton ordinateur : aucun service en ligne.

## Aide et documentation

Un problème ? Commence par le [dépannage](docs/TROUBLESHOOTING.fr.md), ou ouvre une
[issue](https://github.com/NalouN/painter-krita-bridge/issues) en français ou en anglais.

Aussi : [calibration caméra](docs/CAMERA_CALIBRATION.md), [architecture](docs/ARCHITECTURE.md),
[protocole](docs/PROTOCOL.md), [tests](docs/TESTING.md), et en anglais [contribuer](CONTRIBUTING.md) et
[changelog](CHANGELOG.md).

## Auteur et licence

Créé par **Jeremy Roman**, artiste 3D chez **Nosense Studio** : [naloun.com](https://www.naloun.com/) ·
[Gumroad](https://naloun.gumroad.com/)

[MIT](LICENSE) © Jeremy Roman. Gratuit, y compris pour un usage commercial.

Projet indépendant et non officiel, sans lien avec Adobe ni avec la fondation Krita. Substance 3D Painter est une
marque d'Adobe. Krita est une marque de la Stichting Krita Foundation.
