# User guide

[Back to the README](../README.md)

The viewer opens data written by **VisiView** (Visitron): stacks with a `.companion.ome` and their `.ome.tif` files, and
single `.tif` snaps (MetaMorph / STK tags). It reads them **inside zip archives** (nothing is extracted) or from **plain folders**. Images are
read into memory; the data are never changed. The window is a port of the
[Yokogawa CQ1 viewer](https://github.com/mschrmschr/yokogawa-cq1-viewer), so most of the window, keys and exports are the same.

**Contents:** [1 Start](#1-start) · [2 What you can open](#2-what-you-can-open) · [3 The window](#3-the-window) ·
[4 Keys and mouse](#4-keys-and-mouse) · [5 Views](#5-views) · [6 Channels, contrast, clean](#6-channels-contrast-clean) ·
[7 Tile scans](#7-tile-scans-stitched-view) · [8 Time series and videos](#8-time-series-and-videos) ·
[9 Marks, crops, montage frames](#9-marks-crops-montage-frames) · [10 Find, ruler, files](#10-find-ruler-files) ·
[11 Save PNG or TIFF](#11-save-png-or-tiff) · [12 Notes and the plate window](#12-notes-and-the-plate-window) ·
[13 Speed](#13-speed) · [14 Files without metadata, broken files](#14-files-without-metadata-broken-files) ·
[15 If something looks wrong](#15-if-something-looks-wrong) · [16 Files it writes](#16-files-it-writes) ·
[17 Settings](#17-settings)

## 1. Start

1. Double-click `start_viewer.bat` (or `python stack_browser.py`), or drag a zip or a data folder onto the `.bat`.
2. Without an argument the window opens empty: **Browse...** picks a zip (then a folder inside it), **Other folder...**
   picks a folder of zips or of unzipped files and lists every image folder in it (zip :: folder, number of tif files, size).
3. Double-click an image folder (or select it and press Enter). The first image appears after a few seconds.

Open one image folder directly:

```
start_viewer.bat "%USERPROFILE%\data\experiment1.zip::experiment1"
start_viewer.bat "%USERPROFILE%\data\experiment1_unzipped::experiment1"
```

Set `VISIVIEW_DATA_ROOT` to a folder to have its list open at every start (section 17).

## 2. What you can open

| You give | It shows |
|---|---|
| a folder with zips | the list of all image folders in all zips |
| one zip | the list of its image folders (one folder: opened at once) |
| a folder without zips | the unzipped files: every subfolder with `.tif` files |
| `<zip or folder>::<folder>` | that image folder |

In the list on the left:

| Entry | Means |
|---|---|
| `C41 sg1 s3` | the name typed at acquisition (`C41`), scan group `sg1`, stage position `s3` |
| `organoids2` | a file without scan group / position in its name |
| `C7.ome.tf2` | a pre-stitched file (large; not tested) |

Internally an acquisition (name + sg) is a "well" and a position `s` a "field", as in the CQ1 viewer. `*` before an entry =
you marked a view of it; `(3)` = number of marked views.

## 3. The window

![Main window with numbered control groups](images/guide_main_window.png)

*The window on a brightfield stack (single plane 4 of 6, 40x, Auto contrast, 50 µm scale bar; sample names replaced).*
**1** dataset (`zip::folder`), Browse..., Load · **2** tabs Fields / Tile scans / Time, find box, well picker, image list ·
**3** Mark and crop · **4** Montage and export · **5** Open (Other folder, Copy path, Show file, Folder montage picture) ·
**6** View · **7** Z and time · **8** Channels · **9** Brightness and contrast · **10** Image enhancement (display only) ·
**11** status line.

| Where | What |
|---|---|
| top | dataset `zip::folder` (unzipped: `root::folder`), Browse..., Load |
| left | tabs **Fields** (single images) / **Tile scans** (one line per grid, section 7) / **Time** (only images with a time course, section 8); **Mark and crop**; **Montage and export** (montage frames, Save PNG, Save video, Keep for fast reopening); **Open** (Other folder, Copy path, Show file) |
| middle | the image |
| under the image | **View**: Single image, Channels (g), Ortho (x), All images (o), Tile scan (s), Notes (d). **Z and time**: MIP over Z, Z and T sliders, Play Z / Play T, fps, loop, **only Z from / to** (section 5). **Ortho** (only in that view): thickness, Centre, Save ortho PNG |
| right | **Channels** (one row each with colour chip and **smooth σ px** box); **Brightness and contrast** (low % / high %, Auto (a), Auto T/Z, lock, follow ±, Min/Max/γ..., tone); **Image enhancement (display only)** (clean, haze size µm, align cameras, scale bar, even tiles, tile numbers, time stamp) |
| bottom | status line: what is shown, how it was made (placement, corrections), cache, marks, time source |

**Click the image once** so the keys reach it.

## 4. Keys and mouse

| Key / mouse | Action |
|---|---|
| ↑ / ↓ | previous / next image |
| ← / →, Ctrl + wheel | Z −1 / +1 |
| PgUp / PgDn | time point −1 / +1 |
| Space | single plane ↔ MIP |
| z / t | play Z / play time |
| g / o / s / x | channels view / all images / stitched tile scan / Ortho view (the same key again = single) |
| v | cycle single → channels → all images → tile scan |
| a | auto contrast (section 6), then locked |
| m | mark / unmark the view on screen |
| c / u | crop mode / undo last box |
| k / j | keep a montage frame / undo |
| e / f | save PNG or TIFF / save video |
| d | notes panel |
| w | plate window (section 12) |
| l | ruler on / off (section 10) |
| r | reset zoom |

| Mouse | All views except Ortho | Ortho view |
|---|---|---|
| wheel | zoom at the cursor | zoom into a region of XY; XZ / YZ follow it |
| left click | open the clicked tile (stitched view, all images); put / remove a box (crop mode) | move the cut lines there |
| left drag | move the image (when zoomed in) | drag the crosshair |
| right / middle drag | move the image | move the zoomed region |

## 5. Views

| View | Key | Shows |
|---|---|---|
| Single | – | the selected image, ticked channels merged, one plane or MIP |
| Channels | g | one panel per channel (grey or coloured) + merge panel |
| Ortho | x | one image, or the stitched scan on screen, as XY + XZ above + YZ to the right |
| All images | o | one small tile per image (the first time slow, section 13); click a tile to open it. Zoomed in close, the visible images are read again larger and drawn sharper. **Back to overview (o)** returns to the same zoom and place. `e` saves the overview as one large PNG (section 11) |
| Tile scan | s | all positions of the acquisition, stitched (section 7) |

### Ortho view

XY in the middle, the **XZ** section above it, the **YZ** section to its right. Lines: **green** = where XZ cuts, **red** =
where YZ cuts, **blue** = the Z plane shown in XY.

- **Move the cuts:** click or drag in XY (both cuts), in XZ (x and Z) or in YZ (y and Z). ← / → step Z. **Centre** puts
  the cuts back in the middle.
- **Zoom** (wheel) shows a region of XY at more detail; XZ / YZ cover the same range. **r** = whole image.
- **thickness** (px): each section is the maximum over that many rows / columns around the cut (1 = a single row).
- **Z to scale:** each plane is drawn z step / pixel size high. The z step comes from the stage positions of the planes
  (VisiView writes no PhysicalSizeZ). When it is unknown, 1 plane = 1 px and the status line says "not to scale".
- **clean** works here: every XY plane is cleaned and XZ / YZ are cut from the cleaned planes (`ortho_clean.py`).
- **Save ortho PNG** (or **e**) saves what is on screen at full resolution, with the cut lines, an optional scale bar and a
  `.txt` naming region, cut positions, contrast and source files.
- **Stitched tile scan:** press **x** in the Tile scan view: XY, XZ and YZ are cut from the stitched mosaic, at the
  resolution of the screen picture. The first build takes time and memory (16 tiles x 41 planes with clean: about 80 s
  and 8 GB); moving the cuts is then quick.

### MIP of a chosen Z range

Under **Z and time**: tick **only Z from [ ] to [ ]** (or **from = this plane** / **to = this plane**). With **MIP over Z**
on, the screen shows the maximum of those planes only. The range is also used by Auto, follow, Play T / Load all, the
all-images sheet, the stitched view, Save PNG and Save video, and montage frames record it. It replaces clean's in-focus
planes. Marks do not record it; **Keep for fast reopening** does not work while it is ticked.

## 6. Channels, contrast, clean

**Channels**
- **One box per laser line** plus **Brightfield**: `488 nm` (one laser at a time), `488 nm dual (cam 2)` (dual-camera
  files), `561 nm dual (cam 1)`, and so on. Dual and one-laser files get separate boxes because their brightness differs.
- **Files without a channel in their name** (single snaps) go to the box their own metadata names (`_IllumSetting_`),
  not by their file name ([how to read it](VISIVIEW_METADATA.md)).
- All boxes are ticked when a folder opens; a box is simply on or off.
- **Colours** come from the wavelength in the channel name: 405 blue, 488 green, 561 magenta, 640 cyan. Click the colour
  chip to change; the colour is kept for a channel of the same name in other folders.

**align cameras** (on by default; display only): camera 2 of dual-camera images is shifted onto camera 1 by whole camera
pixels. VisiView does not store this shift readably, so it is **measured** once per acquisition (phase correlation, weak
results rejected) and written in the status line and in PNG / video notes (`cameras aligned: camera 2 moved ...`). A small
scale difference between the cameras towards the corners (up to about 2 px) is not corrected. Thumbnails are not shifted.

**Brightfield**
- Drawn grey; in a merge with fluorescence a dim underlay.
- **clean is never applied to brightfield** (its haze removal would destroy the bright background).
- Auto on one bright tile locks that tile's range: in a stitched view a dark object can turn black.
- Stitched brightfield scans often have no measurable overlap: tiles sit at the stage positions, shading stays visible.

**Brightness**

| Control | Does |
|---|---|
| low % / high % (default 1 / 99.8) | every image is scaled by its own percentiles: brightness is **not comparable** between images |
| **Auto (a)** | per channel from the image on screen, then **locked** for all images, planes and time points. Fluorescence: minimum = the 25th percentile (the dimmest quarter turns black), maximum with 0.175 % saturated. Brightfield: its low / high % |
| **Auto T/Z** | one locked range from up to 12 time points of this image, spread evenly |
| lock | keep the current range |
| **follow ± k** | each time point gets the median range over ±k neighbours, so playback does not flicker (single view) |
| Min/Max/γ... | min, max and tone curve per channel, by hand |

**Tone curve** (non-linear; say it in a legend): **γ** or **asinh** for all channels, per channel in Min/Max/γ....

**smooth σ px** (per channel, display only; say it in a legend): Gaussian smoothing in **camera pixels**, applied to the
full-resolution image before it is scaled to the screen and before clean. Where the screen shows the image reduced (large
images, stitched view) a small σ barely shows. Never on brightfield.

**clean** (display only; say it in a legend): top-hat haze removal (radius in µm, default 25) and a mild unsharp mask.
- With MIP in the single and channels view, clean shows the MIP of the **11 in-focus planes** (most fine detail), not of
  all planes; the status line names the Z range. Save PNG preselects the same planes.
- Stitched view: clean is applied to each tile before stitching, on the MIP of all planes.
- Switching clean while the contrast is locked redoes Auto (a range made with clean does not fit the raw picture).

## 7. Tile scans (stitched view)

The **Tile scans** tab lists one line per grid (name, number of tiles). Click one to see it stitched, or press `s` on any
tile. **tile numbers (stitched)** hides s1, s2 ... on screen.

How it is stitched (the status line says it):
1. **Placement** from the stage positions, refined by measuring every overlap (cross-correlation of the full-resolution
   overlap strips, ±80 px). A join counts when 2 channels agree within 3 px, or one channel matches well; other joins get
   the typical shift of their direction. Measured once on the MIP, used for every plane and for the export, and kept on
   this computer ("placement reused").
2. **Blend:** in each overlap the image passes from one tile to the other in the middle of the overlap over 128 px.
3. **clean** (if on) is applied to each tile before blending.
4. **even tiles** (off by default): flat field estimated from the tiles, then seam levelling. It can over-brighten empty
   regions; display only, and the PNG note says so.

The first look reads every tile and measures the overlaps (a 5x4 scan with 2 channels: about 2.5 min from a network
share). Opening it again takes seconds if you pressed **Keep for fast reopening** (section 8).

If a companion marks a stage axis as inverted, the status line and Notes say so (`⚠ stage axis ...`): stitched pictures and
the plate window may then be mirrored.

## 8. Time series and videos

- **"T" in the corner of a tile** (All images, overview PNG): this image has a time course. Tab **Time** lists only those.
- T slider / PgUp / PgDn / **Play T**. For steady brightness use **Auto T/Z** or **follow ±**.
- The first loop of Play T stutters while files are read. **Load all + ▶ T** reads every time point first (what does not
  fit in memory goes into one temporary file, deleted when the viewer closes or another folder is opened), then plays
  evenly. Also in the stitched view, where the tile positions of the first time point are used for all.
- With clean + MIP, stepping by hand lets **each time point choose its own** in-focus planes; Play T and videos keep one
  window for all time points.
- Time stamp: `off`, `elapsed` since the first time point, or `date + time`, from the companion (acquisition date + plane
  DeltaT). A time point whose file is not in the companion has no stamp.
- **`f` saves a video** (single, channels or stitched view): time points (from / to / every), Z (plane, MIP, range), whole
  image or the zoomed area, size, frames/s, time stamp, scale bar, MP4 (needs `imageio-ffmpeg`) or TIFF series. A `.txt`
  beside it lists every frame's file and range. Contrast in the video: **follows each frame** unless the contrast is locked
  (follow hides bleaching: lock it to show it). Tone: **asinh 50** by default, or *as on screen*.

![Save video dialog with numbered options](images/guide_save_video.png)

*Save video dialog (made-up time course of 12 time points).* **1** time points (from / to / every) · **2** Z: one plane, MIP
of all Z or of a Z range · **3** area: zoomed area or whole image · **4** video size, smooth enlargement · **5** frames per
second · **6** time stamp · **7** scale bar · **8** contrast: fixed for the whole video or following each frame · **9** clean
(switch it on in the main window first) · **10** tone: asinh 50 or as on screen · **11** MP4 or TIFF series.

### Keep for fast reopening

Saves **MIP copies of what is on screen** on this computer, only when you press it, so that the files need not be read
again in a later session (about 3.5 MB per 2048 px tile and channel; exact copies). Pressed again on the same view, it
offers to remove them. Single Z planes, Ortho and videos of other planes still read the files.

## 9. Marks, crops, montage frames

- `m` marks exactly the view on screen (image, T, plane or MIP); **Save marks...** writes a CSV with dataset
  (`zip::folder`), well (= acquisition number), field (= position s), timepoint, z, view, file, **image** (e.g. `C41 sg1 s3`),
  **member_this_t** (the file in the zip) and the plate columns (section 12).
- **Crop picker** (`c`, single view): square boxes with a side in µm, "positive" or "empty"; CSV with `crop_arg`
  (`z0:z1,y0:y1,x0:x1`, 0-based, end exclusive).
- **Montage frames** (`k`): keep views for a figure montage; CSV with area, contrast, source planes, in-focus planes,
  clean settings and smoothing, so a figure script can rebuild the panel (how: header of `montage_frames.py`). Lock the
  contrast first.

## 10. Find, ruler, files

- **find**: type part of a name or a plate well (`c41 s2`, `d5`) and press Enter: the next matching image opens; Enter
  again = next, Shift+Enter = previous, Esc = done.
- **Ruler (l)**: drag with the left button; the length in µm is written on the line. Not in Ortho or All images.
- **Copy path**: the full path(s) of the file(s) on screen (in a zip: `zip :: file`). **Show file**: Explorer with that
  file (or the zip) selected.
- **Folder montage picture**: shows an overview picture made earlier for this folder, if one is listed in
  `<VISIVIEW_DATA_ROOT>\<montage folder>\index.csv` (`extras.py`); otherwise it says none was made.

## 11. Save PNG or TIFF

`e` (single, channels or stitched view): one Z plane, MIP of all Z or of a Z range, at full resolution or 1/2, 1/4, 1/8 (the
dialog shows the RAM needed); optional scale bar; optionally each channel as its own grey image; PNG or TIFF (Fiji reads
the µm pixel size). Channels, colours, contrast, tone, smoothing and clean are those on screen. Two differences remain:
**follow ±** is not used, and without a lock low / high % are measured on the saved size. Lock the contrast (`a`) to save
what you see. The file's description lists source, contrast, stitching method and display corrections.

![Save PNG dialog with numbered options](images/guide_save_png.png)

*Save PNG dialog of the brightfield field above.* **1** Z: selected plane, MIP of all Z or of a Z range · **2** size (full
resolution or 1/2, 1/4, 1/8; RAM needed) · **3** scale bar, with or without µm text · **4** each channel also as its own grey
image · **5** PNG or TIFF.

**Whole overview:** in **All images** press `e`: one PNG of all tiles (512 / 1024 / 2048 px each), optionally one per
channel, with a `.txt` and a `_tiles.csv`.

In the **Ortho view** `e` saves the Ortho layout (section 5).

## 12. Notes and the plate window

`d` shows the notes kept next to the images (names of empty `.txt` files, short `.txt` texts), the objective and pixel
sizes. VisiView stores **no sample or treatment information**: only what was typed into file or folder names.

**Plate window** (`w`, button "Plate (w)"): VisiView stores no plate field either. The viewer places each acquisition on a
**96-well plate** (8 x 12, pitch 9 mm, square wells 7.4 mm as in ibidi ib89626: **assumed, not read from the files**) from
the name typed at acquisition (`C4`, `C41` = well C4, field 1) and the stage position, with one fit per session
(acquisitions without a gap > 3 h). **The stage position decides the well**; names only place the grid. Click a well to see
its acquisitions and fields, click a field to open it. `?` behind a well = that session's grid rests on one named well
only, or was guessed. The button is off, with a reason, when fewer than 3 named acquisitions lie inside their named well.
**Save plate table (CSV)...** writes one row per acquisition. Marks and crops CSVs end with `plate_well`,
`plate_well_from`, `plate_doubt`, `plate_session`.

## 13. Speed

The `.tif` files are deflate-compressed inside the zips: a plane cannot be read alone, so the **whole file** is read once
(a 343 MB stack of 41 planes: about 3 s from a network share). Then Z and contrast are instant. What you will probably look at
next is read ahead. Unzipped files are also read whole.

| Action | Time (network share, 2026) |
|---|---|
| open a folder | 1-5 s |
| first view of an image | 1-3 s per channel |
| Z step, channels view of a loaded image | ~0.3 s |
| stitched 5x4 scan, 2 channels, MIP, first time | ~140 s |
| the same, again later, after **Keep for fast reopening** | a few s |
| all-images sheet, 69 images x 2 channels | ~70 s first time, ~17 s next time |

RAM: up to 40 % of the free memory (status line "cache"); the oldest files are dropped first.

## 14. Files without metadata, broken files

- Files without a companion `.ome` show one plane until opened; the first view reads the file and shows all its planes
  (remembered on this computer). Their pixel size is unknown unless the file states it: no scale bar.
- Broken files are named in the status line ("⚠ cannot be read").

## 15. If something looks wrong

| You see | Reason / what to do |
|---|---|
| keys do nothing | click the image once |
| window closes at once | start with `start_viewer.bat` |
| a grid is not stitched | open it from the **Tile scans** tab, or press `s` |
| long wait, "reading up to n file(s)" | the files are read whole (section 13); for images you open often: **Keep for fast reopening** |
| images differ in brightness | lock the contrast (`a`, or Auto T/Z) |
| faint signal gone after **a** | Auto turns the dimmest quarter black: lower the minimum in **Min/Max/γ...** |
| smooth σ shows almost no effect | σ is in camera pixels and the screen shows the image reduced: use a larger σ |
| tile lines in the stitched view | switch **clean** on (section 7) |
| saved PNG looks different from the screen | "MIP of all Z" instead of the in-focus planes, follow ± on, or no lock (section 11) |
| Ortho says "not to scale" / no scale bar | z step / pixel size of this file unknown |
| with clean, structures appear or vanish between time points | each time point shows its own in-focus planes; Play T / video keep them |
| no time stamp at some T | that file is not in the companion |

## 16. Files it writes

| File | Where |
|---|---|
| marks / crop / montage / plate CSVs, PNG / TIFF (+ `.txt`), videos (+ `.txt`) | where you choose |
| thumbnails (256 px per file read) | `%LOCALAPPDATA%\visitron-visiview-viewer\thumbs\` (max. 3 GB) |
| planes of files without companion | `%LOCALAPPDATA%\visitron-visiview-viewer\member_info\` (tiny) |
| MIP copies **you ask for** (Keep for fast reopening) | `%LOCALAPPDATA%\visitron-visiview-viewer\kept_mips\` (no limit; removed with the button or by you) |
| measured tile placements | `%LOCALAPPDATA%\visitron-visiview-viewer\placement\` (tiny) |
| automatic MIP copies | off; only with `VISIVIEW_MIP_DISK_MB` > 0: `%LOCALAPPDATA%\visitron-visiview-viewer\mips\` |
| one temporary file (**Load all + ▶ T**, only when too big for memory) | the system temp folder; deleted when the viewer closes or another folder is opened |

All `%LOCALAPPDATA%` folders (on other systems: the home folder) are safe to delete. Nothing is written into or next to the
data unless you choose such a place in a save dialog. A zip or file that changes (size or date) is read again.

## 17. Settings

Environment variables, set before starting (e.g. `set VISIVIEW_STORE_MB=8000`, then run the `.bat`):

| Variable | Effect |
|---|---|
| `VISIVIEW_DATA_ROOT` | folder whose image folders are listed at the start (zips or unzipped files) |
| `VISIVIEW_PYTHON` | the `python.exe` that `start_viewer.bat` uses |
| `VISIVIEW_STORE_MB` | RAM for files read (default 40 % of free RAM, 1-32 GB) |
| `VISIVIEW_LITE=1` | small memory use, 2 read threads |
| `VISIVIEW_IO_THREADS` | parallel file reads (default 8 with >= 32 GB RAM, else 6; lite 2) |
| `VISIVIEW_THUMB_MB` | limit of the thumbnail folder (default 3000) |
| `VISIVIEW_MIP_DISK_MB` | automatic MIP copies on this computer, with this size limit in MB (default 0 = off) |
| `VISIVIEW_PLACE_PROCS=0` | measure tile joins in threads instead of worker processes |
| `VISIVIEW_LOCAL_CACHE=off` | nothing written on this computer (no thumbnails, placements or MIP copies) |
| `VISIVIEW_FFMPEG` | an ffmpeg with libx264 for MP4 videos (else the one of `imageio-ffmpeg`) |
