# Contribuer

Merci de ton intérêt ! Les contributions sont bienvenues : rapports de bugs, tests sur d'autres versions
de Painter et de Krita, corrections et nouvelles fonctionnalités.

## Signaler un bug

Joins si possible :
- les versions de Painter, de Krita et de Windows ;
- la sortie de `python tools/bridge_doctor.py --logs 40` ;
- pour la vue 3D : une capture de Krita avec le calque `Contrôle alignement` visible.

## Mettre en place l'environnement

```powershell
git clone https://github.com/<toi>/painter-krita-bridge
cd painter-krita-bridge
powershell -ExecutionPolicy Bypass -File .\install.ps1
python -m pip install numpy pillow
python -m unittest discover -s tests -v
```

`install.ps1` crée des jonctions : le code du dépôt est utilisé directement par Painter et Krita. Il suffit de
redémarrer le logiciel après une modification.

Pour comprendre le code : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) et [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Règles du code

- **Painter = PySide6**, **Krita = PyQt5** : ne jamais mélanger les deux. Côté PySide6, utilise les enums
  qualifiés (`QImage.Format.Format_ARGB32`).
- `obj_uv.py`, `ora.py` et `reproject.py` restent purs (pas de Qt, pas d'API de logiciel) et testés dans `tests/`.
- L'API Painter s'appelle depuis le thread principal. Si le projet est occupé, passe par
  `sp.project.execute_when_not_busy`.
- Messages d'interface et de log en français, préfixés `[Krita Bridge]` dans les logs.
- Toute erreur prévisible lève `BridgeError` avec un message compréhensible par un artiste.
- Un changement de protocole ou de `session.json` met à jour [docs/PROTOCOL.md](docs/PROTOCOL.md) et
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Pull request

1. Une branche par sujet.
2. `python -m unittest discover -s tests -v` passe.
3. Les points concernés de la checklist [docs/TESTING.md](docs/TESTING.md) ont été vérifiés dans Painter et Krita.
4. Une ligne dans `CHANGELOG.md` (section « Non publié »).

En contribuant, tu acceptes que ton code soit publié sous la licence MIT du projet.
