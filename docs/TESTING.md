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
- [ ] Le bouton ouvre Krita avec `Paint 1` (sélectionné), `UV Guide` et `Base Color (Painter)`.
- [ ] Le wireframe UV tombe sur les îlots de la Base Color.
- [ ] Peindre puis cliquer *Envoyer vers Painter* crée **Krita Paint Over** en haut de la pile.
- [ ] Ctrl+S (envoi auto coché) met à jour **le même** calque, sans en créer un second.
- [ ] Supprimer le calque dans Painter, puis renvoyer : il est recréé.
- [ ] Ajouter un calque dans le groupe `PaintOver` et un autre en dehors : les deux sont envoyés.
- [ ] Un calque en mode Color recolore la texture ; pas de liseré sombre autour des traits semi-transparents.
- [ ] Un texture set en UDIM affiche le message d'erreur sans planter.

### Mode vue 3D
- [ ] La capture correspond au viewport (pas de barre d'outils, bonne taille).
- [ ] Le calque `Contrôle alignement` colle à la silhouette, en perspective **et** en orthographique.
- [ ] Une caméra inclinée sur deux axes donne aussi une silhouette juste (ordre d'Euler).
- [ ] « Texture (capture) » en 4K : la capture est nette et les texture sets retrouvent leur résolution.
- [ ] Un calque en mode Multiply devient un second fill layer dans ce mode ; le supprimer dans Krita le supprime
      dans Painter à l'envoi suivant.
- [ ] Le retour crée un **Krita View Paint Over** par texture set touché.
- [ ] Les faces cachées ou de dos ne reçoivent rien ; pas de débordement visible sur les bords d'îlots.

### Installation
- [ ] `Install.bat` depuis le zip décompressé : plugin actif dans les deux logiciels, sans rien cocher.
- [ ] `Uninstall.bat` retire tout ; les projets Painter s'ouvrent toujours.

### Panneau Painter
- [ ] « Réglages » s'ouvre et se ferme, et garde son état après un redémarrage de Painter.
- [ ] Avec un chemin de Krita faux, la demande de `krita.exe` apparaît ; elle disparaît une fois Krita choisi.
- [ ] Une erreur (ex. aucun projet ouvert) s'affiche en entier sous les boutons, puis disparaît à l'envoi suivant.

### Panneau Krita
- [ ] Le panneau indique le texture set (ou « Vue 3D »), puis « Envoyé à … » avec la réponse de Painter après Ctrl+S.
- [ ] Pendant l'envoi, « Envoi vers Painter... » s'affiche avant que Krita ne se bloque.
- [ ] Les cases (guide UV ; maillage et contrôle d'alignement en vue 3D) masquent et réaffichent leur calque ; la
      peinture reste intacte. À l'ouverture d'une vue 3D, seul le contrôle d'alignement est décoché.
- [ ] En passant d'un document à l'autre, chacun retrouve son dernier état ; un document ordinaire affiche
      « Pas de session ».

### Mise à jour
- [ ] Le bas du panneau Painter affiche la version, sans (!) si elle est à jour.
- [ ] Avec `VERSION = "0.0.1"` dans `version.py`, le (!) orange apparaît et ouvre la page de téléchargement.
- [ ] Sans connexion, Painter démarre normalement et aucun message d'erreur ne s'affiche.

### Robustesse
- [ ] Painter fermé : Krita affiche « Impossible de joindre Painter ».
- [ ] Autre projet ouvert dans Painter : le message « n'est plus ouvert » s'affiche.
- [ ] `python tools/fake_krita.py send --bad-token` → « Jeton de session invalide ».
- [ ] Painter occupé (calcul en cours) : l'application est différée et le log l'indique.

Avant de demander un test manuel, l'agent `bridge-reviewer` peut relire la modification et lancer les tests
automatiques.
