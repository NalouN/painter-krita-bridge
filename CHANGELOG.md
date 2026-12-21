# Changelog

Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/).

## Non publié

### Ajouté
- Vue 3D : les modes de fusion de Krita (Color, Multiply, Overlay...) sont conservés. Chaque calque concerné devient
  un fill layer Painter avec le mode équivalent. Les calques retirés dans Krita le sont aussi dans Painter.
- Krita : tous les calques visibles sont envoyés, même hors du groupe `PaintOver` (seules les références sont
  exclues). En UV, les modes de fusion (Color, Multiply...) agissent sur la Base Color ; `PaintOver` s'ouvre
  en pass-through. Le calque vide `Paint 1` ne consomme plus de mémoire à l'ouverture.
- Vue 3D : la peinture posée sur des parties dont les UV sortent du carré 0–1 est maintenant projetée.
- Vue 3D : correction d'un léger décalage de la projection (recentrage inutile de l'OBJ sur la boîte de la scène).
- Vue 3D : la caméra orthographique de Painter est prise en charge (sa hauteur est relative au rayon de la
  scène) ; avant, le modèle sortait du cadre et rien n'était projeté.
- UV : plus de liseré sombre autour des traits semi-transparents (couleur pleine + masque séparé).
- Vue 3D : réglage « Texture pendant la capture » : les texture sets passent temporairement en 4K pour une
  capture plus nette, puis reviennent à leur résolution d'origine.
- Vue 3D : réglage « Échelle vue 3D » (1x à 4x) pour peindre sur un document Krita agrandi.
- **UV Paint Over** : Base Color + wireframe UV ouverts dans Krita (.ora) ; retour en fill layer avec masque,
  mis à jour à chaque envoi de la même session.
- **3D View Paint Over** (expérimental) : capture du viewport, contrôle d'alignement, reprojection sur tous les
  texture sets visibles (z-buffer, fondu sur les angles rasants). Nécessite numpy dans Painter.
- Docker Krita avec envoi manuel ou automatique à l'enregistrement (Ctrl+S).
- Protocole TCP local avec jeton par session.
- `install.ps1` : copie les plugins (zip téléchargé) ou crée des liens (clone git, ou `-Link`).
- Outils de dev : `bridge_doctor`, `fake_krita`, `inspect_ora`, `reproject_preview`, `make_release` ; tests des modules purs.
- Documentation : architecture, protocole, calibration caméra, dépannage, tests.

### Limites connues
- Base Color uniquement, pas d'UDIM.
- Conventions caméra de la vue 3D (ordre d'Euler, axe du FOV) à confirmer.
- Windows uniquement pour l'instant (`install.ps1`, chemins).
