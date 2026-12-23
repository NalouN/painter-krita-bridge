KRITA BRIDGE {version}
Paint over between Substance 3D Painter and Krita.

English below / Français plus bas


============================== ENGLISH ==============================

You need Windows 10/11, Substance 3D Painter 12.2 and Krita 5.3 (from krita.org, not the Microsoft Store).

INSTALL
1. Extract the whole zip (right-click > Extract All).
2. Close Painter and Krita.
3. Double-click Install.bat.
If Windows shows a blue warning (the file is not signed): More info > Run anyway.
You can then delete the extracted folder. To update, run the Install.bat of the new version.

FIRST STEPS
1. Open a project in Painter. The "Krita Bridge" panel is there (hidden? Window > Views > Krita Bridge).
2. Select a texture set and click "UV Paint Over → Krita".
3. Paint in Krita, then press Ctrl+S.
4. Your paint comes back in Painter as a "Krita Paint Over" fill layer.
"3D View Paint Over" does the same on the 3D view (experimental).

IF SOMETHING GOES WRONG
- No panel in Painter, or no numpy: close Painter and Krita, then run Install.bat again.
- Any error message, explained:
  https://github.com/NalouN/painter-krita-bridge/blob/main/docs/TROUBLESHOOTING.md

UNINSTALL
Double-click Uninstall.bat. Your Painter projects are not changed.

Full guide, news and source code: https://github.com/NalouN/painter-krita-bridge


============================== FRANÇAIS ==============================

Il faut Windows 10/11, Substance 3D Painter 12.2 et Krita 5.3 (depuis krita.org, pas le Microsoft Store).

INSTALLER
1. Décompresse tout le zip (clic droit > Extraire tout).
2. Ferme Painter et Krita.
3. Double-clique sur Install.bat.
Si Windows affiche un avertissement bleu (le fichier n'est pas signé) : Informations complémentaires > Exécuter
quand même. Tu peux ensuite supprimer le dossier décompressé. Pour mettre à jour, lance l'Install.bat de la nouvelle
version.

PREMIERS PAS
1. Ouvre un projet dans Painter. Le panneau « Krita Bridge » est là (caché ? Window > Views > Krita Bridge).
2. Sélectionne un texture set et clique sur « UV Paint Over → Krita ».
3. Peins dans Krita, puis fais Ctrl+S.
4. Ta peinture revient dans Painter en fill layer « Krita Paint Over ».
« 3D View Paint Over » fait pareil sur la vue 3D (expérimental).

EN CAS DE PROBLÈME
- Pas de panneau dans Painter, ou numpy manquant : ferme Painter et Krita, puis relance Install.bat.
- Chaque message d'erreur expliqué :
  https://github.com/NalouN/painter-krita-bridge/blob/main/docs/TROUBLESHOOTING.fr.md

DÉSINSTALLER
Double-clique sur Uninstall.bat. Tes projets Painter ne sont pas modifiés.

Guide complet, nouveautés et code source :
https://github.com/NalouN/painter-krita-bridge/blob/main/README.fr.md
