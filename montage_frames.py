# file: montage_frames.py
"""Montage frames picked in the CQ1 Stack Browser (no GUI imports): one dict per picked view, and the CSV.

A frame is exactly what was on screen: field, time point, Z plane or MIP, area (zoom), channels, colours and the
min / max each channel was shown with, plus the files it was read from -- enough to rebuild the panel from the raw
data. The columns follow the browser's crop CSV where they mean the same (dataset, well, field, timepoint, name, y0,
x0, z0, z1, file, shown_channels, crop_arg). The browser renders no montage; that is left to the figure script.

Dict keys of a frame: dataset, well, field, t, z (0 = MIP, else the 1-based plane), n_z, y0, x0, h, w (full-resolution
pixels), zoomed, um (µm per pixel or None), channels [int], names, colors, locked (bool), ranges {channel: (lo, hi)},
plow, phigh, files {channel: [path | (stack, page)]}, stack (stack file or ""), note, order (order of picking),
tones {channel: (curve, value)} (optional, missing = linear; added 2026-11-27),
smooth {channel: Gaussian sigma in camera pixels} (optional, missing = none; added 2026-11-30),
focus (first, last) 1-based Z of the in-focus planes a MIP was made of, or None (= all planes; added 2026-11-28),
clean None, or the dict of the 'clean' filters as applied on screen (added 2026-11-28, see stack_browser.clean_record).
files = the planes the picture was made of (the in-focus ones only, when focus is set); [] = that channel was blank.

Rebuilding a panel from a CSV row so that it equals the screen (checked by internal test):
  1. per channel: maximum over the planes in `source_files` (the whole image, not yet cut to the area), then, where
     `smooth_sigma_px` is above 0, cq1map.pretty.gaussian with that sigma (camera pixels);
  2. if `clean` is not empty: block-average by clean["display_step"], then cq1map.pretty.clean with
     clean["um_per_displayed_px"] and CleanSettings(bg_um, sigma_px[channel], 99.8, sharpen, sharpen_sigma_px);
     channels in clean["not_cleaned"] (brightfield) are not filtered;
  3. cut the area (y0, x0, height_px, width_px; after step 2 divide them by display_step, whole-number division);
  4. contrast_min_max, then tone, then colours.
  Without clean, steps 1, 3, 4 work at full resolution. With clean, filtering at another binning than display_step gives
  a slightly different picture (the filters are measured in displayed pixels).
"""
from __future__ import annotations

import csv
import json
from typing import Dict, List

from visiview_data import format_elapsed   # was `from cq1_data import format_elapsed`

COLUMNS = ["dataset", "well", "field", "timepoint", "name", "z", "y0", "x0", "height_px", "width_px", "height_um",
           "width_um", "um_per_px", "z0", "z1", "file", "shown_channels", "crop_arg", "channel_names", "colors",
           "contrast", "contrast_min_max", "low_percent", "high_percent", "elapsed_s", "acquired", "time_label",
           "time_source", "area", "source_files", "note", "set_warning", "picked_order", "tone", "projection", "clean",
           "smooth_sigma_px"]
# "projection", "clean" (added 2026-11-28, last): what the planes are, and the 'clean' filters as JSON ("" = off). For
# a MIP of in-focus planes z0 / z1 / crop_arg and source_files name those planes only.
# "tone" (added 2026-11-27, last so older readers keep their columns): curve per channel applied after min / max,
# e.g. "C1=gamma:0.6;C2=linear:1" (gamma: n ** value; asinh: asinh(value n) / asinh(value); n = 0..1 after min / max).
# "smooth_sigma_px" (added 2026-11-30, last): per shown channel the Gaussian sigma in camera pixels applied to the
# full-resolution plane (after any projection) before everything else, e.g. "C1=0;C2=1" (0 = none).


def _tone(f: dict, c: int):
    t = (f.get("tones") or {}).get(c)
    return ("linear", 1.0) if not t else (t[0], float(t[1]))


def _clean_key(f: dict) -> str:
    cl = f.get("clean")
    return "" if not cl else json.dumps({k: cl[k] for k in ("bg_um", "sigma_px", "sharpen", "sharpen_sigma_px",
                                                            "display_step")}, sort_keys=True)


def projection(f: dict) -> str:
    if f["z"] != 0:
        return f"plane Z {f['z']} of {f['n_z']}"
    if f.get("focus") and f.get("zman"):
        return f"maximum of the chosen planes Z {f['focus'][0]}-{f['focus'][1]} of {f['n_z']}"
    if f.get("focus"):
        return f"maximum of the in-focus planes Z {f['focus'][0]}-{f['focus'][1]} of {f['n_z']}"
    return f"maximum of all {f['n_z']} planes"


def _smooth(f: dict, c: int) -> float:
    return float((f.get("smooth") or {}).get(c, 0.0))


def identity(f: dict) -> tuple:
    """What makes a frame the same pick: the view (field, T, Z / MIP); each view is kept at most once."""
    return f["well"], f["field"], f["t"], f["z"]


def ordered(frames: List[dict]) -> List[dict]:
    """Panel order: by well, field, time point, then Z (the MIP first) -- not the order of picking."""
    return sorted(frames, key=identity)


def warnings(frames: List[dict]) -> List[str]:
    """What would make the panels of one montage not comparable (empty = one area, one contrast, same channels)."""
    out: List[str] = []
    if len(frames) < 1:
        return out
    n_free = sum(1 for f in frames if not f["locked"])
    if n_free:
        out.append(f"contrast not locked in {n_free} frame(s) (each scaled on its own): brightness not comparable")
    if len({tuple(f["channels"]) for f in frames}) > 1:
        out.append("different channels between frames")
    changed = []
    for c in sorted({c for f in frames for c in f["channels"]}):
        have = [f for f in frames if c in f["channels"]]
        if len({tuple(round(v, 3) for v in f["ranges"][c]) for f in have if f["locked"] and c in f["ranges"]}) > 1:
            changed.append(f"C{c}")
        if len({f["colors"][f["channels"].index(c)] for f in have}) > 1:
            out.append(f"C{c} has different colours between frames")
    if changed:
        out.append("locked contrast differs between frames (" + ", ".join(changed) + ")")
    tone_diff = [f"C{c}" for c in sorted({c for f in frames for c in f["channels"]})
                 if len({_tone(f, c) for f in frames if c in f["channels"]}) > 1]
    if tone_diff:
        out.append("tone curve (gamma / asinh) differs between frames (" + ", ".join(tone_diff) + ")")
    if len({_clean_key(f) for f in frames}) > 1:
        out.append("'clean' differs between frames (on / off, filter sizes or screen binning)")
    mips = [f for f in frames if f["z"] == 0]
    windows = {tuple(f["focus"]) if f.get("focus") else None for f in mips}
    if len(windows) > 1:
        if any(f.get("zman") for f in mips):
            out.append("the MIPs of the frames use different planes")
        elif None in windows:
            out.append("some MIP frames use all planes, others the in-focus planes only")
        else:
            out.append("in-focus planes differ between frames ("
                       + ", ".join(f"Z {a}-{b}" for a, b in sorted(windows)) + ")")
    smooth_diff = [f"C{c}" for c in sorted({c for f in frames for c in f["channels"]})
                   if len({_smooth(f, c) for f in frames if c in f["channels"]}) > 1]
    if smooth_diff:
        out.append("smoothing differs between frames (" + ", ".join(smooth_diff) + ")")
    sizes = sorted({(f["w"], f["h"]) for f in frames})
    if len(sizes) > 1:
        out.append("area sizes differ (" + ", ".join(f"{w} x {h} px" for w, h in sizes) + ")")
    else:   # positions are compared within one image only: different fields are zoomed at different places on purpose
        places: dict = {}
        for f in frames:
            places.setdefault((f["well"], f["field"]), set()).add((f["y0"], f["x0"]))
        if any(len(p) > 1 for p in places.values()):
            out.append("same area size, but its position differs between frames of one image")
    if len({round(f["um"], 6) for f in frames if f["um"]}) > 1:
        out.append("pixel size differs between frames")
    return out


def rows(frames: List[dict], times: Dict[tuple, tuple]) -> List[dict]:
    """CSV rows in panel order. `times`: (well, field) -> the result of cq1_data.time_points for that field."""
    frames = ordered(frames)
    warn = "; ".join(warnings(frames))
    out = []
    for i, f in enumerate(frames, start=1):
        um = f["um"]
        z0, z1 = (0, f["n_z"]) if f["z"] == 0 else (f["z"] - 1, f["z"])
        if f["z"] == 0 and f.get("focus"):
            z0, z1 = f["focus"][0] - 1, f["focus"][1]
        elapsed, clock, source = times.get((f["well"], f["field"]), (None, None, "no time information found"))
        t = f["t"]
        if elapsed and len(elapsed) < 2:   # one time point: "elapsed 0" means nothing; keep only a real clock time
            elapsed, source = None, source if clock else "single time point"
        el = elapsed.get(t) if elapsed else None
        label = ""
        if el is not None:
            label = format_elapsed(el, max(elapsed.values())) + ("" if clock else " (nominal)")
        chans = f["channels"]
        out.append(dict(
            dataset=f["dataset"], well=f["well"], field=f["field"], timepoint=t, name=f"M{i}",
            z=f["z"] or "MIP", y0=f["y0"], x0=f["x0"], height_px=f["h"], width_px=f["w"],
            height_um=f"{f['h'] * um:.2f}" if um else "", width_um=f"{f['w'] * um:.2f}" if um else "",
            um_per_px=f"{um:.6g}" if um else "", z0=z0, z1=z1, file=f["stack"],
            shown_channels="+".join(f"C{c}" for c in chans),
            crop_arg=f"{z0}:{z1},{f['y0']}:{f['y0'] + f['h']},{f['x0']}:{f['x0'] + f['w']}",
            channel_names=";".join(f"C{c}={n}" for c, n in zip(chans, f["names"])),
            colors=";".join(f"C{c}={col}" for c, col in zip(chans, f["colors"])),
            contrast="locked" if f["locked"] else "per image",
            contrast_min_max=";".join(f"C{c}={f['ranges'][c][0]:.8g}:{f['ranges'][c][1]:.8g}"
                                      for c in chans if c in f["ranges"]),
            low_percent="" if f["locked"] else f"{f['plow']:g}", high_percent="" if f["locked"] else f"{f['phigh']:g}",
            elapsed_s="" if el is None else f"{el:g}",
            acquired=clock[t].isoformat(sep=" ") if clock and t in clock else "", time_label=label,
            time_source=source, area="zoomed" if f["zoomed"] else "whole",
            source_files=json.dumps({f"C{c}": f["files"].get(c, []) for c in chans}, ensure_ascii=False),
            note=f["note"], set_warning=warn, picked_order=f["order"],
            tone=";".join(f"C{c}={_tone(f, c)[0]}:{_tone(f, c)[1]:g}" for c in chans),
            projection=projection(f), clean=json.dumps(f["clean"]) if f.get("clean") else "",
            smooth_sigma_px=";".join(f"C{c}={_smooth(f, c):g}" for c in chans)))
    return out


def write_csv(path: str, frames: List[dict], times: Dict[tuple, tuple]) -> int:
    data = rows(frames, times)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=COLUMNS)
        wr.writeheader()
        wr.writerows(data)
    return len(data)
