# Troubleshooting

**English** · [Français](TROUBLESHOOTING.fr.md)

Messages appear in French if Windows is in French, in English otherwise. Logs are always in English:
Painter `%LOCALAPPDATA%\Adobe\Adobe Substance 3D Painter\log.txt`, Krita `%LOCALAPPDATA%\krita.log`.

If you have Python and the source code, `python tools/bridge_doctor.py` checks the install, tests whether Painter
answers, and shows the latest `[Krita Bridge]` log lines and session.

## Installing

| Symptom | Cause / fix |
|---|---|
| `Install.bat` can't find its files | The zip is not extracted: right-click > *Extract All*, then run it from the extracted folder. |
| Blue Windows warning | The file is not signed: *More info > Run anyway*. |
| "Close Substance 3D Painter and Krita" | Settings can only be changed while both apps are closed: save, close them, then continue. |
| `krita_bridge` missing from Painter's *Python* menu | Run `Install.bat` again, then restart Painter. |
| `krita_bridge` listed but unchecked | Check it in the *Python* menu: Painter remembers it. |
| No panel in Painter | *Window > Views > Krita Bridge*. |
| No panel in Krita | *Python Plugin Manager* > check *Krita Bridge*, **restart Krita**, then *Settings > Dockers*. |
| "This folder already exists and was not created by this installer" | A `krita_bridge` folder was copied by hand: delete it, then run `Install.bat` again. |
| `Substance 3D Painter … is too old` / `This plugin needs Substance 3D Painter 11 or later` | Update Painter. The plugin is tested on 12.2. |
| `Krita … is not supported yet` / `This plugin needs Krita 5` | Krita 6 uses another version of Qt. Install Krita 5.3 from krita.org; then choose its `krita.exe` in the Painter panel if needed. |
| `Krita … is untested` | Only a warning. Update to Krita 5.3 if something does not work. |
| `Krita from the Microsoft Store is not supported` | It keeps its settings and plugins in a separate folder. Install the free version from krita.org, then run `Install.bat` again. |
| `No free port` in the Painter log, and no panel | Windows refused every local connection. Restart the computer, then check your firewall or antivirus. |
| Code changes have no effect | Painter and Krita keep the code in memory: restart them. |

## In Painter (panel status)

| Message | Cause / fix |
|---|---|
| `Krita was not found` / `Invalid path to Krita` | Click *Choose krita.exe* in the panel (or the gear, then *Location*, `...` button). |
| `UDIMs are not supported by the UV paint-over yet` | Known limit. |
| `UDIMs are not supported by the normal generator yet` | Known limit. |
| `The Normal channel can only be painted in UV` | Its colors depend on the direction of the UVs, not on the screen. Click *UV*, or choose another *Channel* for the 3D view. |
| `Not enough memory` | Windows has no memory left for the calculation. Save, close other heavy programs or lower the texture set resolution, then try again. |
| `Missing baked maps` | *Paintover material*: the light, shadows or edges that come from these maps are missing. Bake them in Painter: the layer updates by itself. *Normal from Base Color* works without them, but the relief comes from the Base Color only. Bake the mesh maps in Painter, then click the button again. |
| `A file of the plugin is missing` | The installation is incomplete. Close Painter and Krita, then run `Install.bat` again. |
| `This filter hides the Roughness you painted in Krita` | *Roughness from Base Color* was created above your painted Roughness. In the layer stack, drag the Krita folder that holds your Roughness above it. |
| The Roughness does not follow some of the Base Color | *Roughness from Base Color* only sees the layers below it. Move the others below it in the layer stack. |
| `There is no 3D view paint-over in this project yet` | *Apply a mirror* copies paint made with *3D view* and already sent to Painter. UV paint-overs cannot be mirrored. If you deleted its layer in Painter, send it again from Krita. |
| `The image of this paint-over was removed by the cleanup` | *Clean up* deleted the last image sent by Krita. Click *3D view*, reopen this document, press Ctrl+S in Krita, then click *Apply a mirror...* again. |
| `Mirror applied to 2 of 3 paint-overs` | The panel explains below the buttons why the others failed. Fix them, then click the same folder again. |
| `Nothing is painted in this paint-over` | The last image sent by Krita is empty. Paint, press Ctrl+S in Krita, then apply the mirror. |
| `The mirror is now empty` | You erased the paint, or the chosen direction has nothing to paint: the old mirror was removed. Paint again or try another *Direction*, then click *Apply a mirror...* again. |
| `There is nothing to add on the other side` | Both sides share the same UVs, so the paint is already on both. Otherwise, choose another *Direction*. |
| `Both sides of the model are not quite the same` | The mirror was applied, but some parts have no equivalent on the other side, for example with a posed character. Check the result, or try another *Direction*. |
| `The Painter project was closed or changed in the meantime` | The normal was not created. Open the project again, then click *Normal from Base Color...* again. |
| `The preview could not be computed` / `The preview on the model stopped` | *Normal from Base Color*: often a lack of memory, or a layer that Painter could not change. You can still create the layer. For the model, tick *Live preview on the model* again. If it comes back, close the window and click the button again. |
| The relief looks inverted (bumps look like holes) | *Normal from Base Color*: tick *Dark details are raised*. Painted Normal: green faces up, choose your colors on the sphere of the Krita panel. |
| `Texture set … has no Base Color channel` / `Roughness channel` / `Normal channel` | Add this channel (*Texture Set Settings*), or choose another *Channel* in the panel. |
| `No texture set has a Roughness channel` | 3D view: add the channel to at least one texture set (*Texture Set Settings*), or choose Base Color in the panel. |
| `… export failed` / `… export produced no file` | Painter could not export the channel. Check free disk space and the Painter log, then try again. |
| Roughness looks lighter or darker than in Krita, or log: `No raw color space for this image` | In Painter, select the fill layer and set the color space of its Roughness image to *Data* or *Raw*. Please report it with the log. |
| `numpy is not installed for Painter` | Close Painter and Krita, then run `Install.bat` again (with an internet connection if you downloaded the source code instead of `krita-bridge.zip`). |
| `The 3D view could not be undocked` | Your Painter version names this menu entry differently. Undock the view by hand from the layout menu above it; the session itself is open. |
| The *UV* button does not offer to reopen my Krita document | Its layer was deleted in Painter, or its folder was deleted. A new document is started. |
| `Your latest strokes were not saved in Krita` | Choose *Recover my strokes*: the document is rebuilt from what Painter received, with your strokes merged into one layer (3D view: neighboring Normal layers are merged). |
| `Painter did not answer` | Painter was closed or stayed busy for too long. If you were closing Krita, reopen the document with the same Paint Over button and press Ctrl+S. |
| `The Krita Bridge plugin was stopped in Painter` | The plugin was turned off or reloaded during the send. Turn it on again in Painter's *Python* menu, then send again. |
| `Replaced by a more recent send` | Not an error: you sent again before Painter had finished, and it uses the latest paint. |
| `Painter only has a preview of your painting` | Krita was closed while Painter was closed or busy. If Krita asks, save the document. Then reopen it with the same Paint Over button and press Ctrl+S. |
| Painter cannot save the project (`can't move project file` in its log), or crashes while saving | With version 0.3.3 or older, Krita keeps the project file locked when it was opened from Painter: update the plugin, or close Krita before saving. After a crash, look next to the project for `<project>.spp.tmpsave` and the `_autosave_` files: copy the most recent one, and rename the copy so that it ends in `.spp`. |
| `Krita could not save the document` | Disk full or folder removed. Use *File > Save As* in Krita before closing. |
| `Painter's 3D view could not be shown` | Painter could not switch to the 3D view by itself. Leave the Baking or Rendering (Iray) mode, press F2 (*3D only*), then click again. |
| `3D view not found` / wrong capture | Switch to the 3D view only (F2). The candidates are listed in the log (`3D view candidates`). |
| `Painter is minimized` | The 3D view cannot be captured while Painter is minimized. Show its window and click again: it can stay behind other windows. |
| `A capture is already in progress` | Wait for the previous capture to finish. |
| `Blending mode with no equivalent in Painter, applied as Normal` | Painter doesn't have this mode (e.g. *Erase*, *Dissolve*). Use a common one: Color, Multiply, Screen, Overlay... |
| `Painter cannot apply this blending mode` | UV: Painter doesn't have this mode (or it is a color mode on Roughness, or a mode other than Normal and *Combine Normal* on the Normal channel), so it received the paint mixed with the texture it was painted on. To follow later changes in Painter, use a common mode: Multiply, Screen, Overlay... |
| `Invalid layer list` | More than 64 layers with a blending mode: merge some in Krita. |
| Log: `Colors not matched to Krita` | Layers with blending modes were sent without color correction. 3D view: if the original Base Color is missing, delete the *Krita View Paint Over* layers in Painter, then send again. |
| Log: `Texture set … not found in the OBJ` | The material name differs from the texture set, so all UVs are drawn. Sending back still works. |
| Log: `Could not restore '…' to …` | The texture set kept the capture resolution. Set its size back in *Texture Set Settings > Size*. |
| Log: `The viewport is still changing after 45s` | The 4K update is slow, or something moves in the viewport (brush cursor, animation). The capture was taken anyway. Keep the mouse out of the viewport, or set *Settings > Texture (capture)* to "Current". |
| Log: `'…' stays at … for the capture` | Painter refused to enlarge this texture set (4K at most): captured at its current resolution. |
| Log: `The viewport did not change after switching to high resolution` | Nothing moved for 12 s, so the capture was taken as is. |
| Log: `The exported OBJ does not match the scene bounding box` | The projection may be shifted. Please report it with the log. |

## In Krita (panel status)

| Message | Cause / fix |
|---|---|
| `This document does not come from Painter` | In Painter, click *UV* or *3D view* in the Krita Bridge panel. For a session document, don't move it away from its `session.json`. |
| `This document was not opened from Substance Painter` | The document is no longer next to its `session.json`. Don't use *Save As* to another folder. |
| `The document must stay in 8-bit RGBA` | *Image > Convert Image Color Space* > RGB/Alpha, 8-bit integer. |
| `No visible layer to send` | Only the reference layers are visible: paint on another layer. |
| `Nothing to send` | Nothing is painted on a **visible** layer other than the reference layers. |
| `Could not reach Painter on port …` | Painter is closed, or the plugin restarted on another port. Start a new session from Painter. |
| `Live stopped` | A live preview failed: the reason is shown below the button. Fix it, then click *Live* again. Your painting in Krita is not affected. |
| The Krita Paint Over layer is blurry after reopening the Painter project | The project was saved with a live preview, in 1K or 2K. Send again from Krita with Ctrl+S. |
| `Painter is minimized` | Painter View panel: Windows does not draw a minimized window. Restore Painter; it can stay behind Krita. |
| Painter's brush circle shows in the Painter View | Paint a first stroke with *Live*, or send once: the plugin then selects the *Krita Paint Over* layer, which has no brush. |
| `The Painter view cannot be captured` | Painter View panel: Windows refused the capture. Click in Painter once, or restart it. |
| `Painter is busy: its view will appear` | Painter View panel: Painter is computing. Wait. |
| `Painter is not reachable` | Painter View panel: Painter is closed, or the plugin restarted on another port. Open Painter, or start a new session. |
| `Invalid camera movement` | The two plugins have different versions: run `Install.bat` again, then restart Painter and Krita. |
| `Unknown action: locate_view` or `move_view` | Painter still runs the old version of the plugin: restart Painter. |
| `This message does not match the session mode` | `session.json` was changed or copied from another session. Start a new session. |
| `The .ora format cannot keep these layers or masks` | Choose *Yes*: the document is saved as `.kra` next to the `.ora`, with all your layers. With *No*, masks and filter layers are missing when you reopen it, and fill, vector or clone layers become paint layers. |
| `Each new send makes the Painter project file bigger` | Painter keeps the images of previous sends. When your paint is final, use *File > Remove unused resources* in Painter, then save. This can't be undone, and also removes your own unused resources. |
| `Unreadable image: …` | An image sent by Krita is missing or incomplete, often because the disk is full. Free some space, then send again. |
| `Could not write …` | The disk is full, or `%LOCALAPPDATA%\KritaBridge` is read-only. Free some space (see *Cleaning up*). |
| `Invalid session token` | `session.json` no longer matches. Start a new session. |
| `This session's Painter project is no longer open` | Open the same project in Painter, then send again. |
| `The paint-over does not touch any visible surface of the mesh` | 3D view: the paint is outside the model, or the camera is off (see [camera calibration](CAMERA_CALIBRATION.md), in French). |
| `Filter layers above a layer with a blending mode were skipped` | In the 3D view, a filter only works if every layer below it is in Normal mode: move it down, or merge it into the layer below. |
| `Nothing is painted anymore` | Not an error: every layer is empty or hidden in Krita. The layers in Painter stay, but empty: show your Krita layers and send again. |
| 3D view: a filter layer is missing in *Live* | *Live* skips filter layers in the 3D view. Press Ctrl+S to see them in Painter. |
| `Unknown action: live_view_paintover` | Painter still runs the old version of the plugin: restart Painter. |

## Cleaning up

Each paint-over has its own folder, named by date, in `%LOCALAPPDATA%\KritaBridge\sessions`. It can take 100 MB or more in 8K and is
never deleted automatically. Click **Clean up...** in the Painter panel settings:

- **Working files**: previews, images already sent, Krita's backup copies, and documents you opened without painting
  (moved to the Recycle Bin). Your other documents can still be reopened.
- **Krita documents**: whole folders, moved to the Recycle Bin. Your Painter projects are not changed, but those
  documents can't be reopened unless you restore them. Documents linked to a layer of the open project are kept.

If `item(s) could not be deleted` appears, close Krita and try again. If `Painter is busy` appears, wait for the end of
the current computation.
