# Calibrer la caméra (vue 3D)

La reprojection doit reconstruire exactement la caméra de Painter. Deux conventions ne sont pas documentées par
l'API et ont des valeurs par défaut **à confirmer** :

| Réglage | Défaut | Autres valeurs | Effet si faux |
|---|---|---|---|
| `euler_order` | `XYZ` (X appliqué en premier : `R = Rz·Ry·Rx`) | `XZY`, `YXZ`, `YZX`, `ZXY`, `ZYX` | silhouette tournée, surtout quand la caméra est inclinée |
| `fov_axis` | `vertical` | `horizontal` | silhouette trop grande ou trop petite, l'écart variant avec le ratio de la vue |

Conventions de `reproject.CameraModel` : la caméra regarde vers −Z, Y vers le haut, X vers la droite (repère
main droite). L'origine écran est en haut à gauche.

## Vérifier dans Painter

1. Cadre le modèle avec une caméra **inclinée sur deux axes** (pas de vue de face) et lance **3D View Paint Over**.
2. Dans Krita, regarde le calque `Contrôle alignement` (rose) : il doit suivre exactement le contour du modèle
   dans `Vue 3D (Painter)`.
3. Si ce n'est pas le cas, note ce qui cloche (rotation, échelle, décalage) et teste hors de Painter (ci-dessous).

## Tester hors de Painter

Chaque session de vue 3D contient tout le nécessaire : `mesh.obj`, la caméra et l'alignement dans
`session.json`, et la capture dans le `.ora`. On peut donc rejouer la projection avec d'autres conventions
sans relancer Painter :

```powershell
$S = "$env:TEMP\KritaBridge\sessions\<id>"
python tools/inspect_ora.py "$S\view_paintover.ora" --extract "$S\layers"
python tools/reproject_preview.py --session "$S" --paint "$S\layers\Vue 3D _Painter_.png" --out "$S\test.png" --euler-order ZYX
```

Ouvre `test_silhouette.png` : les silhouettes (cyan) sont tracées sur la capture. Change `--euler-order` et
`--fov-axis` jusqu'à ce qu'elles collent au modèle. Sans `--paint`, l'outil projette le dernier retour Krita
(`krita_return_*.png`) et `test.png` montre la texture obtenue.

## Appliquer le bon réglage

Les valeurs sont lues dans QSettings à chaque capture. Pour les changer sans toucher au code, avec Painter fermé :

```powershell
New-Item -Force "HKCU:\Software\KritaBridge\SubstancePainter" | Out-Null
Set-ItemProperty "HKCU:\Software\KritaBridge\SubstancePainter" euler_order "ZYX"
Set-ItemProperty "HKCU:\Software\KritaBridge\SubstancePainter" fov_axis "vertical"
```

Une fois la bonne convention confirmée, change les valeurs par défaut dans `reproject.py`
(`DEFAULT_EULER_ORDER`, `DEFAULT_FOV_AXIS`) et dans `view_paintover.camera_dict()`, puis note-la dans
le CHANGELOG.


## Caméra orthographique (confirmé le 2026-12-21)

`Camera.orthographic_height` n'est pas en unités de la scène : la hauteur visible vaut
`orthographic_height × rayon de la sphère englobante` (`project.get_scene_bounding_box().radius`).
Mesure : hauteur 0,786, rayon 66,22 → 52,0 unités ; la meilleure superposition silhouette/capture (IoU 0,965)
est obtenue à 51,5–52. Le plugin écrit ce rayon dans `camera.orthographic_scale` de `session.json`
(à défaut, il reprend `alignment.radius`).
