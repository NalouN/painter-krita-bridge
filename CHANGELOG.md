# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

## 0.1.0 - 2026-12-21

First release.

### Added
- **UV Paint Over**: opens the Base Color and UV wireframe in Krita (.ora). Your paint comes back as a masked fill
  layer, updated every time you send the same session. Krita blending modes act on the Base Color.
- **3D View Paint Over** (experimental): viewport capture, alignment check, projection onto every visible texture set
  (hidden areas skipped, grazing angles faded). Works with perspective and orthographic cameras.
- 3D view: Krita blending modes (Color, Multiply, Overlay...) are kept. Each of these layers becomes a Painter fill
  layer with the matching mode. Layers removed in Krita are removed in Painter too.
- 3D view: temporary switch to 4K during the capture, and a 1x to 4x larger Krita document.
- Krita: every visible layer is sent, inside or outside the `PaintOver` group. Only reference layers are excluded.
- Krita panel with manual sending or automatic sending on save (Ctrl+S). It shows up by itself the first time a
  Painter document is opened.
- One-click install: `Install.bat` enables the plugin in both apps, finds Krita and adds numpy. `Uninstall.bat`
  removes it all.
- Interface in English, or in French if Windows is in French.
- Local connection protected by a session token.
- Developer tools, tests for the pure Python modules, and documentation.

### Fixed
- 3D view: slight projection offset, and paint missing on parts whose UVs are outside the 0-1 square.
- UV: dark outline around semi-transparent strokes. 3D view: same fix for the edges of the paint.
- 3D view: faster projection, and paint at a texture border no longer spills onto the opposite border.
- 3D view: the mesh position saved with the capture is reused, even if the project's mesh changed since.
- 3D view: original texture set resolutions are always restored if the capture fails.
- UV: texture set names with characters Windows does not allow in file names (`:`, `/`...).
- A full disk now gives a clear error message.

### Known limits
- Base Color only, no UDIM.
- Windows only.
