# file: extras.py
"""Small additions of 2026-12-07 (user: "implement the easy things"): plate columns for the CSVs, the search text of an
image, the files of the image on screen, the per-folder montage picture and the ruler. No state of its own except Ruler."""
from __future__ import annotations

import csv
import math
import os
from typing import List, Optional, Tuple

import visiview_data as fd
import plate_model as fp

PLATE_COLS = ["plate_well", "plate_well_from", "plate_doubt", "plate_session"]   # appended at the END of existing CSVs
MONTAGE_DIR_NAME = "_montage_per_folder_v1"


def plate_row(model: Optional[fp.PlateModel], well_no: int) -> List[str]:
    """Values of PLATE_COLS for acquisition `well_no` (the CSV column `well`); empty without a usable plate fit."""
    a = next((a for a in model.acqs if a.well_no == well_no), None) if model is not None and model.usable else None
    if a is None:
        return ["", "", "", ""]
    placed = a.rc is not None and a.how not in ("outside every well", "unplaced")
    return [fp.well_label(a.rc) if placed else "", a.how, model.doubt(a), str(model.sessions[a.session].id + 1)]


def write_plate_table(fh, model: fp.PlateModel, dataset: str) -> int:
    """All acquisitions of the folder (also those on no well), one row each, sorted by well. -> number of rows."""
    wr = csv.writer(fh)
    wr.writerow(["dataset", "acquisition_no", "image", "n_fields", "first_time"] + PLATE_COLS
                + ["mm_from_well_centre", "stage_x_um", "stage_y_um"])
    rows = sorted(model.acqs, key=lambda a: (a.rc is None, a.rc or (0, 0), a.time is None, a.time or 0, a.well_no))
    for a in rows:
        xy = a.mean_xy
        wr.writerow([dataset, a.well_no, a.label, len(a.fields), a.time.strftime("%Y-%m-%d %H:%M:%S") if a.time else ""]
                    + plate_row(model, a.well_no)
                    + ["" if math.isnan(a.off_um) else f"{a.off_um / 1000:.2f}",
                       f"{xy[0]:.0f}" if xy else "", f"{xy[1]:.0f}" if xy else ""])
    return len(rows)


def matches(query: str, text: str) -> bool:
    """Every word of `query` occurs in `text` (case ignored)."""
    low = text.lower()
    words = query.lower().split()
    return bool(words) and all(w in low for w in words)


def image_files(cdict, chans) -> Tuple[List[str], str]:
    """(text lines naming the files of these channels at this time point, the file Explorer can select)."""
    lines, select = [], ""
    for c in chans:
        for _z, ref in cdict.get(c, ()):
            source, member, _page = fd.parse_ref(ref)
            if os.path.isdir(source):   # unzipped files
                line = os.path.normpath(os.path.join(source, member))
                select = select or line
            else:                       # a file inside a zip: Explorer can only select the zip
                line = f"{source} :: {member}"
                select = select or os.path.normpath(source)
            if line not in lines:
                lines.append(line)
    return lines, select


def montage_png(root: str, spec: str) -> Tuple[Optional[str], str]:
    """The overview picture of this folder made earlier (index.csv of MONTAGE_DIR_NAME). -> (path or None, why not)."""
    source, folder = fd.parse_spec(spec)
    base = os.path.join(root, MONTAGE_DIR_NAME)
    try:
        with open(os.path.join(base, "index.csv"), encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError as e:
        return None, f"the list of montage pictures cannot be read ({e})"
    wanted = (folder or "").replace("\\", "/").strip("/").lower()
    zip_name = os.path.basename(source).lower() if source.lower().endswith(".zip") else None
    for r in rows:
        if r["folder"].strip("/").lower() == wanted and (zip_name is None or r["zip"].lower() == zip_name):
            path = os.path.join(base, r["png"])
            return (path, "") if os.path.isfile(path) else (None, f"the picture is missing: {path}")
    return None, f"no montage picture was made for this folder (see {base})"


class Ruler:
    """A line drawn on the picture with its length in µm. Coordinates are those of the picture, so it follows zoom."""

    def __init__(self, ax, canvas, color: str, box_color: str):
        self.ax, self.canvas, self.color, self.box_color = ax, canvas, color, box_color
        self.start_xy: Optional[Tuple[float, float]] = None   # set while the mouse button is down
        self.artists: list = []
        self.length_um: Optional[float] = None

    def forget(self) -> None:
        """The axes were cleared: the artists are gone already."""
        self.artists, self.start_xy, self.length_um = [], None, None

    def clear(self) -> None:
        for a in self.artists:
            try:
                a.remove()
            except (ValueError, NotImplementedError):   # already removed with the axes
                pass
        self.forget()

    def press(self, x: float, y: float) -> None:
        self.clear()
        self.start_xy = (x, y)

    def drag(self, x: float, y: float, um_per_px: float) -> str:
        """Draw from the press point to (x, y). -> the length as text."""
        x0, y0 = self.start_xy
        for a in self.artists:
            a.remove()
        px = math.hypot(x - x0, y - y0)
        self.length_um = px * um_per_px
        text = f"{self.length_um:.1f} µm" if self.length_um < 1000 else f"{self.length_um / 1000:.3f} mm"
        lim = self.ax.get_xlim(), self.ax.get_ylim()
        line = self.ax.plot([x0, x], [y0, y], color=self.color, lw=1.4, marker="+", markersize=9)[0]
        label = self.ax.text((x0 + x) / 2, (y0 + y) / 2, text, color="white", fontsize=10, ha="center", va="bottom",
                             clip_on=True, bbox=dict(boxstyle="round,pad=0.25", facecolor=self.box_color, alpha=0.75,
                                                     edgecolor="none"))
        self.artists = [line, label]
        self.ax.set_xlim(lim[0])   # drawing must never change the zoom
        self.ax.set_ylim(lim[1])
        self.canvas.draw_idle()
        return text
