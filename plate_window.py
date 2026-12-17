# file: plate_window.py
"""Plate window of the VisiView viewer (2026-12-06; layout like the CQ1 Stack Browser's plate window, chosen by user, with the
several-acquisitions-per-well design 'C' decided in the session): the 96-well plate (ibidi, square wells, ASSUMED), click a well to see
what was imaged in it, click a field to open it in the main window.

Left: plate grid (green = at least one acquisition, blue fill = well on screen, accent ring = well shown on the right, orange ring = an
acquisition named for this well that lies off it) and a table of the acquisitions of the shown well (name, fields, time, how the well was
decided, session). Right: ALL acquisitions of the shown well drawn faintly in one colour each, the table-selected one highlighted, the field
on screen in the accent colour, marked fields gold. A click picks the field under the cursor: the table-selected acquisition first, then the
one on screen, then the one with the fewest fields (so small acquisitions under a 91-position scan stay clickable). Double-click a table row
= open its first field. Wheel zooms, right-drag moves, hover = acquisition, field, stage x/y.
Data: plate_model.PlateModel (positions relative to the centre of the well the acquisition is assigned to; y downwards = the picture y
of the stitched tile scans, checked in internal test).
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional, Tuple

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

import plate_model as fp

PALETTE = ["#4c9be8", "#e8884c", "#59b36b", "#c26be0", "#e0c84c", "#4cc9c9", "#e06b8f", "#9a9a9a"]


class PlateWindow:
    def __init__(self, parent: tk.Tk, theme: dict, dark_title_bar: Callable, on_pick: Callable, on_close: Callable,
                 on_save: Optional[Callable] = None):
        self.T, self.on_pick, self.on_close = theme, on_pick, on_close
        self.model: Optional[fp.PlateModel] = None
        self.title_text = ""
        self.shown: Optional[Tuple[int, int]] = None          # (row, col) shown on the right
        self.sel_acq: Optional[int] = None                    # well_no of the table-selected acquisition
        self._cur: Optional[Tuple[int, int]] = None           # (well_no, s) on screen in the main window
        self._cur_well = None
        self._marked: set = set()
        self._pan = None
        self._sig = None
        self._drawn = None
        T = theme
        self.top = tk.Toplevel(parent)
        self.top.configure(bg=T["bg"])
        self.top.title("Plate")
        self.top.geometry("1260x760+60+60")
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.status = tk.StringVar(value="")
        ttk.Label(self.top, textvariable=self.status, style="Status.TLabel").pack(side="bottom", fill="x")
        left = tk.Frame(self.top, bg=T["bg"], width=520)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.fig_p = Figure(facecolor=T["image_bg"])
        self.ax_p = self.fig_p.add_axes([0.01, 0.01, 0.98, 0.98])
        self.cv_p = FigureCanvasTkAgg(self.fig_p, master=left)
        wp = self.cv_p.get_tk_widget()
        wp.configure(bg=T["image_bg"], highlightthickness=0, height=340)
        wp.pack(side="top", fill="x")
        st_ = ttk.Style(self.top)   # dark rows (the default Treeview is white with light text: unreadable, user 2026-12-07)
        st_.configure("Plate.Treeview", background=T["panel"], fieldbackground=T["panel"], foreground=T["fg"], rowheight=22, borderwidth=0)
        st_.map("Plate.Treeview", background=[("selected", "#2b5f9e")], foreground=[("selected", "#ffffff")])
        self.tree = ttk.Treeview(left, columns=("acq", "fields", "time", "how", "sess"), show="headings", height=9, selectmode="browse",
                                 style="Plate.Treeview")
        for c, t, w_, st in (("acq", "Acquisition", 110, True), ("fields", "Fields", 44, False), ("time", "Time", 84, False),
                             ("how", "Well from", 190, False), ("sess", "Sess.", 40, False)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w_, anchor="w", stretch=st)
        if on_save is not None:   # 2026-12-07: the table of ALL acquisitions of the folder as CSV
            ttk.Button(left, text="Save plate table (CSV)...", style="Keep.TButton", command=on_save).pack(side="bottom", fill="x")
        self.tree.pack(side="top", fill="both", expand=True, pady=(4, 0))
        self.tree.bind("<<TreeviewSelect>>", self._tree_pick)
        self.tree.bind("<Double-1>", self._tree_open)
        self.fig_f = Figure(facecolor=T["image_bg"])
        self.ax_f = self.fig_f.add_axes([0.01, 0.01, 0.98, 0.94])
        self.cv_f = FigureCanvasTkAgg(self.fig_f, master=self.top)
        wf = self.cv_f.get_tk_widget()
        wf.configure(bg=T["image_bg"], highlightthickness=0)
        wf.pack(side="left", fill="both", expand=True)
        self.cv_p.mpl_connect("button_press_event", self._press_plate)
        self.cv_p.mpl_connect("motion_notify_event", self._hover_plate)
        self.cv_f.mpl_connect("button_press_event", self._press_field)
        self.cv_f.mpl_connect("button_release_event", lambda e: setattr(self, "_pan", None))
        self.cv_f.mpl_connect("motion_notify_event", self._motion_field)
        self.cv_f.mpl_connect("scroll_event", self._scroll_field)
        dark_title_bar(self.top)

    # ---- window ----
    def close(self) -> None:
        self.top.destroy()
        self.on_close()

    def alive(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def set_model(self, model: fp.PlateModel, folder_text: str) -> None:
        self.model, self.shown, self.sel_acq, self._cur_well, self._sig, self._drawn = model, None, None, None, None, None
        self.title_text = f"Plate - {fp.PLATE_TEXT} - {folder_text}"
        self.top.title(self.title_text)

    def update(self, current: Optional[Tuple[int, int]], marked: set) -> None:
        """Called by the browser at every render: (well_no, s) on screen and the marked (well_no, s)."""
        m = self.model
        if m is None:
            return
        if (current, frozenset(marked), self.shown, self.sel_acq) == self._sig:   # Z / T scrubbing: nothing shown here changes
            return
        self._cur, self._marked = current, marked
        cur_acq = next((a for a in m.acqs if current and a.well_no == current[0]), None)
        if cur_acq is not None and cur_acq.well_no != self._cur_well:
            self._cur_well = cur_acq.well_no
            if cur_acq.rc in m.wells:
                self.shown, self.sel_acq = cur_acq.rc, cur_acq.well_no
        if self.shown is None and m.wells:
            self.shown = min(m.wells)
        self._sig = (current, frozenset(marked), self.shown, self.sel_acq)   # after the choice above
        self._fill_table()
        self._draw_plate()
        self._draw_fields(reset_view=self._drawn != self.shown)

    # ---- plate (left) ----
    def _draw_plate(self) -> None:
        T, m, ax = self.T, self.model, self.ax_p
        ax.clear()
        ax.set_axis_off()
        cur_rc = next((a.rc for a in m.acqs if self._cur and a.well_no == self._cur[0]), None)
        off = {a.rc for a in m.acqs if (a.how == "name, off its well" or a.how.startswith("position (name says")) and a.rc}
        for r in range(1, fp.ROWS + 1):
            for c in range(1, fp.COLS + 1):
                acq = m.wells.get((r, c))
                if not acq:
                    fc, ec, lw, tc = T["panel"], T["border"], 0.8, T["border"]
                else:
                    fc, ec, lw, tc = ("#2f6f43", "#bfe3c9", 1.0, T["fg"])
                    if (r, c) == cur_rc:
                        fc = "#2b5f9e"
                    if (r, c) in off:
                        ec, lw = "#f0a030", 1.8
                    if (r, c) == self.shown:
                        ec, lw = T["accent"], 3.0
                ax.add_patch(Rectangle((c - 1 - 0.42, r - 1 - 0.42), 0.84, 0.84, fc=fc, ec=ec, lw=lw))
                ax.text(c - 1, r - 1, fp.well_label((r, c)) + ("?" if acq and any(m.doubt(a) for a in acq) else ""), ha="center", va="center", fontsize=6.5, color=tc)
        ax.set_xlim(-0.6, fp.COLS - 0.4)
        ax.set_ylim(fp.ROWS - 0.4, -0.6)
        ax.set_aspect("equal")
        self.cv_p.draw_idle()

    def _well_hit(self, e):
        if e.inaxes is not self.ax_p or e.xdata is None:
            return None
        rc = (int(round(e.ydata)) + 1, int(round(e.xdata)) + 1)
        return rc if rc in self.model.wells else None

    def _press_plate(self, e) -> None:
        if self.model is None or e.button != 1:
            return
        rc = self._well_hit(e)
        if rc is not None:
            self.shown = rc
            self.sel_acq = None
            self._sig = None
            self._fill_table()
            self._draw_plate()
            self._draw_fields(reset_view=True)

    def _hover_plate(self, e) -> None:
        if self.model is None:
            return
        rc = self._well_hit(e)
        if rc is not None:
            acqs = self.model.wells[rc]
            self.status.set(f"{fp.well_label(rc)}: {len(acqs)} acquisition(s), {sum(len(a.fields) for a in acqs)} fields   "
                            + ", ".join(a.label for a in acqs[:6]) + (" ..." if len(acqs) > 6 else ""))

    # ---- table ----
    def _fill_table(self) -> None:
        m = self.model
        self.tree.delete(*self.tree.get_children())
        for a in sorted(m.wells.get(self.shown, []), key=lambda a: (a.time is None, a.time, a.well_no)):
            how = a.how if a.how != "name" else "name"
            if a.how == "name, off its well":
                how = f"name, {a.off_um / 1000:.1f} mm off"
            if m.doubt(a):
                how = f"? {how} ({m.doubt(a)})"
            self.tree.insert("", "end", iid=str(a.well_no), values=(a.label, len(a.fields), a.time.strftime("%m-%d %H:%M") if a.time else "",
                                                                    how, m.sessions[a.session].id + 1))
        if self.sel_acq is not None and self.tree.exists(str(self.sel_acq)):
            self.tree.selection_set(str(self.sel_acq))

    def _tree_pick(self, _e) -> None:
        # Tk delivers <<TreeviewSelect>> later, also for the rows this window selects itself; only a real change redraws
        # (review B7, 2026-12-07: every Z step rebuilt the whole window)
        sel = self.tree.selection()
        new = int(sel[0]) if sel else None
        if new == self.sel_acq:
            return
        self.sel_acq = new
        self._sig = None
        self._draw_fields(reset_view=False)

    def _tree_open(self, _e) -> None:
        sel = self.tree.selection()
        if sel:
            a = next(a for a in self.model.acqs if a.well_no == int(sel[0]))
            if a.fields:
                self.on_pick(a.well_no, min(a.fields))

    # ---- fields of the shown well (right) ----
    def _acqs_here(self) -> List[fp.Acq]:
        return self.model.wells.get(self.shown, [])

    def _draw_fields(self, reset_view: bool) -> None:
        T, m, ax = self.T, self.model, self.ax_f
        if self.shown is None or self.shown not in m.wells:
            return
        xlim, ylim = ax.get_xlim(), ax.get_ylim()
        ax.clear()
        ax.set_axis_off()
        H = fp.HALF_UM
        ax.add_patch(Rectangle((-H, -H), 2 * H, 2 * H, fc=T["panel"], ec=T["border"], lw=1))
        acqs = self._acqs_here()
        for i, a in enumerate(sorted(acqs, key=lambda a: -len(a.fields))):   # big scans first, small ones drawn on top
            col = PALETTE[i % len(PALETTE)]
            sel = a.well_no == self.sel_acq
            fw, fh = a.footprint_um
            for s in a.fields:
                x, y = m.field_xy(a, s)
                key = (a.well_no, s)
                ec, fc, lw, z = col, (*self._rgb(col), 0.32 if sel else 0.10), (1.5 if sel else 0.7), 2 if sel else 1
                if self._cur == key:
                    ec, fc, lw, z = T["accent"], (*self._rgb(T["accent"]), 0.55), 2.4, 4
                elif key in self._marked:
                    ec, lw, z = T["mark"], 1.8, 3
                ax.add_patch(Rectangle((x - fw / 2, y - fh / 2), fw, fh, fc=fc, ec=ec, lw=lw, zorder=z))
                if sel and len(a.fields) <= 130:
                    ax.text(x, y, str(s), ha="center", va="center", fontsize=5.5, color=T["fg"], clip_on=True, zorder=5)
        names = "   ".join(f"{a.label} ({len(a.fields)})" for a in acqs[:5]) + (" ..." if len(acqs) > 5 else "")
        ax.set_title(f"{fp.well_label(self.shown)}: {len(acqs)} acquisition(s)   {names}", color=T["fg"], fontsize=9, loc="left")
        if (not reset_view) and self._drawn == self.shown:
            ax.set_xlim(*xlim); ax.set_ylim(*ylim)
        else:
            ext = max([H] + [max(abs(m.field_xy(a, s)[0]) + a.footprint_um[0] / 2, abs(m.field_xy(a, s)[1]) + a.footprint_um[1] / 2)
                             for a in acqs for s in a.fields]) * 1.05
            ax.set_xlim(-ext, ext)
            ax.set_ylim(ext, -ext)   # y downwards: the picture y of the stitched tile scans
        ax.set_aspect("equal")
        self._drawn = self.shown
        self.cv_f.draw_idle()
        sess = sorted({m.sessions[a.session].label + f" [{m.sessions[a.session].kind}]" for a in acqs})
        self.status.set(f"Well {fp.well_label(self.shown)}: click a field = open it · table row = highlight · double-click a row = open · wheel / "
                        f"right-drag = zoom / move   |   session fit: {'; '.join(sess)}   |   plate type assumed; digit after the column = field number; ? = grid placed from one well or none")

    @staticmethod
    def _rgb(h: str):
        return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def _hits(self, e) -> List[Tuple[fp.Acq, int]]:
        out = []
        for a in self._acqs_here():
            fw, fh = a.footprint_um
            for s in a.fields:
                x, y = self.model.field_xy(a, s)
                if abs(e.xdata - x) <= fw / 2 and abs(e.ydata - y) <= fh / 2:
                    out.append((a, s))
        return out

    def _choose(self, hits: List[Tuple[fp.Acq, int]]) -> Optional[Tuple[fp.Acq, int]]:
        if not hits:
            return None
        cur_w = self._cur[0] if self._cur else None
        return min(hits, key=lambda h: (h[0].well_no != self.sel_acq, h[0].well_no != cur_w, len(h[0].fields),
                                        abs(e_dist(h[0], h[1], self.model, self._last_xy))))

    _last_xy = (0.0, 0.0)

    def _press_field(self, e) -> None:
        if self.model is None or self.shown not in self.model.wells or e.inaxes is not self.ax_f or e.xdata is None:
            return
        if e.button in (2, 3):
            self._pan = (e.xdata, e.ydata)
        elif e.button == 1:
            self._last_xy = (e.xdata, e.ydata)
            h = self._choose(self._hits(e))
            if h is not None:
                self.on_pick(h[0].well_no, h[1])

    def _motion_field(self, e) -> None:
        if self.model is None or self.shown not in self.model.wells or e.inaxes is not self.ax_f or e.xdata is None:
            return
        if self._pan is not None:
            dx, dy = self._pan[0] - e.xdata, self._pan[1] - e.ydata
            x0, x1 = self.ax_f.get_xlim()
            y1, y0 = self.ax_f.get_ylim()
            self.ax_f.set_xlim(x0 + dx, x1 + dx)
            self.ax_f.set_ylim(y1 + dy, y0 + dy)
            self.cv_f.draw_idle()
            return
        self._last_xy = (e.xdata, e.ydata)
        h = self._choose(self._hits(e))
        if h is not None:
            a, s = h
            x, y = a.fields[s]
            self.status.set(f"{a.label}  position {s}  (acquisition {a.well_no})   stage x {x:.0f}, y {y:.0f} um   "
                            f"{len(self._hits(e))} field(s) under the cursor; a click opens this one")

    def _scroll_field(self, e) -> None:
        if self.model is None or e.inaxes is not self.ax_f or e.xdata is None:
            return
        k = 0.8 if e.button == "up" else 1.25
        x0, x1 = self.ax_f.get_xlim()
        y1, y0 = self.ax_f.get_ylim()
        self.ax_f.set_xlim(e.xdata - (e.xdata - x0) * k, e.xdata + (x1 - e.xdata) * k)
        self.ax_f.set_ylim(e.ydata + (y1 - e.ydata) * k, e.ydata - (e.ydata - y0) * k)
        self.cv_f.draw_idle()


def e_dist(a: fp.Acq, s: int, model: fp.PlateModel, xy: Tuple[float, float]) -> float:
    """Distance of the click to the centre of field s of acquisition a (tie-break among equal choices)."""
    x, y = model.field_xy(a, s)
    return ((x - xy[0]) ** 2 + (y - xy[1]) ** 2) ** 0.5
