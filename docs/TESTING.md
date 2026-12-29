# Tests

## Automatiques (sans Painter ni Krita)

```powershell
python -m unittest discover -s tests -v
```

Ils couvrent les modules purs : lecture d'OBJ, écriture d'ORA, modes de fusion et ordre des calques, rastérisation,
caméra (perspective et orthographique), reprojection d'un cube (face avant peinte, face arrière intacte, UV hors du
carré 0-1, padding, couleur au bord), alignement de scène. Un test vérifie aussi que chaque texte de l'interface a sa
traduction.

Prérequis : Python 3.10+, numpy et Pillow (`python -m pip install numpy pillow`).

## Checklist manuelle avant une version

À faire dans Painter 12.2 et Krita 5.3 avec un projet simple (un texture set) et un projet à plusieurs texture sets.

### Mode UV
- [ ] Le bouton ouvre Krita avec `Paint 1` (sélectionné), `UV Guide` (masqué) et `Base Color (Painter)`.
- [ ] La case « Afficher le guide UV » est décochée ; la cocher affiche les UV.
- [ ] Le wireframe UV tombe sur les îlots de la Base Color.
- [ ] Peindre puis cliquer *Envoyer vers Painter* crée **Krita Paint Over** en haut de la pile.
- [ ] Ctrl+S (envoi auto coché) met à jour **le même** calque, sans en créer un second.
- [ ] Supprimer le calque dans Painter, puis renvoyer : il est recréé.
- [ ] Ajouter un calque dans le groupe `PaintOver` et un autre en dehors : les deux sont envoyés.
- [ ] Dupliquer `Base Color (Painter)` dans `PaintOver`, garder son nom, peindre dessus : il est envoyé (Ctrl+S et Live).
- [ ] Un calque en mode Color recolore la texture ; pas de liseré sombre autour des traits semi-transparents.
- [ ] Peindre un trait, l'envoyer (Live, puis Ctrl+S), puis changer la Base Color sous le calque dans Painter : aucun liseré de
      l'ancienne couleur. Un trait à 50 % d'opacité reste proche de ce que montre Krita.
- [ ] Un calque Multiply dans Krita crée **Krita Paint Over (Multiply)** ; un HSL placé dessous dans Painter change la teinte
      sans faire revenir l'ancienne texture, en Live et avec Ctrl+S. Repasser en Normal supprime le calque en trop.
- [ ] Deux calques Multiply et Screen, une opacité différente réglée sur chacun dans Painter, puis échanger leur ordre dans
      Krita : l'ordre change dans Painter et chacun garde son opacité. Pareil en Live, et en masquant puis réaffichant un calque.
- [ ] Du gris en mode Saturation, une couleur vive en mode Color et un trait Normal très doux : même rendu dans les deux
      logiciels (Painter en vue Base Color), grâce aux calques **match Krita**. Essayer aussi en Live.
- [ ] Chaque document Krita a son dossier dans Painter (UV et vue 3D). Le renommer, le colorer et le replier, puis renvoyer :
      rien ne change, à part les calques à l'intérieur. Un mode Color a le même effet que sans dossier.
- [ ] Vue 3D : un trait Normal opaque, un trait Color par-dessus, puis un trait Normal : même rendu dans les deux logiciels
      (Painter en vue Base Color), et les calques **match Krita** sont au-dessus des autres. Renvoyer après un calque de plus.
- [ ] Un texture set en UDIM affiche le message d'erreur sans planter.

### Roughness (UV)
- [ ] « Canal » sur Roughness : Krita affiche la roughness en gris, et le panneau Krita indique « Roughness ».
- [ ] Un gris à 50 % (128) donne 0,5 dans Painter : comparer avec un fill layer réglé à 0,5, en envoi normal **et** en Live.
- [ ] Le retour crée **Krita Paint Over (Roughness)**, avec le seul canal Roughness actif ; la Base Color ne change pas.
- [ ] Une session Base Color et une session Roughness ouvertes ensemble gardent chacune leur calque.
- [ ] De la couleur peinte par erreur arrive en gris.
- [ ] Un gris en mode Overlay donne la même valeur dans les deux logiciels, sans calque **match Krita**.
- [ ] Un texture set sans canal Roughness affiche le message d'erreur.

### Normal (UV)
- [ ] « Canal » sur Normal : Krita affiche la normal, et le panneau Krita montre la sphère. Elle est cachée sur les autres documents.
- [ ] Cliquer en haut de la sphère, peindre une tache : dans Painter, elle est éclairée comme une pente tournée vers le haut des UV, dans
      un projet OpenGL **et** dans un projet DirectX, en Live et avec Ctrl+S.
- [ ] Choisir une couleur à la pipette, puis passer la souris sur le panneau : le repère suit sur la sphère.
- [ ] Un calque en mode *Combine Normal* donne le même résultat dans les deux logiciels.
- [ ] Peindre à plat (centre de la sphère) sur un relief peint dans Painter l'efface, mais garde le relief baké.
- [ ] *3D View Paint Over* avec Normal affiche le message d'erreur.

### Matériau Paintover et Roughness depuis la Base Color
- [ ] *Matériau Paintover* : le calque apparaît sous la peinture de Krita, sélectionné, et *Properties* montre ses presets. Sans maps bakées,
      le panneau le signale.
- [ ] *Roughness depuis la Base Color* : seule la Roughness change, et elle suit un trait peint dans un calque du dessous.
- [ ] Recliquer sélectionne le même filtre, aussi après fermeture et réouverture du projet. Supprimé, il est recréé.
- [ ] Une nouvelle peinture Base Color de Krita arrive sous le filtre ; une peinture Roughness ou Normal arrive au-dessus.
- [ ] Projet avec UDIM : les deux boutons fonctionnent.

### Normal depuis la Base Color
- [ ] L'aperçu suit chaque réglage, dans la fenêtre et sur le modèle, et on peut tourner la caméra. *Annuler* remet le calque comme avant ; les réglages validés reviennent la fois suivante.
- [ ] *Créer le calque*, puis recommencer : le même calque est mis à jour. Supprimé, il est recréé sous les dossiers de Krita.
- [ ] Deux texture sets avec des réglages différents : chacun retrouve les siens, aussi après fermeture et réouverture du projet.
- [ ] Avec une Base Color ombrée d'après les maps bakées, cocher « Ignorer l'ombrage peint » retire le faux relief.
- [ ] Sans maps bakées : la fenêtre le signale, et le calque est créé quand même.
- [ ] Zoomer dans l'aperçu : la partie visible devient nette après un instant, et ressemble au calque final (texture 4K).
- [ ] Garder *Avant* enfoncé cache le relief dans la fenêtre et sur le modèle ; le relâcher le remet, aussi juste avant *Créer le calque*.
- [ ] Taper un nombre puis Entrée change le relief sans fermer la fenêtre. *Réinitialiser* et les préréglages changent tous les curseurs.
- [ ] Un calque créé avec la 0.5.0 se rouvre avec le même relief (Arêtes et Creux à l'ancienne valeur, bruit et adoucir à 0).

### Appliquer un miroir
- [ ] Peindre un côté en vue 3D, Ctrl+S, *Appliquer un miroir...*, choisir la date : la peinture arrive de l'autre côté, au bon endroit, dans un
      dossier *mirror* placé sous celui d'origine.
- [ ] Repeindre, Ctrl+S : le miroir ne change pas. Recliquer (« mettre à jour le miroir ») met à jour le même dossier.
- [ ] Vue de face avec des traits transparents près du milieu : ils ne deviennent pas plus opaques.
- [ ] Trois paint over rangés dans un dossier, dont un masqué : choisir ce dossier crée « <nom> - mirror » juste en dessous, avec les deux
      visibles dans le même ordre. Recommencer met à jour les mêmes calques.
- [ ] Même dossier dans un sous-dossier, et avec un miroir déjà fait seul.
- [ ] Forcer X, Y ou Z change le côté. Sans paint over de la vue 3D, le panneau l'explique.
- [ ] Paint over en Roughness, et avec un calque Multiply : même rendu des deux côtés.

### Mode Live
- [ ] Activer Live (bouton turquoise) masque le guide UV ; chaque trait apparaît dans Painter sans Ctrl+S, et le panneau affiche la durée.
- [ ] Painter visible à côté de Krita se met à jour sans qu'on clique dedans.
- [ ] Des traits rapides au stylet ne saccadent pas ; le dernier trait finit toujours par arriver.
- [ ] Des hachures rapides, sans pause, mettent aussi Painter à jour entre deux traits (document 2K).
- [ ] Après plus de 20 traits, le dossier de session garde 20 aperçus (`krita_live_<ms>`) et le calque reste intact.
- [ ] Annuler, gommer et masquer un calque se voient aussi dans Painter.
- [ ] L'outil Transformation n'est pas validé tout seul pendant qu'on l'utilise.
- [ ] Recliquer sur Live renvoie en pleine résolution et réaffiche le guide.
- [ ] Projet Painter enregistré pendant le Live puis rouvert : noter si l'aperçu est toujours là.
- [ ] Deux calques peints ; annuler un trait du calque **non actif**, changer l'opacité d'un calque, peindre dans un masque, déplacer
      un calque, changer de calque actif puis peindre : chaque changement apparaît dans Painter, comme après Ctrl+S.
- [ ] Document 8K peint un peu partout : enchaîner des traits sans que Krita accroche.
- [ ] Relever `live_timings.csv` (dossier de session) et les lignes « Live preview » du log Painter.

### Fermeture et reprise
- [ ] Krita ouvert depuis Painter, enregistrer le projet Painter (Ctrl+S) : pas d'erreur ni de plantage.
- [ ] Après une mise à jour, les anciens documents sont déplacés dans `%LOCALAPPDATA%\KritaBridge\sessions` et se rouvrent.
- [ ] Réglages > Ouvrir : l'Explorateur s'ouvre au bon endroit, la taille est affichée.
- [ ] Réglages > Nettoyer, fichiers de travail : les calques Painter ne changent pas, même après avoir enregistré, relancé
      Painter et rouvert le projet ; les documents se rouvrent.
- [ ] Nettoyer, vieux documents : ils sont dans la Corbeille ; ceux des calques du projet sont gardés.
- [ ] Live, un trait, puis fermer Krita : pas de question, le document est enregistré et Painter reçoit la pleine résolution.
- [ ] Idem avec « Sauvegarder automatiquement en quittant » décochée : Painter reçoit la pleine résolution, Krita demande.
- [ ] Live désactivé, un trait, puis fermer Krita : Krita demande s'il faut enregistrer.
- [ ] Idem en fermant seulement l'onglet du document, puis avec Painter fermé (message).
- [ ] UV Paint Over avec un document enregistré : proposition de le rouvrir ; un trait envoyé met à jour le même calque.
- [ ] Fermer Krita sans enregistrer, puis UV Paint Over > Retrouver mes traits : ils sont dans un calque, et un nouveau
      trait garde les anciens dans Painter.
- [ ] Idem après avoir relancé Painter, et avec le document déjà ouvert dans Krita (Krita passe devant, pas de doublon).

### Masques et .kra
- [ ] Masque de transparence, puis Ctrl+S : la peinture part, puis Krita propose le `.kra`. Oui : l'onglet passe en `.kra`,
      et le Ctrl+S suivant envoie sans reposer la question.
- [ ] Fermer Krita, puis UV Paint Over > rouvrir : c'est le `.kra`, avec le masque.
- [ ] Non : la question ne revient pas pour ce document.
- [ ] Calque de remplissage ou vectoriel, puis Ctrl+S : Krita propose aussi le `.kra`.
- [ ] Live et masque, puis fermer Krita : enregistré en `.kra` sans question.

### Taille du projet
- [ ] Deux Ctrl+S sans rien changer : une seule paire d'images dans les ressources du projet.
- [ ] Au 10e envoi différent, Krita affiche le rappel. *Supprimer les ressources inutilisées* ne change pas le calque.

### Panneau Vue Painter
- [ ] « Afficher la vue de Painter » ouvre le panneau ; seule la vue 3D est montrée, sans les barres de Painter.
- [ ] Fermer Krita avec le panneau ouvert, puis le relancer : le panneau reste caché, y compris en ouvrant un document.
- [ ] Le bouton devient « Masquer la vue de Painter » et ferme le panneau ; il suit aussi la croix du panneau.
- [ ] Avec Live, chaque trait y apparaît alors que Painter est entièrement caché derrière Krita.
- [ ] Ouvrir ou fermer un panneau de Painter : le cadrage se corrige en 3 s environ.
- [ ] Glisser tourne le modèle dans le bon sens, sans saut ; clic droit déplace, molette zoome, double-clic cadre.
- [ ] Idem en vue orthographique, et au stylet.
- [ ] Le pinceau de Painter disparaît de la vue après le premier trait ; en revenant dans Painter, le calque
      sélectionné avant est de nouveau sélectionné (essayer aussi avec un masque et un effet).
- [ ] Vue 3D détachée de Painter, puis rattachée : le panneau et *3D View Paint Over* prennent toujours la vue 3D.
- [ ] Réglage « Détacher la vue 3D », dans les deux modes : la vue 3D s'ouvre dans sa fenêtre ; si elle l'est déjà, rien ne change.
- [ ] Vue 2D détachée : la vue 3D de la fenêtre principale est toujours utilisée.
- [ ] Painter réduit, puis fermé : un message remplace l'image ; tout revient quand Painter revient.
- [ ] Le stylet reste fluide panneau ouvert, y compris sur un écran à 150 %.
- [ ] Fermer Krita avec le panneau ouvert ne provoque pas de plantage.

### Mode vue 3D
- [ ] La capture correspond au viewport (pas de barre d'outils, bonne taille).
- [ ] Mettre une autre fenêtre devant Painter pendant l'attente : elle n'apparaît pas dans la capture. Avec la vue 3D détachée aussi.
      Réduire Painter pendant l'attente : message d'erreur, et les texture sets retrouvent leur résolution.
- [ ] Split 2D/3D, puis vues inversées (*Swap 3D/2D*) : seule la vue 3D est capturée, la disposition ne change pas, le contrôle
      d'alignement colle, y compris en perspective avec une vue 3D plus haute que large.
- [ ] 2D seule : Painter passe en 3D seule, puis capture. Avec « Texture (capture) » en 4K et en « Actuelle ».
- [ ] Depuis Rendering (Iray) et Baking, si le panneau y est visible : retour au mode peinture, puis capture.
- [ ] Le calque `Contrôle alignement` colle à la silhouette, en perspective **et** en orthographique.
- [ ] Une caméra inclinée sur deux axes donne aussi une silhouette juste (ordre d'Euler).
- [ ] « Texture (capture) » en 4K : la capture est nette et les texture sets retrouvent leur résolution.
- [ ] Un calque en mode Multiply devient un second fill layer dans ce mode ; le supprimer dans Krita le supprime
      dans Painter à l'envoi suivant.
- [ ] Le retour crée un **Krita View Paint Over** par texture set touché.
- [ ] Après l'envoi, « Reçu, projection sur le modèle... » s'affiche et on peut tourner la vue de Painter pendant le calcul.
- [ ] « Projection (Ctrl+S) » en 8K, 4K puis 2K : la peinture tombe au même endroit, et le log (`Full send`) est de plus en plus court.
- [ ] Les faces cachées ou de dos ne reçoivent rien ; pas de débordement visible sur les bords d'îlots.

- [ ] Live : chaque trait apparaît sur le modèle (premier trait : 1 à 2 s de plus), à la même place qu'après Ctrl+S. Essayer 1K et 2K.
- [ ] Live : annuler tous les traits vide le calque Painter sans le supprimer ; repeindre le remplit de nouveau.
- [ ] Live, un trait, puis fermer Krita : document enregistré sans question, pleine résolution reçue par Painter.
- [ ] Roughness : `Roughness (Painter)` colle au modèle ; un gris prélevé dessus puis peint donne la même valeur dans Painter.
- [ ] Roughness et Base Color sous le même angle : deux dossiers Painter, chacun mis à jour par son document.
- [ ] Changer l'opacité d'un calque Painter, puis réordonner les calques Krita ayant un mode de fusion : l'opacité suit.
- [ ] Second clic sur *3D View Paint Over* : la liste des documents s'affiche. Rouvrir un document enregistré, après avoir relancé
      Painter, puis envoyer : le même dossier Painter est mis à jour.
- [ ] Envoyer sans enregistrer, fermer Krita sans enregistrer, recliquer : *Retrouver mes traits* rend les calques et leurs modes.
- [ ] Un calque de filtre au-dessus de calques Normal, puis un calque Multiply par-dessus : le filtre est visible dans Painter après
      Ctrl+S, et tous les calques Krita sont de nouveau visibles.

### Installation
- [ ] `Install.bat` depuis le zip décompressé : plugin actif dans les deux logiciels, sans rien cocher.
- [ ] Krita du Microsoft Store seul, ou Krita 6 : l'installeur prévient et n'affiche pas « C'est prêt ».
- [ ] `Uninstall.bat` retire tout ; les projets Painter s'ouvrent toujours.

### Panneau Painter
- [ ] Les deux blocs, les boutons colorés et les icônes sont nets, et rien n'est coupé quand le panneau est étroit.
- [ ] Panneau flottant : sa hauteur s'ajuste au contenu à l'ouverture, et quand on ouvre ou ferme les réglages. Ancré, il ne bouge pas.
- [ ] L'engrenage ouvre et ferme les réglages, et garde son état après un redémarrage de Painter.
- [ ] Avec un chemin de Krita faux, la demande de `krita.exe` apparaît ; elle disparaît une fois Krita choisi.
- [ ] Après Ctrl+S dans Krita, le bas du panneau affiche « Réception depuis Krita... », puis « Reçu de Krita à … ».
- [ ] Une erreur (ex. aucun projet ouvert) s'affiche en entier sous les boutons, puis disparaît à l'envoi suivant.

### Panneau Krita
- [ ] Le panneau indique le texture set (ou « Vue 3D »), puis « Envoyé à … » avec la réponse de Painter après Ctrl+S.
- [ ] Pendant l'envoi, « Envoi vers Painter... » s'affiche et on peut continuer à peindre, dans les deux modes.
- [ ] Deux Ctrl+S rapprochés avec un trait entre les deux : Painter finit avec le second trait.
- [ ] Fermer Krita juste après Ctrl+S (document 8K) : Krita attend, et Painter reçoit la peinture.
- [ ] Live actif, peindre pendant l'envoi d'un Ctrl+S : le trait apparaît ensuite dans Painter.
- [ ] Les cases (guide UV ; maillage et contrôle d'alignement en vue 3D) masquent et réaffichent leur calque ; la
      peinture reste intacte. À l'ouverture d'une vue 3D, seul le contrôle d'alignement est décoché.
- [ ] En passant d'un document à l'autre, chacun retrouve son dernier état ; un document ordinaire affiche
      « Pas de session ».
- [ ] L'engrenage affiche ou masque les réglages, et leur état est gardé après un redémarrage de Krita.
- [ ] Rétrécir le panneau : les textes longs finissent par « … ». Le raccourcir : il défile, l'état et l'engrenage restent
      visibles. Détaché, il prend la hauteur de son contenu, aussi en ouvrant les réglages.
- [ ] Changer le thème de Krita (clair, sombre) recolore les textes, boutons et icônes du panneau.

### Mise à jour
- [ ] Le bas du panneau Painter affiche la version, sans (!) si elle est à jour.
- [ ] Avec `VERSION = "0.0.1"` dans `version.py`, le (!) orange apparaît et ouvre la page de téléchargement.
- [ ] Sans connexion, Painter démarre normalement et aucun message d'erreur ne s'affiche.

### Robustesse
- [ ] Painter fermé : Krita affiche « Impossible de joindre Painter ».
- [ ] Autre projet ouvert dans Painter : le message « n'est plus ouvert » s'affiche.
- [ ] `python tools/fake_krita.py send --bad-token` → « Jeton de session invalide ».
- [ ] Painter occupé (calcul en cours) : l'application est différée et le log l'indique.
- [ ] Ctrl+S dans Krita, puis tout de suite dans Painter (gros projet) : pas de « The project is locked », la peinture
  est appliquée après l'enregistrement.

Avant de demander un test manuel, l'agent `bridge-reviewer` peut relire la modification et lancer les tests
automatiques.
