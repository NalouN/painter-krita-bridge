# Krita Bridge — Substance 3D Painter ⇄ Krita

**English** · [Français](README.fr.md)

![Krita Bridge: your model, paint over it in Krita, get it back as a layer in Substance 3D Painter](docs/images/cover.png)

**[⬇ Download for Windows](https://github.com/NalouN/painter-krita-bridge/releases/latest/download/krita-bridge.zip)** · [Gumroad (pay what you want)](https://naloun.gumroad.com/l/kritabridge) · [Install](#install) · [How to use it](#how-to-use-it) ·
[The panels](#the-panels) · [Troubleshooting](docs/TROUBLESHOOTING.md)

**Paint in Krita and see each stroke on your model in Substance 3D Painter.**

Krita Bridge is a free, open-source plugin that connects Substance 3D Painter and Krita for paint-overs. Send your
texture (or your 3D view) to Krita, paint with your usual brushes, and Painter picks up the result as an editable
layer. No more exporting, reimporting and realigning textures by hand.

- **Live preview**. Turn on **Live** and Painter updates after each stroke, without saving. You can
  even show Painter's 3D view inside Krita.
- **Or send when you are ready.** Press Ctrl+S in Krita to send your paint in full resolution.
- **Your usual Krita brushes and layers.** Every visible layer is sent; the reference layers are left out.
- **Non-destructive.** Your paint arrives as its own fill layer with a mask, and each send updates it.
- **Paint on the texture or on the model.** Blending modes such as Color and Multiply are supported.
- **Generators in Painter.** One click adds a hand-painted base from your baked maps, or turns your Base Color into Roughness or relief.
- **One-click install, no account, nothing online.** Free, including for commercial work.

> **Need to select an object in Krita?** Try [Object Select](https://github.com/NalouN/krita-object-select), by the same author: draw a rough
> selection, and it fits the object in one click.

![Demo of Live, with simulated brush strokes: a face painted in Krita appears stroke by stroke on the model in Substance 3D Painter](docs/images/demo.gif)

*The UV guide stays visible here to make the demo easier to follow. In the plugin, it is hidden while **Live** is on.*

| Mode | What it does | Status |
|---|---|---|
| **UV Paint Over** | Opens the Base Color, Roughness or Normal and the UV wireframe in Krita; your paint comes back as a masked fill layer | ✅ Working (no UDIM). Normal is new |
| **3D View Paint Over** | Captures the 3D view, you paint its Base Color or Roughness, the plugin projects it onto the UVs of each texture set | ✅ Working (no UDIM) |
| **Paintover material** | Adds a hand-painted base from your baked maps, with 28 presets, ready to paint over | ✅ New |
| **Roughness from Base Color** | Turns your Base Color into Roughness, and follows your changes | ✅ New |
| **Normal from Base Color** | Creates relief in the Normal channel from your Base Color and your baked maps, without Krita | ✅ New (no UDIM) |
| **Apply a mirror** | Copies a 3D view paint-over to the other side of the model | ✅ New (no UDIM) |

## Install

You need Windows 10/11, Substance 3D Painter **12.2** and Krita **5.3** from [krita.org](https://krita.org/en/download/).
Painter 11 may work but is untested. Painter 10 and older, Krita 6 and the Microsoft Store version of Krita are not supported.

1. **[Download krita-bridge.zip](https://github.com/NalouN/painter-krita-bridge/releases/latest/download/krita-bridge.zip)** (about 13 MB)
   and extract it (right-click > *Extract All*).
2. Close Painter and Krita.
3. Double-click **`Install.bat`**.

That's it. Open a project in Painter and the *Krita Bridge* panel is there. If it is hidden, use
*Window > Views > Krita Bridge*.

The interface is in English, or in French if Windows is in French.

The installer enables the plugin in both apps, finds Krita and adds numpy, which the 3D view and the normal generator need. Everything is in the
zip, so it works offline. You can delete the extracted folder afterwards.

- **Windows shows a blue warning?** The file is not signed. Click *More info > Run anyway*. The script is readable:
  [install.ps1](https://github.com/NalouN/painter-krita-bridge/blob/main/install.ps1).
- **Update:** download the [latest version](https://github.com/NalouN/painter-krita-bridge/releases/latest) and run `Install.bat` again.
  The Painter panel shows your version, and an orange **(!)** when a new one is available.
- **Uninstall:** double-click `Uninstall.bat`. Your Painter projects are not changed.

## How to use it

![Three steps: send from Painter, paint in Krita, get your paint back as a masked fill layer with Live or Ctrl+S](docs/images/steps.png)

### UV Paint Over

![Krita with the texture of the model open, the Krita Bridge panel on the right, and Painter's 3D view shown live on the left](docs/images/screenshot-uv.png)

*The texture in Krita, with Painter's 3D view next to it (**Show the Painter view**). The model in these screenshots is the Jade Toad sample from Painter, with demo paint.*

1. In Painter, select the texture set, choose the **Channel** (Base Color, Roughness or Normal) and click **UV** under *Paint in Krita*.
2. Krita opens with a `Paint 1` layer ready to paint on. Add as many layers as you like: **every visible layer is
   sent**, except the reference layers (`UV Guide` and `Base Color (Painter)`,
   `Roughness (Painter)` or `Normal (Painter)`). Inside the `PaintOver` group, everything visible is sent, whatever its name.
3. Click **Live** in the Krita panel to see each stroke in Painter as you paint. Or press **Ctrl+S**, or
   click **Send to Painter**, when you are ready.
4. A **Krita Paint Over** fill layer appears at the top of your stack in Painter. Each new send updates it.

**Live:** Painter updates after each stroke, without saving. It is a 1K or 2K preview, and
the UV guide is hidden meanwhile. In the 3D view, the first stroke takes a second or two longer. Click **Live** again or press **Ctrl+S** to send the full
resolution, always before you save and close your Painter project. Closing Krita with **Live** on does it
for you: the document is sent, and saved without asking (untick *Save automatically when closing* in the panel settings, behind the gear, to be asked). If Krita stutters after each stroke, start the
session with a smaller UV *Resolution* in the Painter settings (2K or 4K instead of 8K), or choose the 1K *Preview size* in the Krita panel settings.

**Painter View:** click **Show the Painter view** in the Krita panel to see Painter's 3D view live inside
Krita. Painter can stay hidden behind Krita, but not minimized. Drag to turn the model, right-drag to move it, use the
wheel to zoom, and double-click to frame it. The camera moves in Painter too.

**Roughness:** paint in gray. Black is glossy, white is matte, and any color is converted to gray. Each channel opens
its own Krita document and comes back as its own fill layer, so you can keep both open.

**Normal (UV only):** the Krita Bridge panel in Krita shows a colored sphere. Click where the surface should face, and your brush
takes the right color: the center is flat, the top faces up, the edge is very steep. It works with any brush. With a pen
that supports tilt, you can also use Krita's *Tangent normal* brushes. To add relief on top of what is below, set a layer to *Combine
Normal*. Green always means up in Krita (OpenGL), and Painter converts it if your project uses DirectX. The baked normal is not
shown in Krita, because Painter adds it by itself: use **Live** to see the result on your model.

**Come back later:** if the texture set already has a *Krita Paint Over* layer, the **UV** button offers to
reopen its Krita document, with your layers. If you closed Krita without saving, it can recover your strokes, merged
into one layer. The **3D view** button does the same: it lists your latest 3D documents, or starts a new one for
another angle. Documents are never deleted automatically: to free some space, click
**Clean up...** in the Painter panel settings.

**Masks, filter, fill or vector layers:** the document opens as `.ora`, a format that cannot keep them. When you use one, the
plugin offers to save the document as `.kra`: accept, and everything is kept. Ctrl+S still sends your paint to Painter.

**Second screen:** in the settings of the Painter panel (gear), tick **Undock the 3D view** and Painter's 3D view opens in its own
window when a document opens in Krita. Move it to your other screen.

### 3D View Paint Over

![The 3D view of the model painted over in Krita, on separate layers, with the Krita Bridge panel](docs/images/screenshot-krita.png)

*1. The captured 3D view, painted over in Krita.*

![The same paint on the model in Substance 3D Painter, in its own folder at the top of the layer stack, with the Krita Bridge panel on the left](docs/images/screenshot-painter.png)

*2. The paint on the model in Painter, in its own folder.*

1. In Painter, frame your model in the 3D view and click **3D view** under *Paint in Krita*. The 2D/3D split works too, and
   if the 3D view is hidden, Painter switches to it by itself. Small texture sets switch to 4K for a few seconds to get a sharper capture, then
   go back to their original resolution.
2. In the Krita panel, tick **Show the alignment check**: the pink outline should match your model.
   If it doesn't, see [camera calibration](docs/CAMERA_CALIBRATION.md) (in French).
3. Paint with **Live** ticked, or press **Ctrl+S** when you are ready. Painter creates a **Krita View Paint Over** layer on each texture set you painted.
   Hidden and back-facing areas receive nothing, and grazing angles fade out.

You can move the Painter camera after the capture: the original camera is saved with the session.

**Roughness on the model:** choose *Roughness* in **Channel** before you click. Krita shows the Roughness values on your model,
without lighting, in the `Roughness (Painter)` layer: you can pick your grays from it. Hide it to see the capture.

### Paintover material

1. Bake the mesh maps (World Space Normal, Position, AO and Curvature): the light, the shadows and the edges come from them.
2. Select the texture set and click **Paintover material**. A **Paintover** layer appears in your stack, below your Krita paint, and
   covers the layers under it.
3. In Painter's *Properties*, choose a **Preset** (wood, stone, metal, cloth, leather, skin, crystal...), then your colors. The first
   slider goes from grayscale to color, to set your values first.
4. Paint over it with the **UV** or **3D view** button.

Each click adds a new layer: add masks to mix several presets, such as wood and metal.

### Roughness from Base Color

1. Select the texture set and click **Roughness from Base Color**. A layer with this name appears in your stack.
2. Adjust it in Painter's *Properties*: **Roughness** (glossier or more matte), **Contrast**, **Invert** (by default, light colors are
   matte), and the **Min** and **Max** values.

It follows every change to the Base Color of the layers below it, without another click. New Base Color paint from Krita goes below it by
itself. If you add a layer above it, move it below for the Roughness to follow it. Click the button again to find the layer and its settings.

### Normal from Base Color

![The Normal from Base Color window next to the model in Painter: the painted spots, spirals and scales now have relief](docs/images/screenshot-normal.png)

1. In Painter, select the texture set and click **Normal from Base Color...**. Krita is not needed.
2. Adjust the relief while looking at the preview:
   - **Preset**: a starting point (subtle, wood, scratched metal, cloth). Then adjust the sliders.
   - **Intensity**: how deep the painted details are. Light details are raised, dark ones are dug in
     (tick **Dark details are raised** for the opposite).
   - **Detail size**: only grain and scratches on the left, larger shapes too on the right.
   - **Ignore the noise**: flattens the small variations of the Base Color. **Soften**: rounds the edges of the details.
   - **Edges** and **Cavities**: raise the edges and dig the cavities, from the baked Curvature and AO.
   - **Ignore the painted shading**: shadows and light you painted from the baked maps do not become relief.
   - **Live preview on the model**: the relief also shows in Painter while you adjust it. You can turn around the model with the window
     open. This preview is limited to 1K: the final layer is sharper.

   In the window, zoom with the wheel, drag to move, and drag the yellow dot to move the light. Hold **Before** to hide the relief.
   When you zoom in, the visible part is computed in full resolution.
3. Click **Create the layer**, or **Cancel** to put everything back as before. A **Normal from Base Color** layer appears in your stack, in the Normal channel only. Click the button
   again to change it: the window opens with the settings of this layer, even after you close the project, and the same layer is
   updated.

Bake your mesh maps first: it also works without them, but only from the Base Color. The layer does not follow your later changes to
the Base Color: click the button again. To retouch the result by hand, choose *Normal* in **Channel** and click **UV**: your
paint stays above the generated relief.

### Apply a mirror

Paint one side of the model in the 3D view, then get the same paint on the other side, even if it was hidden in your view.

1. Send your 3D view paint-over to Painter as usual (Ctrl+S in Krita).
2. In Painter, click **Apply a mirror...** and choose the paint-over by its date.

If you grouped several paint-overs in a folder of your own, choose this folder at the top of the list: they are all mirrored at once, into
a single folder placed right below yours, in the same order. Paint-overs you have hidden are left out.

A single paint-over gets its own folder, such as *Krita 3D View - mirror (2026-12-23 13:47)*, placed below your original paint. Hide or delete it
at any time. It does not follow your next strokes: click the button again to update it.

- **Direction**: *Automatic* finds how the two sides face each other. Choose X, Y or Z if the paint lands on the wrong side.
- Both sides need about the same shape, but not the same UVs or polygons. A part that exists on one side only can leave a gap.
- If both sides share the same UVs, your paint is already on both: there is nothing to add.
- Text and logos are reversed on the other side.

### Folders in Painter

Each Krita document gets its own folder in Painter, such as *Krita 3D View (2026-12-23 13:47)*. Rename it, color it (right-click),
move it or collapse it: the next sends still go there. Keep its blending mode on *Passthrough*, otherwise modes such as Color no
longer act on the layers below.

### Blending modes

Each layer with a blending mode (Color, Multiply...) becomes its own fill layer in Painter, using the matching mode on your
real texture: if you change the layers below it in Painter, the effect follows. The result can look slightly different from
Krita, and each of these layers makes sending slower.

Painter and Krita do not mix colors the same way. One or two layers named *match Krita* are added on top when needed, to
get the look you see in Krita. They are based on the texture you had when opening Krita: hide them if you change it a lot.
In the 3D view, Krita mixes your paint with the lit image, while Painter mixes it with the texture: a difference can remain.

**UV:** with a filter layer, a layer style, inherited alpha or a mode Painter does not have, Painter receives what you see in
Krita instead, limited to the areas you painted.

**3D view:** this is not possible, because what you see includes the lighting of the capture. A mode Painter does not have
is applied as Normal. A filter layer works when there are only Normal layers below it; otherwise it is skipped, and *Live* always
skips it.

## The panels

### In Painter

<img src="docs/images/panel-painter.png" width="446" alt="The Krita Bridge panel in Substance 3D Painter, with numbered controls">

| | Control | What it does |
|---|---|---|
| 1 | **Channel** | The channel you paint, in UV and in the 3D view: Base Color or Roughness, or Normal in UV |
| 2 | **UV** | Opens the texture of the selected texture set in Krita, with its UVs (hidden at first, see 5) |
| 3 | **3D view** | Captures the 3D view and opens it in Krita |
| 4 | **Paintover material** | Adds a hand-painted base from the baked maps, to paint over |
| 5 | **Roughness from Base Color** | Adds a filter that turns the Base Color into Roughness |
| 6 | **Normal from Base Color...** | Creates relief from the Base Color and the baked maps, in the Normal channel |
| 7 | **Apply a mirror...** | Copies a 3D view paint-over to the other side of the model |
| 8 | **Resolution** (UV) | Size of the Krita document. Choose 2K or 4K if Krita feels slow |
| 9 | **Scale** (3D view) | Size of the Krita document compared to the viewport. 2x or more lets you paint finer than the screen |
| 10 | **Texture (capture)** | Raises smaller texture sets to 4K during the capture, for a sharper image. *Current* leaves them as they are |
| 11 | **Projection (Ctrl+S)** | Largest size of the image projected onto the model. 4K or 2K is several times faster, with less detail if you raise the texture set resolution afterwards |
| 12 | **Location** | Where `krita.exe` is. Usually found for you |
| 13 | **Documents** | Opens the folder with your Krita documents, and shows its size. **Clean up...** frees some space |
| 14 | **Status and version** | What the plugin is doing. Errors are explained in orange below the buttons. An orange **(!)** next to the version means an update is available: click it to download |
| 15 | **Settings** (gear) | Shows or hides settings 8 to 13. The defaults work for most projects |

### In Krita

The panel changes with the document: UV on the left, Normal in the middle, 3D view on the right. If you closed it, use
*Settings > Dockers > Krita Bridge*.

<img src="docs/images/panel-krita.png" width="1142" alt="The Krita Bridge panel in Krita, for a UV document, a Normal document and for a 3D view document, with numbered controls">

| | Control | What it does |
|---|---|---|
| 1 | **Linked document** | The mode, and in UV the Painter texture set this document belongs to |
| 2 | **Send to Painter** | Sends your visible layers now |
| 3 | **Live** | Updates Painter after each stroke with a smaller preview. Click it again to stop and send the full resolution |
| 4 | **Show the UV guide / the mesh / the alignment check** | Shows or hides the guides. They are never sent to Painter |
| 5 | **Show the Painter view** | Opens or closes a second panel with Painter's 3D view, live |
| 6 | **Send automatically with Ctrl+S** | Each save also sends your paint. Untick it to save without sending |
| 7 | **Preview size** | Size of the Live preview: 1K is faster, 2K is sharper |
| 8 | **Save automatically when closing** | With Live, closing Krita saves the document without asking |
| 9 | **Status** | When your paint was last sent, or what went wrong |
| 10 | **Settings** (gear) | Shows or hides settings 6 to 8 |
| 11 | **Sphere** (Normal) | Click where the surface should face: your brush takes the right color |

## Current limits

- Base Color, Roughness and Normal only. The Normal can only be painted in UV. No UDIM.
- The Krita document must stay in 8-bit RGBA.
- Windows only.
- The Painter project file grows with each new send, because Painter keeps the previous images. When your paint is final,
  use *File > Remove unused resources* in Painter, then save. This removes every unused resource, including your own.
- Krita documents can take 100 MB or more each in 8K, and are never deleted automatically.

Ideas for later: other channels (height, metallic...), UDIM, macOS and Linux.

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

- [Object Select](https://github.com/NalouN/krita-object-select): clean object selections and masks in Krita, by the same
  author.

## Author

Made by **Jeremy Roman**, 3D artist at **Nosense Studio**: [naloun.com](https://www.naloun.com/) ·
[Gumroad](https://naloun.gumroad.com/)

Find it useful? A star on GitHub, a tip on [Gumroad](https://naloun.gumroad.com/l/kritabridge) or some feedback (bugs, ideas, tests on other versions) all help.

## License

[MIT](LICENSE) © Jeremy Roman. Free, including for commercial work.

Independent, unofficial project, not affiliated with Adobe or the Krita Foundation. Substance 3D Painter is a
trademark of Adobe. Krita is a trademark of the Stichting Krita Foundation.
