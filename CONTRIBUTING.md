# Contributing

Thanks for your interest! Bug reports, tests on other versions of Painter and Krita, fixes and new features are all
welcome, in English or French.

## Reporting a bug

If you can, include:
- your Painter, Krita and Windows versions;
- the output of `python tools/bridge_doctor.py --logs 40` (check it for private file paths first);
- for the 3D view: a screenshot of Krita with the `Alignment check` layer visible.

## Setting up

Close Painter and Krita, then:

```powershell
git clone https://github.com/<you>/painter-krita-bridge
cd painter-krita-bridge
.\Install.bat
python -m pip install numpy pillow
python -m unittest discover -s tests -v
```

In a git clone, the installer links the plugin folders instead of copying them: Painter and Krita run your working
copy directly. Restart the app after a change.

To understand the code (docs in French): [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
[docs/PROTOCOL.md](docs/PROTOCOL.md).

## Developer tools

They run without Painter or Krita (Python 3 + numpy + Pillow):

```powershell
python tools/bridge_doctor.py             # install, Painter server, logs, sessions
python tools/fake_krita.py send           # simulates Krita sending to Painter (changes the open project!)
python tools/inspect_ora.py               # checks the .ora of the latest session
python tools/reproject_preview.py --session <id> --out test.png   # replays a 3D projection
python tools/render_panels.py             # redraws the panel images of the READMEs (needs both apps installed)
python tools/render_steps.py              # redraws the "three steps" images of the READMEs
python tools/make_release.py 0.1.0        # builds the zip to distribute (_dist/)
```

## Code rules

- **Painter = PySide6**, **Krita = PyQt5**: never mix them. With PySide6, use qualified enums
  (`QImage.Format.Format_ARGB32`).
- `obj_uv.py`, `ora.py`, `reproject.py`, `normal_map.py`, `storage.py`, `version.py` and `blend_modes.py` stay pure (no Qt, no app API) and are tested in `tests/`.
- Call the Painter API from the main thread. If the project is busy, use `sp.project.execute_when_not_busy`.
- UI text: write `tr("English text")` and add the French version to `FRENCH` in that plugin's `texts.py` (a test checks
  this). `KRITA_BRIDGE_LANG=en` or `fr` forces a language. Logs are in English, with the `[Krita Bridge]` prefix.
- Expected errors raise `BridgeError` with a message an artist can understand.
- A change to the protocol or to `session.json` also updates [docs/PROTOCOL.md](docs/PROTOCOL.md) and
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- `README.md` and `README.fr.md` say the same thing: update both.

## Pull requests

1. One branch per topic.
2. `python -m unittest discover -s tests -v` passes.
3. The relevant items of [docs/TESTING.md](docs/TESTING.md) were checked in Painter and Krita.
4. One line in `CHANGELOG.md` ("Unreleased" section).

By contributing, you agree that your code is released under the project's MIT license.
