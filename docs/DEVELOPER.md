# For developers

[Back to the README](../README.md)

## Code map

| File | Role |
|---|---|
| `stack_browser.py` | the main window (port of the CQ1 viewer's window) |
| `visiview_data.py` | reading VisiView data in zips or folders: dataset list, companion `.ome` parsing, channel boxes, whole-file RAM cache, thumbnails, kept MIPs, placements, time stamps. No GUI imports. Same `Index` / `PlaneCache` interface as `cq1_data.py` of the CQ1 viewer |
| `tile_scan.py`, `ortho_scan.py` | stitching (measured placement per join, middle blend, optional even tiles); Ortho of a stitched scan |
| `camera_align.py` | dual camera: measured shift of camera 2 onto camera 1 |
| `plate_model.py`, `plate_window.py` | 96-well plate from typed names + stage positions (model, no GUI) and its window |
| `overview_png.py`, `overview_sharp.py` | all-images overview as one large PNG; sharper tiles when zoomed in |
| `extras.py` | find, ruler, copy path, folder montage, plate columns of the CSVs |
| `ortho_clean.py`, `pretty.py` | 'clean' in the Ortho view; the clean display (vendored from the cq1map library) |
| `video_export.py`, `play_temp.py`, `montage_frames.py` | videos, playback buffer, montage CSV |
| `ui_layout.py`, `app_icon.py`, `assets\` | window style and icon |
| `tools\read_visiview_metadata.py` | stand-alone metadata printer ([guide](VISIVIEW_METADATA.md)) |

Dataset spec: `"<zip or folder>::<folder inside it>"`; plane reference: `"<zip or folder>::<member> [page <n>]"` (a plain string,
so CSVs and notes show where a plane came from). Index: `{(well, field): {T: {C: [(Z, ref), ...]}}}` with well = acquisition
(name + sg), field = position `s`.

## Test

```
python tests/test_synthetic.py
```

Writes a made-up VisiView acquisition (dual-camera tile scan, 2 positions, 5 Z, with its `.companion.ome`, plus one
brightfield stack) twice, as a folder and as a zip, into a temporary folder, and checks:
1. both are listed and every plane is read back unchanged, with channel names, pixel size and z step from the companion;
2. the window icon and the vendored `pretty.py` are the ones in this repository;
3. (with a display) the window opens the zip, shows an image and switches MIP, Ortho, all images, clean and the next field
   without an error. Windows are placed off-screen.

Ends with `synthetic test ok`.
