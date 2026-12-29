# Dépannage

[English](TROUBLESHOOTING.md) · **Français**

*Les messages s'affichent en français si Windows est en français, sinon en anglais. Les logs sont en anglais.*

Si tu as Python et le code source, commence par :

```powershell
python tools/bridge_doctor.py
```

Il vérifie l'installation, teste si Painter répond, affiche les dernières lignes `[Krita Bridge]` des logs et
résume la dernière session.

Logs : Painter `%LOCALAPPDATA%\Adobe\Adobe Substance 3D Painter\log.txt`, Krita `%LOCALAPPDATA%\krita.log`.

## Installation

| Symptôme | Cause / solution |
|---|---|
| `Install.bat` ne trouve pas ses fichiers | Le zip n'est pas décompressé : clic droit > *Extraire tout*, puis relance depuis le dossier extrait. |
| Avertissement bleu de Windows | Le fichier n'est pas signé : *Informations complémentaires > Exécuter quand même*. |
| « Ferme Substance 3D Painter et Krita » | Les réglages ne peuvent être modifiés que logiciels fermés : enregistre, ferme-les, puis continue. |
| `krita_bridge` absent du menu *Python* de Painter | Relance `Install.bat`, puis redémarre Painter. |
| `krita_bridge` présent mais décoché | Coche-le dans le menu *Python* : Painter s'en souviendra. |
| Panneau invisible dans Painter | *Window > Views > Krita Bridge*. |
| Docker absent dans Krita | *Python Plugin Manager* > cocher *Krita Bridge*, **redémarrer Krita**, puis *Settings > Dockers*. |
| « Ce dossier existe déjà et n'a pas été installé par ce programme » | Un dossier `krita_bridge` a été copié à la main : supprime-le, puis relance `Install.bat`. |
| `Substance 3D Painter … est trop ancien` / `Ce plugin a besoin de Substance 3D Painter 11 ou plus récent` | Mets Painter à jour. Le plugin est testé sur la 12.2. |
| `Krita … n'est pas encore géré` / `Ce plugin a besoin de Krita 5` | Krita 6 utilise une autre version de Qt. Installe Krita 5.3 depuis krita.org, puis choisis son `krita.exe` dans le panneau de Painter si besoin. |
| `Krita … n'a pas été testé` | Simple avertissement. Passe à Krita 5.3 si quelque chose ne marche pas. |
| `Le Krita du Microsoft Store n'est pas géré` | Il range ses réglages et ses plugins dans un dossier à part. Installe la version gratuite de krita.org, puis relance `Install.bat`. |
| `Aucun port libre` dans le log de Painter, et pas de panneau | Windows a refusé toutes les connexions locales. Redémarre l'ordinateur, puis vérifie ton pare-feu ou ton antivirus. |
| Code modifié sans effet | Painter et Krita gardent le code en mémoire : redémarre-les. |

## Côté Painter (statut du panneau)

| Message | Cause / solution |
|---|---|
| `Krita est introuvable` / `Chemin de Krita invalide` | Clique sur *Choisir krita.exe* dans le panneau (ou l'engrenage, puis *Emplacement*, bouton `...`). |
| `Les UDIM ne sont pas encore gérés…` | Limite connue du mode UV. |
| `Le générateur de normal ne gère pas encore les UDIM` | Limite connue. |
| `Le canal Normal se peint seulement en UV` | Ses couleurs dépendent du sens des UV, pas de l'écran. Clique sur *UV*, ou choisis un autre *Canal* pour la vue 3D. |
| `Pas assez de mémoire` | Windows n'a plus de mémoire pour le calcul. Enregistre, ferme d'autres logiciels lourds ou baisse la résolution du texture set, puis réessaie. |
| `Maps bakées manquantes` | *Matériau Paintover* : il manque la lumière, les ombres ou les arêtes qui viennent de ces maps. Fais le bake dans Painter : le calque se met à jour tout seul. *Normal depuis la Base Color* marche sans elles, mais le relief vient seulement de la Base Color. Fais le bake des mesh maps dans Painter, puis reclique sur le bouton. |
| `Il manque un fichier du plugin` | L'installation est incomplète. Ferme Painter et Krita, puis relance `Install.bat`. |
| `Ce filtre cache la Roughness que tu as peinte dans Krita` | *Roughness depuis la Base Color* a été créé au-dessus de ta Roughness peinte. Dans la pile de calques, glisse au-dessus le dossier Krita qui contient ta Roughness. |
| La Roughness ne suit pas une partie de la Base Color | *Roughness depuis la Base Color* ne voit que les calques en dessous. Descends les autres sous lui dans la pile. |
| `Ce projet n'a pas encore de paint over de la vue 3D` | *Appliquer un miroir* recopie une peinture faite avec *Vue 3D* et déjà envoyée vers Painter. Un paint over UV ne peut pas être mis en miroir. Si tu as supprimé son calque dans Painter, renvoie-le depuis Krita. |
| `L'image de ce paint over a été supprimée par le nettoyage` | *Nettoyer* a supprimé la dernière image envoyée par Krita. Clique sur *Vue 3D*, rouvre ce document, fais Ctrl+S dans Krita, puis reclique sur *Appliquer un miroir...*. |
| `Miroir appliqué à 2 paint over sur 3` | Le panneau explique sous les boutons pourquoi les autres ont échoué. Corrige-les, puis reclique sur le même dossier. |
| `Rien n'est peint dans ce paint over` | La dernière image envoyée par Krita est vide. Peins, fais Ctrl+S dans Krita, puis applique le miroir. |
| `Le miroir est maintenant vide` | Tu as effacé la peinture, ou la direction choisie n'a rien à peindre : l'ancien miroir a été retiré. Repeins ou essaie une autre *Direction*, puis reclique sur *Appliquer un miroir...*. |
| `Il n'y a rien à ajouter de l'autre côté` | Les deux côtés ont les mêmes UV : la peinture y est donc déjà. Sinon, choisis une autre *Direction*. |
| `Les deux côtés du modèle ne sont pas tout à fait pareils` | Le miroir est appliqué, mais des parties n'ont pas d'équivalent en face, par exemple sur un personnage en pose. Vérifie le résultat, ou essaie une autre *Direction*. |
| `Le projet Painter a été fermé ou changé entre-temps` | La normal n'a pas été créée. Rouvre le projet, puis reclique sur *Normal depuis la Base Color...*. |
| `L'aperçu n'a pas pu être calculé` / `L'aperçu sur le modèle s'est arrêté` | *Normal depuis la Base Color* : souvent un manque de mémoire, ou un calque que Painter n'a pas pu modifier. Tu peux quand même créer le calque. Pour le modèle, recoche *Aperçu en direct sur le modèle*. Si ça revient, ferme la fenêtre et reclique sur le bouton. |
| Le relief paraît inversé (les bosses ressemblent à des creux) | *Normal depuis la Base Color* : coche *Les détails sombres ressortent*. Normal peinte : le vert est tourné vers le haut, choisis tes couleurs sur la sphère du panneau Krita. |
| `Le texture set … n'a pas de canal Base Color` / `Roughness` / `Normal` | Ajoute ce canal au texture set (*Texture Set Settings*), ou choisis un autre *Canal* dans le panneau. |
| `Aucun texture set n'a de canal Roughness` | Vue 3D : ajoute le canal à au moins un texture set (*Texture Set Settings*), ou choisis Base Color dans le panneau. |
| `Export du canal … échoué` / `L'export du canal … n'a produit aucun fichier` | Painter n'a pas pu exporter le canal. Vérifie l'espace disque et le log Painter, puis réessaie. |
| La roughness est plus claire ou plus sombre que dans Krita, ou log : `No raw color space for this image` | Dans Painter, sélectionne le fill layer et règle l'espace colorimétrique de son image Roughness sur *Data* ou *Raw*. Signale-le avec le log. |
| Log : `Texture set … not found in the OBJ` | Le nom du matériau dans le mesh diffère du texture set : toutes les UV sont tracées. Sans conséquence pour le retour. |
| `numpy n'est pas installé pour Painter` | Ferme Painter et Krita, puis relance `Install.bat` (avec une connexion internet si tu as pris le code source au lieu de `krita-bridge.zip`). |
| `Impossible de détacher la vue 3D` | Ta version de Painter nomme autrement cette entrée de menu. Détache la vue à la main depuis le menu de disposition au-dessus ; la session, elle, est bien ouverte. |
| Le bouton *UV* ne propose pas de rouvrir mon document Krita | Son calque a été supprimé dans Painter, ou son dossier a été supprimé. Un nouveau document est créé. |
| `Tes derniers traits n'ont pas été enregistrés dans Krita` | Choisis *Retrouver mes traits* : le document est reconstruit à partir de ce que Painter a reçu, avec tes traits réunis dans un seul calque (vue 3D : les calques Normal qui se suivent sont réunis). |
| `Painter n'a pas répondu` | Painter a été fermé ou est resté occupé trop longtemps. Si tu fermais Krita, rouvre le document avec le même bouton Paint Over et fais Ctrl+S. |
| `Le plugin Krita Bridge a été arrêté dans Painter` | Le plugin a été désactivé ou rechargé pendant l'envoi. Réactive-le dans le menu *Python* de Painter, puis renvoie. |
| `Remplacé par un envoi plus récent` | Ce n'est pas une erreur : tu as renvoyé avant que Painter ait fini, et il utilise la peinture la plus récente. |
| `Painter n'a qu'un aperçu de ta peinture` | Krita a été fermé alors que Painter était fermé ou occupé. Si Krita le demande, enregistre le document. Rouvre-le ensuite avec le même bouton Paint Over et fais Ctrl+S. |
| Painter n'arrive pas à enregistrer le projet (`can't move project file` dans son log), ou plante en enregistrant | Avec la version 0.3.3 ou plus ancienne, Krita bloque le fichier du projet quand il a été ouvert depuis Painter : mets le plugin à jour, ou ferme Krita avant d'enregistrer. Après un plantage, cherche à côté du projet `<projet>.spp.tmpsave` et les fichiers `_autosave_` : copie le plus récent, et renomme la copie pour qu'elle finisse par `.spp`. |
| `Krita n'a pas pu enregistrer le document` | Disque plein ou dossier supprimé. Fais *Fichier > Enregistrer sous* dans Krita avant de fermer. |
| `Impossible d'afficher la vue 3D de Painter` | Painter n'a pas pu passer tout seul en vue 3D. Quitte le mode Baking ou Rendering (Iray), appuie sur F2 (*3D only*), puis reclique. |
| `Vue 3D introuvable` / mauvaise capture | Passe en vue 3D seule (F2). La liste des candidats est dans le log (`3D view candidates`). |
| Log : `Could not restore '…' to …` | Le texture set est resté à la résolution de capture (réglage « Texture (capture) »). Remets sa taille dans *Texture Set Settings > Size*. |
| Log : `The viewport is still changing after 45s` | Le recalcul en 4K est long, ou quelque chose bouge dans le viewport (curseur du pinceau, animation) : la capture a été faite quand même. Garde la souris hors du viewport pendant la capture, ou choisis « Actuelle ». |
| Log : `'…' stays at … for the capture` | Painter a refusé d'agrandir ce texture set (4K maximum) : la capture est faite à sa résolution actuelle. |
| Log : `The viewport did not change after switching to high resolution` | Rien n'a bougé en 12 s : la capture est prise telle quelle (texture déjà nette, ou viewport masqué). |
| `Mode de fusion sans équivalent dans Painter, appliqué en Normal` | Painter n'a pas ce mode (ex. *Erase*, *Dissolve*). Choisis un mode courant : Color, Multiply, Screen, Overlay... |
| `Painter ne peut pas appliquer ce mode de fusion` | UV : Painter n'a pas ce mode (ou c'est un mode de couleur en Roughness, ou un mode autre que Normal et *Combine Normal* dans le canal Normal), il a donc reçu la peinture mélangée à la texture sur laquelle elle a été peinte. Pour qu'elle suive tes changements dans Painter, choisis un mode courant : Multiply, Screen, Overlay... |
| `Liste de calques invalide` | Plus de 64 calques avec mode de fusion : fusionnes-en dans Krita. |
| Log : `Colors not matched to Krita` | Les calques avec mode de fusion ont été envoyés sans correction des couleurs. Vue 3D : si la Base Color d'origine manque, supprime les calques *Krita View Paint Over* dans Painter, puis renvoie. |
| `Painter est réduit` | La vue 3D ne peut pas être capturée quand Painter est réduit. Affiche sa fenêtre et reclique : elle peut rester derrière d'autres fenêtres. |
| `Une capture est déjà en cours.` | Attends la fin de la capture précédente (statut « Texture en haute résolution… »). |
| Log : `The exported OBJ does not match the scene bounding box` | Les axes de l'OBJ et de la scène diffèrent : la projection risque d'être décalée. Signale-le avec le log. |

## Côté Krita (statut du docker)

| Message | Cause / solution |
|---|---|
| `Ce document ne vient pas de Painter` | Dans Painter, clique sur *UV* ou *Vue 3D* dans le panneau Krita Bridge. Si c'est un document de session, laisse-le à côté de son `session.json`. |
| `Ce document n'a pas été ouvert depuis Substance Painter` | Le document n'est pas à côté de son `session.json`. N'utilise pas « Enregistrer sous » ailleurs. |
| `Le document doit rester en RGBA 8 bits` | *Image > Convert Image Color Space* > RGB/Alpha, 8 bits entiers. |
| `Aucun calque visible à envoyer` | Seuls les calques de référence sont visibles : peins sur un autre calque, dans `PaintOver` ou ailleurs. |
| `Impossible de joindre Painter sur le port …` | Painter est fermé, ou le plugin a été rechargé sur un autre port. Relance une session depuis Painter. |
| `Live arrêté` | Un aperçu live a échoué : la raison s'affiche sous le bouton. Corrige-la, puis reclique sur *Live*. Ta peinture dans Krita n'est pas touchée. |
| Le calque Krita Paint Over est flou en rouvrant le projet Painter | Le projet a été enregistré avec un aperçu live, en 1K ou 2K. Renvoie depuis Krita avec Ctrl+S. |
| `Painter est réduit dans la barre des tâches` | Panneau Vue Painter : Windows ne dessine pas une fenêtre réduite. Rouvre Painter ; il peut rester derrière Krita. |
| Le rond du pinceau de Painter apparaît dans la Vue Painter | Fais un premier trait avec *Live*, ou un premier envoi : le plugin sélectionne alors le calque *Krita Paint Over*, qui n'a pas de pinceau. |
| `Impossible de capturer la vue de Painter` | Panneau Vue Painter : Windows a refusé la capture. Clique une fois dans Painter, ou redémarre-le. |
| `Painter est occupé : sa vue s'affichera` | Panneau Vue Painter : Painter calcule. Patiente. |
| `Painter est injoignable` | Panneau Vue Painter : Painter est fermé, ou le plugin a redémarré sur un autre port. Ouvre Painter, ou relance une session. |
| `Mouvement de caméra invalide` | Les deux plugins n'ont pas la même version : relance `Install.bat`, puis redémarre Painter et Krita. |
| `Action inconnue : locate_view` ou `move_view` | Painter utilise encore l'ancienne version du plugin : redémarre Painter. |
| `Ce message ne correspond pas au mode de la session` | `session.json` a été modifié ou copié d'une autre session. Relance une session. |
| `Le format .ora ne peut pas garder ces calques ou masques` | Choisis *Oui* : le document est enregistré en `.kra` à côté du `.ora`, avec tous tes calques. Avec *Non*, les masques et calques de filtre ont disparu à la réouverture, et les calques de remplissage, vectoriels ou clones deviennent des calques de peinture. |
| `Chaque nouvel envoi alourdit le fichier du projet Painter` | Painter garde les images des envois précédents. Quand ta peinture est terminée, fais *Fichier > Supprimer les ressources inutilisées* dans Painter, puis enregistre. C'est irréversible, et cela retire aussi tes propres ressources inutilisées. |
| `Image illisible : …` | Une image envoyée par Krita est absente ou incomplète, souvent parce que le disque est plein. Libère de la place, puis renvoie. |
| `Impossible d'écrire …` | Disque plein, ou `%LOCALAPPDATA%\KritaBridge` en lecture seule. Libère de la place (voir *Nettoyer*). |
| `Jeton de session invalide` | Le `session.json` ne correspond plus. Relance une session. |
| `Le projet Painter de cette session n'est plus ouvert` | Rouvre le même projet dans Painter, puis renvoie. |
| `Rien à envoyer : tous les calques hors références sont vides` | Rien n'a été peint sur un calque **visible** autre que les références. |
| `Le paint over ne touche aucune surface visible du mesh` | Vue 3D : la peinture est hors du modèle, ou la caméra est mal calibrée (voir [CAMERA_CALIBRATION.md](CAMERA_CALIBRATION.md)). |
| `Calques de filtre placés au-dessus d'un mode de fusion ignorés` | En vue 3D, un filtre ne marche que si tous les calques en dessous sont en mode Normal : descends-le, ou fusionne-le avec le calque du dessous. |
| `Plus rien n'est peint` | Pas une erreur : tous les calques sont vides ou masqués dans Krita. Ceux de Painter restent, mais vides : réaffiche tes calques Krita et renvoie. |
| Vue 3D : un calque de filtre manque en *Live* | Le *Live* ignore les calques de filtre en vue 3D. Fais Ctrl+S pour les voir dans Painter. |
| `Action inconnue : live_view_paintover` | Painter utilise encore l'ancienne version du plugin : redémarre Painter. |

## Isoler le problème

- **Painter seul** : `python tools/fake_krita.py send` envoie une mire de test sur la dernière session. Si le
  fill layer apparaît, le problème vient du côté Krita.
- **Fichier ouvert dans Krita** : `python tools/inspect_ora.py` vérifie la structure du `.ora`.
- **Projection** : `python tools/reproject_preview.py --session <id> --out test.png` rejoue la reprojection
  hors de Painter.

## Nettoyer

Chaque paint over a son dossier, nommé par sa date, dans `%LOCALAPPDATA%\KritaBridge\sessions`. Il peut peser 100 Mo ou plus en 8K
et n'est jamais supprimé tout seul. Clique sur **Nettoyer...** dans les réglages du panneau Painter :

- **Fichiers de travail** : aperçus, images déjà envoyées, copies de secours de Krita, et documents ouverts sans rien
  peindre (déplacés dans la Corbeille). Tes autres documents peuvent toujours être rouverts.
- **Documents Krita** : dossiers entiers, déplacés dans la Corbeille. Tes projets Painter ne changent pas, mais ces
  documents ne pourront plus être rouverts, sauf si tu les restaures. Ceux liés à un calque du projet ouvert sont gardés.

Si `élément(s) n'ont pas pu être supprimés` s'affiche, ferme Krita et recommence. Si `Painter est occupé` s'affiche,
attends la fin du calcul en cours. Autrement, avec Python et le code source, toutes celles de plus de 7 jours :

```powershell
python tools/bridge_doctor.py --clean-older 7
```
