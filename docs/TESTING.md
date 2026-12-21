# Tests

## Automatiques (sans Painter ni Krita)

```powershell
python -m unittest discover -s tests -v
```

Ils couvrent les modules purs : lecture d'OBJ (formats de faces, index négatifs, filtre par matériau,
triangulation), écriture d'ORA (mimetype, échappement XML), rastérisation, projection de caméra, reprojection
d'un cube (face avant peinte, face arrière intacte) et alignement de scène.

Prérequis : Python 3.10+, numpy et Pillow (`python -m pip install numpy pillow`).

## Checklist manuelle avant une version

À faire dans Painter 12.2 et Krita 5.3 avec un projet simple (un texture set) et un projet à plusieurs texture sets.

### Mode UV
- [ ] Le bouton ouvre Krita avec les 3 calques ; `Paint 1` est sélectionné.
- [ ] Le wireframe UV tombe sur les îlots de la Base Color.
- [ ] Peindre puis cliquer *Envoyer vers Painter* crée **Krita Paint Over** en haut de la pile.
- [ ] Ctrl+S (envoi auto coché) met à jour **le même** calque, sans en créer un second.
- [ ] Supprimer le calque dans Painter, puis renvoyer : il est recréé.
- [ ] Ajouter un 2e calque dans le groupe `PaintOver` : les deux sont envoyés.
- [ ] Un texture set en UDIM affiche le message d'erreur sans planter.

### Mode vue 3D
- [ ] La capture correspond au viewport (pas de barre d'outils, bonne taille).
- [ ] Le calque `Contrôle alignement` colle à la silhouette, en perspective **et** en orthographique.
- [ ] Une caméra inclinée sur deux axes donne aussi une silhouette juste (ordre d'Euler).
- [ ] Le retour crée un **Krita View Paint Over** par texture set touché.
- [ ] Les faces cachées ou de dos ne reçoivent rien ; pas de débordement visible sur les bords d'îlots.

### Robustesse
- [ ] Painter fermé : Krita affiche « Impossible de joindre Painter ».
- [ ] Autre projet ouvert dans Painter : le message « n'est plus ouvert » s'affiche.
- [ ] `python tools/fake_krita.py send --bad-token` → « Jeton de session invalide ».
- [ ] Painter occupé (calcul en cours) : l'application est différée et le log l'indique.

Avant de demander un test manuel, l'agent `bridge-reviewer` peut relire la modification et lancer les tests
automatiques.
