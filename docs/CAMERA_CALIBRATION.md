# Calibrer la caméra (vue 3D)

La reprojection doit reconstruire exactement la caméra de Painter. L'API ne documente pas deux conventions : l'ordre
d'Euler et l'axe du FOV (vue en perspective). Les deux ont été vérifiés avec Painter 12.2.

| Réglage | Défaut | Autres valeurs | Effet si faux |
|---|---|---|---|
| `euler_order` | `ZYX` (Z appliqué en premier : `R = Rx·Ry·Rz`) | `XYZ`, `XZY`, `YXZ`, `YZX`, `ZXY` | silhouette tournée, surtout quand la caméra est inclinée |
| `fov_axis` | `vertical` | `horizontal` | silhouette trop grande ou trop petite, l'écart variant avec le ratio de la vue (perspective seulement) |

Conventions de `reproject.CameraModel` : la caméra regarde vers −Z, Y vers le haut, X vers la droite (repère
main droite). L'origine écran est en haut à gauche.

## Vérifier dans Painter

1. Cadre le modèle avec une caméra **inclinée sur deux axes** (pas de vue de face) et lance **3D View Paint Over**.
2. Dans le panneau de Krita, coche « Afficher le contrôle d'alignement » (calque rose, masqué par défaut) : il doit suivre exactement le contour du modèle
   dans `Vue 3D (Painter)`.
3. Si ce n'est pas le cas, note ce qui cloche (rotation, échelle, décalage) et teste hors de Painter (ci-dessous).

## Tester hors de Painter

Chaque session de vue 3D contient tout le nécessaire : `mesh.obj`, la caméra et l'alignement dans
`session.json`, et la capture dans le `.ora`. On peut donc rejouer la projection avec d'autres conventions
sans relancer Painter :

*(Avec Painter en anglais, le fichier extrait s'appelle `3D View _Painter_.png`.)*

```powershell
$S = "$env:LOCALAPPDATA\KritaBridge\sessions\<id>"
python tools/inspect_ora.py "$S\view_paintover.ora" --extract "$S\layers"
python tools/reproject_preview.py --session "$S" --paint "$S\layers\Vue 3D _Painter_.png" --out "$S\test.png" --euler-order XYZ
```

Ouvre `test_silhouette.png` : les silhouettes (cyan) sont tracées sur la capture. Change `--euler-order` et
`--fov-axis` jusqu'à ce qu'elles collent au modèle. Sans `--paint`, l'outil projette le dernier retour Krita
(`krita_return_*.png`) et `test.png` montre la texture obtenue.

## Appliquer le bon réglage

Les valeurs sont lues dans QSettings à chaque capture. Pour les changer sans toucher au code, avec Painter fermé :

```powershell
$K = "HKCU:\Software\KritaBridge\SubstancePainter"
if (-not (Test-Path $K)) { New-Item -Force $K | Out-Null }
Set-ItemProperty $K euler_order "XYZ"
Set-ItemProperty $K fov_axis "horizontal"
```

Pour revenir aux valeurs par défaut : `Remove-ItemProperty $K euler_order, fov_axis`.

Si une nouvelle version de Painter impose d'autres valeurs, change-les dans `reproject.py` (`DEFAULT_EULER_ORDER`,
`DEFAULT_FOV_AXIS`) et dans `view_paintover.camera_dict()`, puis note-le dans le CHANGELOG.

## Caméra en perspective (confirmé le 2026-12-25)

`Camera.field_of_view` est l'angle **vertical**, que la vue soit large ou haute. Mesure sur le projet d'exemple MeetMat, caméra
inclinée sur trois axes : FOV de 30, 45 et 80°, vues de 1733×1274 et 657×1274. Dans les six cas, la silhouette colle le mieux
à la capture à l'échelle 1,000 avec `vertical` ; `horizontal` ne colle jamais.

## Caméra orthographique (confirmé le 2026-12-21)

`Camera.orthographic_height` n'est pas en unités de la scène : la hauteur visible vaut
`orthographic_height × rayon de la sphère englobante` (`project.get_scene_bounding_box().radius`).
Mesure : hauteur 0,786, rayon 66,22 → 52,0 unités ; la meilleure superposition silhouette/capture (IoU 0,965)
est obtenue à 51,5–52. Le plugin écrit ce rayon dans `camera.orthographic_scale` de `session.json`
(à défaut, il reprend `alignment.radius`).
