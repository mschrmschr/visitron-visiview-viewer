"""VisiView viewer: the Ortho view of a STITCHED tile scan (2026-12-07, feature 12; user chose layout A: Ortho follows what
is on screen). One mosaic per Z plane, built like the stitched view (same tile positions, measured once on the MIPs; each
tile block-averaged to the screen step, then 'clean', then blended in the middle of each overlap).
The Ortho picture then cuts XY / XZ / YZ out of that stack, so moving the cut lines reads nothing again.

Not applied here: 'even tiles'. Pixels of this stack = camera pixels x the screen step of the stitched view."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import tile_scan


def volumes(app, sb, grid, well: int, t: int, chans, clean_s, smooth, gen=None):
    """Worker thread. -> (pages {channel: [mosaic per Z]}, step, note, align note) or None if superseded.
    `app` = the browser (or its frozen copy for an export), `sb` = the stack_browser module. The last stack is kept."""
    keys = [(well, tl.f) for tl in grid.tiles]
    app._ensure_planes(keys, [t])
    step = tile_scan.choose_step(grid)
    sig = (app._loaded_path, well, grid.area, t, tuple(chans), repr(clean_s), repr(sorted((smooth or {}).items())),
           bool(app.align.enabled), step)
    kept = app._scan_vol.get("sig")
    if kept == sig:
        return app._scan_vol["out"]
    stacks = {c: {} for c in chans}   # channel -> {field: [refs]}
    for k in keys:
        for c in chans:
            zl = app.index.get(k, {}).get(t, {}).get(c)
            if zl:
                stacks[c][k[1]] = zl
    stacks = {c: v for c, v in stacks.items() if v}
    if not stacks:
        raise ValueError("none of this scan's tiles has the selected channels at this T")
    align_note = app._align_scan(grid, well, t, list(stacks))
    fields_by_c = {c: list(v) for c, v in stacks.items()}
    geo = app._placement_geo(grid, well, t, fields_by_c, step)
    um_s = app.voxel[2] * step if app.voxel else None
    n_z = max(len(zl) for v in stacks.values() for zl in v.values())
    pages, done, total = {}, 0, n_z * len(stacks)

    def one_plane(c, z):
        smalls = {}
        for f, zl in stacks[c].items():
            if z >= len(zl):
                continue   # this tile's stack ends earlier: left out of this plane
            a = app.align.apply(zl[0][1], app.cache.get(zl[z][1]))
            a = sb.smooth_plane(a, (smooth or {}).get(c))
            smalls[f] = tile_scan.downsample(a, step)
        if not smalls:
            return np.zeros(geo.size, np.uint16)
        if clean_s is not None:
            smalls = {f: sb.clean_planes({c: s}, um_s, clean_s)[c] for f, s in smalls.items()}
        mos = tile_scan.composite_middle(geo, grid, smalls)
        return np.clip(np.rint(mos), 0, 65535).astype(np.uint16)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for c in stacks:
            out = []
            for a in pool.map(lambda z, c=c: one_plane(c, z), range(n_z)):
                if gen is not None and gen != app._gen:
                    return None
                out.append(a)
                done += 1
                if done % 5 == 0 and gen is not None:
                    app._results.put(("status", gen, f"Ortho of the stitched scan: {done} of {total} planes stitched ..."))
            pages[c] = out
    for c in chans:   # a ticked channel that no tile has: blank, as on the stitched screen
        if c not in pages:
            pages[c] = [np.zeros(geo.size, np.uint16) for _ in range(n_z)]
    note = (f"stitched, {len(grid.tiles)} tiles, 1 px = {step} camera px; {geo.note}"
            + ("; clean on each tile" if clean_s is not None else ""))
    result = (pages, step, note, align_note)
    app._scan_vol.clear()
    app._scan_vol.update(sig=sig, out=result)
    return result
