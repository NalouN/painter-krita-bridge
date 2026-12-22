# Krita Bridge — Substance 3D Painter ⇄ Krita

**English** · [Français](README.fr.md)

![Krita Bridge: your model, paint over it in Krita, get it back as a layer in Substance 3D Painter](docs/images/cover.png)

**[⬇ Download for Windows](https://github.com/NalouN/painter-krita-bridge/releases/latest/download/krita-bridge.zip)** · [Install](#install) · [How to use it](#how-to-use-it) ·
[Troubleshooting](docs/TROUBLESHOOTING.md)

**Paint in Krita, get your paint-over back in Substance 3D Painter with Ctrl+S.**

Krita Bridge is a free, open-source plugin that connects Substance 3D Painter and Krita for paint-overs. Send your
texture (or your 3D view) to Krita, paint with your usual brushes, and Painter picks up the result as an editable
layer. No more exporting, reimporting and realigning textures by hand.

- **Your usual Krita brushes and layers.** Every visible layer is sent; the reference layers are left out.
- **Non-destructive.** Your paint arrives as its own fill layer with a mask, and each save updates it.
- **Paint on the texture or on the model.** Blending modes such as Color and Multiply are supported.
- **One-click install, no account, nothing online.** Free, including for commercial work.

<!-- Add a screenshot or GIF here: Painter on the left, Krita on the right, then the layer showing up. -->

| Mode | What it does | Status |
|---|---|---|
| **UV Paint Over** | Opens the Base Color and UV wireframe in Krita; your paint comes back as a masked fill layer | ✅ Working (Base Color, no UDIM) |
| **3D View Paint Over** | Captures the 3D view, you paint over it, the plugin projects it onto the UVs of each texture set | 🧪 Experimental |

## Install

You need Windows 10/11, Substance 3D Painter **12.2** and Krita **5.3**. Other versions are untested.

1. **[Download krita-bridge.zip](https://github.com/NalouN/painter-krita-bridge/releases/latest/download/krita-bridge.zip)** (about 13 MB)
   and extract it (right-click > *Extract All*).
2. Close Painter and Krita.
3. Double-click **`Install.bat`**.

That's it. Open a project in Painter and the *Krita Bridge* panel is there. If it is hidden, use
*Window > Views > Krita Bridge*.

The interface is in English, or in French if Windows is in French.

The installer enables the plugin in both apps, finds Krita and adds numpy, which the 3D view needs. Everything is in the
zip, so it works offline. You can delete the extracted folder afterwards.

- **Windows shows a blue warning?** The file is not signed. Click *More info > Run anyway*. The script is readable:
  [install.ps1](https://github.com/NalouN/painter-krita-bridge/blob/main/install.ps1).
- **Update:** download the [latest version](https://github.com/NalouN/painter-krita-bridge/releases/latest) and run `Install.bat` again.
  The Painter panel shows your version, and an orange **(!)** when a new one is available.
- **Uninstall:** double-click `Uninstall.bat`. Your Painter projects are not changed.

## How to use it

![Three steps: send from Painter, paint in Krita, press Ctrl+S to get your paint back as a masked fill layer](docs/images/steps.png)

### UV Paint Over

1. In Painter, select the texture set and click **UV Paint Over → Krita**.
2. Krita opens with a `Paint 1` layer ready to paint on. Add as many layers as you like: **every visible layer is
   sent**, except the reference layers (`UV Guide` and `Base Color (Painter)`).
3. Press **Ctrl+S**, or click **Send to Painter** in the Krita panel.
4. A **Krita Paint Over** fill layer appears at the top of your stack in Painter. Each new save updates it.

### 3D View Paint Over

1. In Painter, switch to the **3D view only** (no 2D/3D split), frame your model and click
   **3D View Paint Over → Krita**. Small texture sets switch to 4K for a few seconds to get a sharper capture, then
   go back to their original resolution.
2. In the Krita panel, tick **Show the alignment check**: the pink outline should match your model.
   If it doesn't, see [camera calibration](docs/CAMERA_CALIBRATION.md) (in French).
3. Paint, then press **Ctrl+S**. Painter creates a **Krita View Paint Over** layer on each texture set you painted.
   Hidden and back-facing areas receive nothing, and grazing angles fade out.

You can move the Painter camera after the capture: the original camera is saved with the session.

### Blending modes

- **UV:** Painter receives what you see in Krita, limited to the areas you painted.
- **3D view:** each layer with a blending mode (Color, Multiply...) becomes its own fill layer in Painter, using the
  matching mode on your real Base Color. The result can look slightly different from Krita, and each of these layers
  makes sending slower.

## Current limits

- Base Color only, no UDIM.
- The Krita document must stay in 8-bit RGBA.
- Windows only.
- Sessions are stored in `%TEMP%\KritaBridge`: copy the `.ora` file elsewhere if you want to keep it.

Ideas for later: other channels (roughness, normal...), UDIM, macOS and Linux.

## How it works

Painter exports the texture (or captures the 3D view), builds a layered OpenRaster file and opens it in Krita. When
you save, the Krita plugin sends your layers back over a local connection (127.0.0.1, protected by a session token).
Your images stay on your computer. The only online request is a check for a new version on GitHub, at most once a day.

## Help and documentation

Something not working? Start with [Troubleshooting](docs/TROUBLESHOOTING.md), or open an
[issue](https://github.com/NalouN/painter-krita-bridge/issues) in English or French.

The technical docs are in French for now: [camera calibration](docs/CAMERA_CALIBRATION.md), [architecture](docs/ARCHITECTURE.md),
[protocol](docs/PROTOCOL.md), [testing](docs/TESTING.md).
In English: [troubleshooting](docs/TROUBLESHOOTING.md), [contributing and dev tools](CONTRIBUTING.md), [changelog](CHANGELOG.md).

## Related projects

- [painter-plugin-KRITA-tools](https://github.com/Happyrobot33/painter-plugin-KRITA-tools): exports from Painter to
  Krita (one .kra per channel), one way only.
- [Blender Layer](https://github.com/Yuntokon/BlenderLayer): brings Blender's 3D view into Krita with reprojection.

## Author

Made by **Jeremy Roman**, 3D artist at **Nosense Studio**: [naloun.com](https://www.naloun.com/) ·
[Gumroad](https://naloun.gumroad.com/)

Find it useful? A star on GitHub, a tip on Gumroad or some feedback (bugs, ideas, tests on other versions) all help.

## License

[MIT](LICENSE) © Jeremy Roman. Free, including for commercial work.

Independent, unofficial project, not affiliated with Adobe or the Krita Foundation. Substance 3D Painter is a
trademark of Adobe. Krita is a trademark of the Stichting Krita Foundation.
