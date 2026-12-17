# file: plate_model.py
"""Where is each VisiView acquisition on the 96-well plate? (2026-12-06; no GUI imports, tested headless.)

The VisiView files carry no plate field. Two things do carry it (checked 2026-12-06, internal test):
  - the name typed at acquisition: A1-org1, c41_sg1 ... (row letter + column; digits after the column = field number within the well, user 2026-12-06)
  - the absolute stage X / Y (um) of every position, which lies on a 9 mm grid (stage Y grows with the row letter, like the picture y axis)
Plate = ibidi ib89626 with SQUARE wells (user 2026-12-06: "most probably"; geometry from the CQ1 plate file MP_ibidi_ib89626_12x8.xml):
12 x 8, pitch 9 mm, well 7.4 mm, A1 centre 14.50 mm from the left / 11.30 mm from the top of a 127.76 x 85.48 mm plate.
The plate is NOT at the same stage place in every session (A1 origin from x -78.7 to -16.6 mm), so the origin is fitted per SESSION
(= a run of <AcquisitionDate> with no gap > 3 h; a folder can hold two sessions):
the pitch is fixed, the origin is the median over the named acquisitions. An acquisition named C12 (column 12, or C1 + sample 2?) is
read as the candidate that lies nearest to the session's grid. Unnamed acquisitions (e.g. BF1, scan3 ...) are placed by their
position (nearest well of their session's grid) and marked 'position'. A session with < 2 named wells is 'weak'; with none the plate is
assumed centred on the stage zero (EXPECT_X0 / EXPECT_Y0), which 5 of the fitted sessions agree with within 3 mm.
Input: visiview_data.Dataset.keys (KeyInfo: sample, sg, stage_xy, times, voxel, size_yx), the same in zip and unzipped mode.
"""
from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

PITCH_UM = 9000.0
HALF_UM = 3700.0                 # square well 7.4 mm
ROWS, COLS = 8, 12
EXPECT_X0 = -(127.76 / 2 - 14.50) * 1000      # A1 centre if the stage zero is the plate centre (-49 380 um)
EXPECT_Y0 = -(85.48 / 2 - 11.30) * 1000       # (-31 440 um); stage Y grows with the row letter
SESSION_GAP_H = 3.0
USABLE_MIN_NAMED = 3
USABLE_MIN_INSIDE = 0.8
PLATE_TEXT = "ibidi ib89626, square wells (assumed)"

_NAME_RE = re.compile(r"^([A-Ha-h])0*(\d+)")


def name_candidates(sample: str) -> List[Tuple[int, int]]:
    """(row, col) readings of a typed name: 'C41' -> [C4], 'C12' -> [C1, C12], 'BF1' -> [].
    After the column at most ONE field digit 1-9 may follow, so 'd90test' and 'd120_org1' (days) are not wells."""
    m = _NAME_RE.match((sample or "").strip())
    if not m:
        return []
    row, digits = ord(m.group(1).upper()) - 64, m.group(2)
    return [(row, int(digits[:k])) for k in range(1, len(digits) + 1)
            if 1 <= int(digits[:k]) <= COLS and re.fullmatch(r"[1-9]?", digits[k:])]


def well_label(rc: Tuple[int, int]) -> str:
    return f"{chr(64 + rc[0])}{rc[1]}"


@dataclass
class Acq:
    well_no: int                               # visiview_data well = acquisition number in the folder
    label: str                                 # "C41 sg1"
    sample: str
    sg: Optional[int]
    fields: Dict[int, Tuple[float, float]] = field(default_factory=dict)   # position number s -> stage (x, y) um
    footprint_um: Tuple[float, float] = (0.0, 0.0)                         # (w, h) of one field
    time: Optional[datetime] = None
    objective: str = ""
    cands: List[Tuple[int, int]] = field(default_factory=list)
    session: int = 0
    rc: Optional[Tuple[int, int]] = None       # assigned (row, col)
    how: str = "unplaced"                      # name | position | name, off its well | position (name says D5) | outside every well | unplaced
    off_um: float = float("nan")               # distance of the mean position from the centre of the assigned well

    @property
    def mean_xy(self) -> Optional[Tuple[float, float]]:
        if not self.fields:
            return None
        return (statistics.fmean(x for x, _ in self.fields.values()), statistics.fmean(y for _, y in self.fields.values()))


@dataclass
class SessionFit:
    id: int
    start: Optional[datetime]
    end: Optional[datetime]
    x0: float
    y0: float
    n_acq: int
    n_named: int
    n_wells: int
    kind: str              # "fitted" | "weak" (one named well) | "assumed" (no named acquisition: plate centred on the stage zero)

    def centre(self, rc: Tuple[int, int]) -> Tuple[float, float]:
        return self.x0 + (rc[1] - 1) * PITCH_UM, self.y0 + (rc[0] - 1) * PITCH_UM

    @property
    def label(self) -> str:
        t = self.start.strftime("%Y-%m-%d %H:%M") if self.start else "no time"
        return f"S{self.id + 1} {t}"


@dataclass
class PlateModel:
    acqs: List[Acq]
    sessions: List[SessionFit]
    wells: Dict[Tuple[int, int], List[Acq]]
    unplaced: List[Acq]
    usable: bool
    reason: str
    n_named: int = 0
    n_named_inside: int = 0

    def session_of(self, a: Acq) -> SessionFit:
        return self.sessions[a.session]

    def doubt(self, a: Acq) -> str:
        """Why the well of this acquisition is less certain, or "" (review B11, 2026-12-07). The grid of a session is placed
        from its typed names: with one named well a typing slip shifts the whole session, with none the plate is guessed."""
        kind = self.sessions[a.session].kind
        return {"weak": "grid from one well only", "assumed": "no named well: grid guessed"}.get(kind, "")

    def field_xy(self, a: Acq, s: int) -> Tuple[float, float]:
        """Stage position of field s relative to the centre of the well its acquisition is assigned to (um, y down)."""
        cx, cy = self.session_of(a).centre(a.rc)
        x, y = a.fields[s]
        return x - cx, y - cy


def acquisitions_from_dataset(ds) -> List[Acq]:
    """Group visiview_data KeyInfo by acquisition number."""
    by: Dict[int, Acq] = {}
    for (w, s), ki in sorted(ds.keys.items()):
        a = by.get(w)
        if a is None:
            a = by[w] = Acq(w, ki.sample + (f" sg{ki.sg}" if ki.sg is not None else ""), ki.sample, ki.sg,
                            objective=ki.objective or "", cands=name_candidates(ki.sample))
        if ki.stage_xy and None not in ki.stage_xy:
            a.fields[s] = (float(ki.stage_xy[0]), float(ki.stage_xy[1]))
        if ki.voxel and ki.size_yx and a.footprint_um == (0.0, 0.0):
            a.footprint_um = (ki.size_yx[1] * ki.voxel[2], ki.size_yx[0] * ki.voxel[1])
        if ki.times:
            t = min(ki.times.values())
            a.time = t if a.time is None else min(a.time, t)
    return [by[w] for w in sorted(by)]


def split_sessions(acqs: List[Acq], gap_h: float = SESSION_GAP_H) -> int:
    """Sets Acq.session: new session after a gap > gap_h (not at midnight: a run over midnight is one session).
    Acquisitions without a time join session 0."""
    sid, last = -1, None
    for a in sorted((a for a in acqs if a.time), key=lambda a: a.time):
        if last is None or (a.time - last).total_seconds() > gap_h * 3600:
            sid += 1
        a.session, last = sid, a.time
    for a in acqs:
        if not a.time:
            a.session = 0
    return max(sid, 0) + 1


def _fit_origin(anchors: List[Acq]) -> Tuple[float, float, Dict[int, Tuple[int, int]]]:
    pool = [a for a in anchors if len(a.cands) == 1] or anchors
    x0 = statistics.median(a.mean_xy[0] - (a.cands[0][1] - 1) * PITCH_UM for a in pool)
    y0 = statistics.median(a.mean_xy[1] - (a.cands[0][0] - 1) * PITCH_UM for a in pool)
    choice: Dict[int, Tuple[int, int]] = {}
    for _ in range(3):   # ambiguous names: the reading nearest the grid; then refit with everything
        choice = {a.well_no: min(a.cands, key=lambda rc, a=a: math.hypot(a.mean_xy[0] - (x0 + (rc[1] - 1) * PITCH_UM),
                                                                         a.mean_xy[1] - (y0 + (rc[0] - 1) * PITCH_UM)))
                  for a in anchors}
        x0 = statistics.median(a.mean_xy[0] - (choice[a.well_no][1] - 1) * PITCH_UM for a in anchors)
        y0 = statistics.median(a.mean_xy[1] - (choice[a.well_no][0] - 1) * PITCH_UM for a in anchors)
    return x0, y0, choice


def build_model(ds) -> PlateModel:
    """Plate model of one opened folder (visiview_data.Dataset)."""
    acqs = acquisitions_from_dataset(ds)
    n_sess = split_sessions(acqs)
    sessions: List[SessionFit] = []
    for sid in range(n_sess):
        members = [a for a in acqs if a.session == sid]
        times = [a.time for a in members if a.time]
        anchors = [a for a in members if a.cands and a.fields]
        if anchors:
            x0, y0, choice = _fit_origin(anchors)
            wells = {choice[a.well_no] for a in anchors}
            kind = "fitted" if len(wells) >= 2 else "weak"
        else:
            x0, y0, choice, wells, kind = EXPECT_X0, EXPECT_Y0, {}, set(), "assumed"
        sf = SessionFit(sid, min(times) if times else None, max(times) if times else None, x0, y0, len(members), len(anchors),
                        len(wells), kind)
        sessions.append(sf)
        for a in members:
            if not a.fields:
                a.rc, a.how = None, "unplaced"
                continue
            mx, my = a.mean_xy
            # the stage position decides the well (user 2026-12-07: "we have to go via stage positions"). The typed names are used
            # only to place the grid on the stage (_fit_origin, per session); a name that points elsewhere is kept as a note.
            c, r = round((mx - x0) / PITCH_UM) + 1, round((my - y0) / PITCH_UM) + 1
            named = choice.get(a.well_no)
            if not (1 <= r <= ROWS and 1 <= c <= COLS):
                a.rc, a.how = None, "outside every well"
                continue
            cx, cy = sf.centre((r, c))
            a.rc, a.off_um = (r, c), math.hypot(mx - cx, my - cy)
            inside = abs(mx - cx) <= HALF_UM and abs(my - cy) <= HALF_UM
            if named is None:
                a.how = "position" if inside else "outside every well"
            elif named == (r, c):
                a.how = "name" if inside else "name, off its well"   # nearest well = named well, but outside its square
            else:
                a.how = f"position (name says {well_label(named)})"
    wells_map: Dict[Tuple[int, int], List[Acq]] = {}
    for a in acqs:
        if a.rc is not None and (a.how in ("name", "position", "name, off its well") or a.how.startswith("position (name says")):
            wells_map.setdefault(a.rc, []).append(a)
    named = [a for a in acqs if a.cands and a.fields]
    inside = sum(1 for a in named if a.how == "name")
    if len(named) < USABLE_MIN_NAMED:
        usable, reason = False, (f"only {len(named)} of {len(acqs)} acquisitions in this folder are named like a well (A1 ... H12) and have a "
                                 f"stage position (need {USABLE_MIN_NAMED}): this does not look like a well plate")
    elif inside / len(named) < USABLE_MIN_INSIDE:
        usable, reason = False, (f"only {inside} of {len(named)} acquisitions named like a well lie inside that well on the fitted "
                                 f"{PLATE_TEXT} grid (need {USABLE_MIN_INSIDE:.0%}): the names do not follow a 9 mm grid here")
    else:
        usable, reason = True, f"{inside} of {len(named)} named acquisitions lie inside their well"
    return PlateModel(acqs, sessions, wells_map, [a for a in acqs if a.rc is None or a.how == "outside every well" or a.how == "unplaced"],
                      usable, reason, len(named), inside)
