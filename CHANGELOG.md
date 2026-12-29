# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

## 0.7.0 - 2026-12-29

### Added
- *Apply a mirror*, in Painter: choose a 3D view paint-over by its date, and it is copied to the other side of the model, in its own folder.
  Choose one of your own folders to mirror all the paint-overs inside it at once. The direction is found automatically. Both sides do not need the same UVs or polygons.

## 0.6.0 - 2026-12-28

### Changed
- New Krita panel, with the same look as the Painter panel: blocks, icons and a colored *Send to Painter* button. *Live* is now a button
  next to it, and *Send automatically with Ctrl+S*, *Preview size* and *Save automatically when closing* open with the gear at the bottom.
  The panel follows light and dark Krita themes.
- The Krita panel can be made much narrower and shorter: long texts are cut with "...", and the panel scrolls when it lacks height.
  As a floating window, it takes the height of its content.
- *Normal from Base Color*: new window. Zoom and move in the preview (sharp in full resolution), move the light, look at the normal map or
  the Base Color, and hold *Before* to compare. The window can be resized, values can be typed, and there are presets and a *Reset* button.
  *Ignore the noise* and *Soften* give a cleaner relief, and edges and cavities have their own sliders. Existing layers keep their relief.
- *Live* is faster: after a stroke, only what changed is read, computed and projected. The larger the document and the more you have
  painted, the bigger the difference, in UV and in the 3D view. Krita is also blocked for a shorter time, and layers with blending
  modes no longer block Painter while their colors are matched.

- *3D view*: Ctrl+S reaches Painter much faster. In our test (a 1K texture set projected in 8K), Painter prepared the images in 6 seconds
  instead of 32, with the same result.
- *3D view*: new *Projection (Ctrl+S)* setting in Painter. Choose 4K or 2K for even faster sends, with less detail kept for larger exports.
- *UV*: Painter imports the images from Krita as they are when their size already matches, about 0.4 seconds faster in 4K.

### Fixed
- *3D view*: when two painted parts share the same UVs, Ctrl+S could mix their colors in patches. One color now wins, as in *Live*.
- *3D view*: a very small stroke at the edge of a polygon could show in *Live* and be missing after Ctrl+S.
- *3D view*: another window in front of Painter (a browser, a chat...) could end up in the capture sent to Krita. The plugin now captures
  Painter's own window, so you can switch to another app while you wait.

## 0.5.0 - 2026-12-28

### Added
- UV: paint the Normal channel. Choose *Normal* in *Channel*, then pick directions on the new sphere in the Krita panel, with any brush.
  Works with *Live*, with the *Combine Normal* blending mode, and with OpenGL and DirectX projects.
- *Paintover material*: adds a hand-painted base from the baked maps, with 28 presets (wood, stone, metal, cloth, skin...), to paint
  over. Krita is not needed.
- *Roughness from Base Color*: adds a filter that turns the Base Color into Roughness and follows your changes. New Base Color
  paint from Krita goes below it. Krita is not needed.
- *Normal from Base Color*: creates relief in the Normal channel from the Base Color and the baked maps (AO, Curvature), with a
  live preview on the model. Shading painted from the baked maps can be ignored. Krita is not needed.
  Each layer keeps its settings in the project: click the button again to edit it.

### Changed
- New Painter panel: the buttons are in two blocks, *Paint in Krita* and *Generate in Painter*, with icons. *UV Paint Over → Krita* and
  *3D View Paint Over → Krita* are now the *UV* and *3D view* buttons, and the settings open with the gear at the bottom.
  As a floating window, the panel takes the height of its content when it opens.

## 0.4.1 - 2026-12-26

### Changed
- *Live*, the *Painter View* and *3D View Paint Over* are no longer experimental. The 3D view projection was checked in
  Painter 12.2 with perspective cameras: several fields of view, tilted, in wide and tall views.

## 0.4.0 - 2026-12-25

### Added
- Painter layers are grouped in one folder per Krita document, named with its type and date, e.g. *Krita 3D View (2026-12-23
  13:47)*. You can rename, color, move or collapse the folder: it is reused by the next sends. Documents that already have layers in
  Painter keep them where they are.
- 3D view: *Live* (experimental) shows each stroke on the model, as in UV. *Save automatically when closing* works there too.
- 3D view: paint the Roughness. Krita shows its values on your model, without lighting, so you can pick your grays.
- 3D view: *3D View Paint Over* offers to reopen your latest 3D documents, and can recover strokes that were not saved in Krita.

### Changed
- *3D View Paint Over* no longer needs the 3D view alone: with the 2D/3D split, only the 3D side is captured. If the 3D view is
  hidden, or Painter is in Baking or Rendering mode, Painter switches to the 3D view by itself.
- *UV channel* is now *Channel*, and applies to both Paint Over buttons.
- *Undock with UV Paint Over* is now *Undock the 3D view*, and also works with *3D View Paint Over*.
- 3D view: the opacity, visibility and blending mode you set in Painter stay with the right layer when you reorder, add or hide
  Krita layers.
- 3D view: a filter layer above Normal layers is now sent even if other layers have blending modes.
- The download is about 5 MB smaller: the zip has a short `README.txt` (English and French) instead of the full documentation,
  which stays on GitHub.

### Fixed
- A send from Krita no longer fails with `The project is locked` while Painter is saving the project: it is applied right after.
- Recovering strokes a second time could overwrite the Krita document you had saved. Recovered documents now always get a new name.
- Krita: everything visible in the `PaintOver` group is now sent, whatever the layer names. A painted copy of a reference layer
  that kept its name, e.g. `Base Color (Painter)`, was silently left out.
- 3D view: layers with blending modes (*Color*, *Multiply*...) now mix in Painter the way they do in Krita, with the same *match
  Krita* layers as in UV and *Live*. For a document opened before this version, delete its *Krita View Paint Over* layers in
  Painter, then send again.

## 0.3.4 - 2026-12-22

### Added
- The Painter panel shows when a send from Krita is being received, received or failed (*Live* previews excluded).

### Changed
- Sending no longer freezes Krita until Painter has finished: mostly just reading the document does, and you can keep painting
  while the rest runs in the background. If you close the document or Krita meanwhile, it waits for the send to finish.
- Painter prepares the images, 3D view projection included, in the background: it only freezes to import them and update the
  layers. You can keep working in Painter during a long projection.
- Images are written much faster in both programs. They are identical, in slightly larger files.

### Fixed
- Painter could fail to save the project, then crash, while a Krita window opened from Painter was still open: Krita was
  keeping the project file locked.
- UV and *Live*: layers with blending modes now look the same in Painter as in Krita. The two programs mix colors
  differently (soft edges, *Saturation*, *Color*...), so one or two *match Krita* layers are added on top when needed. They
  are based on the texture the Krita document was opened with. Roughness needs no such layer.
- UV and *Live*: when you reorder, add or hide Krita layers with blending modes, the opacity, visibility and blending mode
  you set in Painter now stay with the right layer. Layers that keep their order are left in place, effects included.
- Krita's *Inverse Subtract* blending mode now uses *Linear Burn* in Painter, which gives the same result. Painter's own
  *Inverse Subtract* is a different effect.
- The buttons of the window shown when a Krita document already exists are no longer cut off in Painter.
- The *Painter View* panel in Krita reconnects by itself when Painter restarts on another port and you reopen the document
  from Painter.
- *Save automatically when closing* works again after a failed save, once the document has been saved.
- 3D view: an image Painter cannot read now gives a clear message.

## 0.3.3 - 2026-12-22

### Changed
- UV and *Live*: each layer with a blending mode (Multiply, Color...) becomes its own fill layer in Painter, with the
  matching mode. It now acts on the current texture, including the changes you make below it in Painter. The result can look
  slightly different from Krita. Modes Painter does not have are still sent as seen in Krita, with a message.

### Fixed
- UV and *Live*: soft brush edges no longer keep a thin outline of the old texture when you change the layers below in
  Painter. Painter now blends the edges itself, so very soft strokes can look slightly different from Krita. Documents
  using filter layers, layer styles or inherited alpha are still sent as seen in Krita, old texture included.

## 0.3.2 - 2026-12-22

### Added
- Krita offers to save as `.kra` when the document has masks, or filter, fill, vector, clone or file layers, which `.ora`
  cannot keep.
- The installer warns about Painter 10 or older, Krita 6 and the Microsoft Store version of Krita.
- A reminder, every 10 sends, on how to reduce the size of the Painter project.

### Fixed
- Closing Krita with *Live* no longer loses masks and filter layers: the document is saved as `.kra` when needed, unless you
  already declined.
- The Painter panel no longer fails to load when Windows reserves its usual ports (Hyper-V, WSL, Docker).
- Sending the same paint again no longer adds images to the Painter project.

## 0.3.1 - 2026-12-22

### Added
- Painter panel settings: *Clean up...* deletes previews, images already sent and Krita's backup copies, and removes
  documents you opened without painting. It can also move old Krita documents to the Recycle Bin.

## 0.3.0 - 2026-12-22

### Added
- **Roughness** (UV only): choose *UV channel* in the Painter panel to paint the Roughness in gray instead of the Base
  Color. It comes back as its own fill layer, *Krita Paint Over (Roughness)*.
- **Live** (experimental, UV only): tick it in the Krita panel to update Painter after each stroke, with a 1K or 2K
  preview. Ctrl+S, or unticking Live, sends the full resolution.
- **Painter View** (experimental): a Krita panel showing Painter's 3D view live, even when Painter is hidden behind
  Krita. Open it with *Show the Painter view* in the Krita Bridge panel. Turn, move, zoom and frame the model with the
  mouse or the pen.
- *UV Paint Over* offers to reopen the Krita document of an existing *Krita Paint Over* layer, or shows Krita if it is
  already open.
- If you closed Krita without saving, *UV Paint Over* can recover your strokes from what Painter received, merged into
  one layer.
- Krita documents are now kept in a permanent folder instead of the Windows temporary folder. Existing ones are moved
  the next time Painter starts. Open the folder, and see its size, from the Painter panel settings.
- Closing Krita, or the document, with *Live* ticked sends the full resolution to Painter and saves the document. Untick
  *Save automatically when closing* in the Krita panel to be asked instead.
- The UV guide is hidden when the document opens. Tick *Show the UV guide* in the Krita panel to see it.
- Painter panel settings: *Undock with UV Paint Over* opens the 3D view in its own window, for a second screen.
- The 3D view is found when it is undocked from Painter, for *3D View Paint Over* and the Painter View.

## 0.2.0 - 2026-12-22

### Added
- The Painter panel shows the plugin version, and an orange **(!)** with a download link when an update is available
  (checked on GitHub at most once a day).
- If Krita is not found, the Painter panel asks for `krita.exe` right away.
- Krita panel: checkboxes show or hide the UV guide, or the mesh and the alignment check in 3D view.

### Changed
- Simpler Painter panel: the settings are grouped in a collapsible *Settings* section, with the status and version on
  one line at the bottom. Errors are shown in full below the buttons.
- Clearer Krita panel: it shows which texture set the document is linked to, when it was last sent, and errors in
  orange. Documents that do not come from Painter get a short explanation instead of a disabled button.
- 3D view: the alignment check is hidden by default. Tick it in the Krita panel when you need it.

### Fixed
- 3D view: paint is no longer lost on parts that share the same UVs (symmetry, duplicated pieces). The visible, painted
  side now wins.
- UV: the UV guide no longer misses lines when an island touches the edge of the 0-1 square.
- UV: opening an 8K document in Krita is several seconds faster.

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
