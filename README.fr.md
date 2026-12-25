# Krita Bridge — Substance 3D Painter ⇄ Krita

[English](README.md) · **Français**

![Krita Bridge : ton modèle, tu peins par-dessus dans Krita, la peinture revient en calque dans Substance 3D Painter](docs/images/cover.fr.png)

**[⬇ Télécharger pour Windows](https://github.com/NalouN/painter-krita-bridge/releases/latest/download/krita-bridge.zip)** · [Gumroad (prix libre)](https://naloun.gumroad.com/l/kritabridge) · [Installation](#installation) ·
[Utilisation](#utilisation) · [Les panneaux](#les-panneaux) · [Dépannage](docs/TROUBLESHOOTING.fr.md)

**Peins dans Krita et vois chaque trait sur ton modèle dans Substance 3D Painter.**

Krita Bridge est un plugin gratuit et open source qui relie Substance 3D Painter et Krita pour le *paint over*.
Tu envoies ta texture (ou ta vue 3D) dans Krita, tu peins avec tes brosses habituelles, et Painter récupère le
résultat sous forme de calque éditable. Plus besoin d'exporter, de réimporter et de recaler les textures à la main.

- **Aperçu en direct** (expérimental). Coche **Live** et Painter se met à jour après chaque trait, sans
  enregistrer. Tu peux même afficher la vue 3D de Painter dans Krita.
- **Ou envoie quand tu es prêt.** Fais Ctrl+S dans Krita pour envoyer ta peinture en pleine résolution.
- **Tes brosses et tes calques Krita habituels.** Tous les calques visibles sont envoyés, sauf les références.
- **Non destructif.** Ta peinture arrive dans son propre fill layer avec un masque, mis à jour à chaque envoi.
- **Peins sur la texture ou sur le modèle.** Les modes de fusion comme Color ou Multiply sont pris en charge.
- **Installation en un clic, sans compte ni service en ligne.** Gratuit, y compris pour un usage commercial.

> **Besoin de sélectionner un objet dans Krita ?** Essaie [Object Select](https://github.com/NalouN/krita-object-select), du même auteur : trace
> une sélection grossière, et elle épouse l'objet en un clic.

![Démo du mode Live, avec des coups de pinceau simulés : un visage peint dans Krita apparaît trait par trait sur le modèle dans Substance 3D Painter](docs/images/demo.fr.gif)

| Mode | Ce que ça fait | État |
|---|---|---|
| **UV Paint Over** | Ouvre la Base Color ou la Roughness et le wireframe UV dans Krita ; le retour devient un fill layer masqué | ✅ Fonctionne (sans UDIM). La Roughness est nouvelle |
| **3D View Paint Over** | Capture la vue 3D, tu peins sa Base Color ou sa Roughness, le plugin projette sur les UV de chaque texture set | 🧪 Expérimental |

## Installation

Il faut Windows 10/11, Substance 3D Painter **12.2** et Krita **5.3** depuis [krita.org](https://krita.org/fr/download/).
Painter 11 peut marcher, mais n'a pas été testé. Painter 10 et plus anciens, Krita 6 et le Krita du Microsoft Store ne sont pas gérés.

1. **[Télécharge krita-bridge.zip](https://github.com/NalouN/painter-krita-bridge/releases/latest/download/krita-bridge.zip)** (environ 13 Mo)
   et décompresse-le (clic droit > *Extraire tout*).
2. Ferme Painter et Krita.
3. Double-clique sur **`Install.bat`**.

C'est tout. Ouvre un projet dans Painter : le panneau *Krita Bridge* est là. S'il est caché, passe par
*Window > Views > Krita Bridge*.

L'interface est en français si Windows est en français, sinon en anglais.

L'installeur active le plugin dans les deux logiciels, trouve Krita et ajoute numpy, nécessaire à la vue 3D. Tout est
dans le zip : pas besoin de connexion. Tu peux ensuite supprimer le dossier décompressé.

- **Windows affiche un avertissement bleu ?** Le fichier n'est pas signé. Clique sur *Informations complémentaires >
  Exécuter quand même*. Le script est lisible : [install.ps1](https://github.com/NalouN/painter-krita-bridge/blob/main/install.ps1).
- **Mettre à jour :** télécharge la [dernière version](https://github.com/NalouN/painter-krita-bridge/releases/latest) et relance `Install.bat`.
  Le panneau de Painter affiche ta version, et un **(!)** orange quand une nouvelle est disponible.
- **Désinstaller :** double-clique sur `Uninstall.bat`. Tes projets Painter ne sont pas modifiés.

## Utilisation

![Trois étapes : envoie depuis Painter, peins dans Krita, et ta peinture revient en fill layer avec un masque, avec Live ou Ctrl+S](docs/images/steps.fr.png)

### UV Paint Over

1. Dans Painter, sélectionne le texture set, choisis le **Canal** (Base Color ou Roughness), puis clique sur **UV Paint Over → Krita**.
2. Krita s'ouvre avec un calque `Paint 1` prêt à peindre. Ajoute autant de calques que tu veux : **tous les calques
   visibles sont envoyés**, sauf les références (`UV Guide` et `Base Color (Painter)` ou
   `Roughness (Painter)`). Dans le groupe `PaintOver`, tout ce qui est visible est envoyé, quel que soit son nom.
3. Coche **Live** dans le panneau de Krita pour voir chaque trait dans Painter pendant que tu peins (expérimental). Ou
   fais **Ctrl+S**, ou clique sur **Envoyer vers Painter**, quand tu es prêt.
4. Un fill layer **Krita Paint Over** apparaît en haut de la pile dans Painter. Chaque envoi le met à jour.

**Live (expérimental) :** Painter se met à jour après chaque trait, sans enregistrer. C'est un
aperçu en 1K ou 2K, et le guide UV est masqué pendant ce temps. En vue 3D, le premier trait prend une ou deux secondes de plus. Décoche **Live** ou fais
**Ctrl+S** pour envoyer la pleine résolution, toujours avant d'enregistrer et de fermer ton projet Painter. Fermer
Krita avec **Live** coché le fait pour toi : le document est envoyé, et enregistré sans question
(décoche *Sauvegarder automatiquement en quittant* pour que Krita demande). Si Krita
saccade après chaque trait, relance une session avec une *Résolution* UV plus petite dans les réglages de Painter (2K
ou 4K au lieu de 8K), ou choisis l'aperçu en 1K.

**Vue Painter (expérimental) :** clique sur **Afficher la vue de Painter** dans le panneau de Krita pour voir la vue 3D
de Painter en direct dans Krita. Painter peut rester caché derrière Krita, mais pas réduit dans la barre des tâches.
Glisse pour tourner le modèle, glisse avec le clic droit pour le déplacer, zoome à la molette et double-clique pour le
cadrer. La caméra bouge aussi dans Painter.

**Roughness :** peins en gris. Le noir est brillant, le blanc est mat, et toute couleur est convertie en gris. Chaque
canal ouvre son propre document Krita et revient dans son propre fill layer : tu peux garder les deux ouverts.

**Reprendre plus tard :** si le texture set a déjà un calque *Krita Paint Over*, **UV Paint Over → Krita** propose de
rouvrir son document Krita, avec tes calques. Si tu as fermé Krita sans enregistrer, il peut retrouver tes traits,
réunis dans un seul calque. **3D View Paint Over → Krita** fait pareil : il liste tes derniers documents vue 3D, ou en
commence un nouveau pour un autre angle. Les documents ne sont jamais supprimés tout seuls : pour libérer de la
place, clique sur **Nettoyer...** dans les réglages du panneau Painter.

**Masques, calques de filtre, de remplissage ou vectoriels :** le document s'ouvre en `.ora`, un format qui ne peut pas les
garder. Quand tu en utilises, le plugin propose d'enregistrer en `.kra` : accepte, et tout est gardé. Ctrl+S envoie
toujours ta peinture à Painter.

**Deuxième écran :** dans les réglages du panneau de Painter, coche **Détacher la vue 3D** et la vue 3D de
Painter s'ouvre dans sa propre fenêtre quand un document s'ouvre dans Krita. Pose-la sur ton autre écran.

### 3D View Paint Over

1. Dans Painter, cadre ton modèle dans la vue 3D, puis clique sur **3D View Paint Over → Krita**. Le split 2D/3D
   marche aussi, et si la vue 3D est cachée, Painter l'affiche tout seul. Les petits texture sets passent quelques secondes en 4K pour une capture plus
   nette, puis reviennent à leur résolution d'origine.
2. Dans le panneau de Krita, coche **Afficher le contrôle d'alignement** : le contour rose doit tomber pile sur ton
   modèle. Sinon, voir la
   [calibration de la caméra](docs/CAMERA_CALIBRATION.md).
3. Peins avec **Live** coché, ou fais **Ctrl+S** quand tu es prêt. Painter crée un calque **Krita View Paint Over** sur chaque texture set peint. Les
   zones cachées et les faces de dos ne reçoivent rien, et les angles rasants sont atténués.

Tu peux bouger la caméra de Painter après la capture : la caméra d'origine est enregistrée avec la session.

**Roughness sur le modèle :** choisis *Roughness* dans **Canal** avant de cliquer. Krita montre les valeurs de Roughness sur ton
modèle, sans éclairage, dans le calque `Roughness (Painter)` : tu peux y prélever tes gris. Masque-le pour voir la capture.

### Dossiers dans Painter

Chaque document Krita a son dossier dans Painter, par exemple *Krita 3D View (2026-12-23 13:47)*. Tu peux le renommer, le colorer
(clic droit), le déplacer ou le replier : les envois suivants y arrivent toujours. Laisse son mode de fusion sur *Passthrough*,
sinon les modes comme Color n'agissent plus sur les calques du dessous.

### Modes de fusion

Chaque calque ayant un mode de fusion (Color, Multiply...) devient un fill layer séparé dans Painter, avec le mode
équivalent, appliqué sur ta vraie texture : si tu changes les calques du dessous dans Painter, l'effet suit. Le rendu peut
différer un peu de Krita, et chaque calque de ce type rallonge l'envoi.

Painter et Krita ne mélangent pas les couleurs de la même façon. Un ou deux calques nommés *match Krita* sont
ajoutés au-dessus si besoin, pour retrouver le rendu de Krita. Ils se basent sur la texture que tu avais en ouvrant Krita :
masque-les si tu la changes beaucoup. En vue 3D, Krita mélange ta peinture à l'image éclairée, alors que Painter la mélange
à la texture : un écart peut rester.

**UV :** avec un calque de filtre, un style de calque, l'alpha hérité ou un mode que Painter n'a pas, Painter reçoit à la
place ce que tu vois dans Krita, limité aux zones peintes.

**Vue 3D :** ce n'est pas possible, car ce que tu vois contient l'éclairage de la capture. Un mode que Painter n'a pas est
appliqué en Normal. Un calque de filtre marche s'il n'a que des calques Normal en dessous ; sinon il est ignoré, et le *Live*
l'ignore toujours.

## Les panneaux

### Dans Painter

<img src="docs/images/panel-painter.fr.png" width="446" alt="Le panneau Krita Bridge dans Substance 3D Painter, avec des éléments numérotés">

| | Élément | À quoi ça sert |
|---|---|---|
| 1 | **Canal** | Le canal que tu peins, en UV et en vue 3D : Base Color ou Roughness |
| 2 | **UV Paint Over → Krita** | Ouvre dans Krita la texture du texture set sélectionné, avec ses UV (masqués au départ, voir 5) |
| 3 | **3D View Paint Over → Krita** | Capture la vue 3D et l'ouvre dans Krita |
| 4 | **Réglages** | Clique pour afficher ou masquer les réglages. Ceux par défaut conviennent à la plupart des projets |
| 5 | **Résolution** (UV) | Taille du document Krita. Choisis 2K ou 4K si Krita rame |
| 6 | **Échelle** (vue 3D) | Taille du document Krita par rapport au viewport. À 2x ou plus, tu peins plus fin que l'écran |
| 7 | **Texture (capture)** | Passe les texture sets plus petits en 4K le temps de la capture, pour une image plus nette. *Actuelle* n'y touche pas |
| 8 | **Emplacement** | Où se trouve `krita.exe`. Trouvé tout seul en général |
| 9 | **Documents** | Ouvre le dossier de tes documents Krita, et affiche sa taille. **Nettoyer...** libère de la place |
| 10 | **État** | Ce que fait le plugin. Les erreurs sont expliquées en orange sous les boutons |
| 11 | **Version** | Affiche un **(!)** orange quand une mise à jour est disponible. Clique dessus pour la télécharger |

### Dans Krita

Le panneau s'adapte au document : UV à gauche, vue 3D à droite. Si tu l'as fermé, passe par
*Settings > Dockers > Krita Bridge*.

<img src="docs/images/panel-krita.fr.png" width="732" alt="Le panneau Krita Bridge dans Krita, pour un document UV et pour un document vue 3D, avec des éléments numérotés">

| | Élément | À quoi ça sert |
|---|---|---|
| 1 | **Document lié** | Le mode et, en UV, le texture set de Painter auquel ce document appartient |
| 2 | **Envoyer vers Painter** | Envoie tout de suite tes calques visibles |
| 3 | **Envoi auto avec Ctrl+S** | Chaque enregistrement envoie aussi ta peinture. Décoche pour enregistrer sans envoyer |
| 4 | **Live** | Met Painter à jour après chaque trait, avec un aperçu en 1K ou 2K. **Sauvegarder automatiquement en quittant** : en Live, fermer Krita enregistre le document sans question |
| 5 | **Afficher le guide UV / le maillage / le contrôle d'alignement** | Affiche ou masque les guides. Ils ne partent jamais vers Painter |
| 6 | **Afficher la vue de Painter** | Ouvre ou ferme un second panneau avec la vue 3D de Painter, en direct |
| 7 | **État** | Quand ta peinture a été envoyée pour la dernière fois, ou ce qui n'a pas marché |

## Limites actuelles

- Base Color et Roughness uniquement. Pas d'UDIM.
- Le document Krita doit rester en RGBA 8 bits.
- Windows uniquement.
- Le fichier du projet Painter grossit à chaque nouvel envoi, car Painter garde les images précédentes. Quand ta peinture
  est terminée, fais *Fichier > Supprimer les ressources inutilisées* dans Painter, puis enregistre. Cela retire toutes
  les ressources inutilisées, y compris les tiennes.
- Un document Krita peut peser 100 Mo ou plus en 8K, et n'est jamais supprimé tout seul.

Pistes pour la suite : autres canaux (height, metallic...), UDIM, macOS et Linux.

## Comment ça marche

Painter exporte la texture (ou capture la vue 3D), prépare un fichier OpenRaster multi-calques et l'ouvre dans Krita.
À chaque enregistrement, le plugin Krita renvoie tes calques par une connexion locale (127.0.0.1, protégée par un
jeton de session). Tes images restent sur ton ordinateur. La seule requête en ligne vérifie s'il existe une
nouvelle version sur GitHub, au plus une fois par jour.

## Aide et documentation

Un problème ? Commence par le [dépannage](docs/TROUBLESHOOTING.fr.md), ou ouvre une
[issue](https://github.com/NalouN/painter-krita-bridge/issues) en français ou en anglais.

Aussi : [calibration caméra](docs/CAMERA_CALIBRATION.md), [architecture](docs/ARCHITECTURE.md),
[protocole](docs/PROTOCOL.md), [tests](docs/TESTING.md), et en anglais [contribuer](CONTRIBUTING.md) et
[changelog](CHANGELOG.md).

## Projets proches

- [Object Select](https://github.com/NalouN/krita-object-select) : sélections et masques d'objets propres dans Krita, par le
  même auteur.

## Auteur et licence

Créé par **Jeremy Roman**, artiste 3D chez **Nosense Studio** : [naloun.com](https://www.naloun.com/) ·
[Gumroad](https://naloun.gumroad.com/)

Le plugin t'est utile ? Une étoile sur GitHub, un don sur [Gumroad](https://naloun.gumroad.com/l/kritabridge) ou un retour (bug, idée, test sur une autre version)
aident beaucoup.

[MIT](LICENSE) © Jeremy Roman. Gratuit, y compris pour un usage commercial.

Projet indépendant et non officiel, sans lien avec Adobe ni avec la fondation Krita. Substance 3D Painter est une
marque d'Adobe. Krita est une marque de la Stichting Krita Foundation.
