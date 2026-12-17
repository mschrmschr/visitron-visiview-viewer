"""VisiView viewer: the "All images" overview as ONE high-resolution PNG (2026-12-05, user: "when i have the all images
overview would we good to be abel to have a high res option to save it so i can use it to browse and look without lagging").

Same layout as the screen (near-square grid, each image whole and centred in a cell as large as the largest tile, names
bottom left, "*" = marked). The files are read again at full resolution (the screen thumbnails are only 256 px) and each
tile is block-averaged so its longest side is <= the chosen tile size (never enlarged). Like the screen: ticked channels,
colours, per-image low / high % or locked ranges, tone curves, brightfield underlay, Z plane or MIP. Never cleaned or
smoothed (as the screen overview). Dual cameras are aligned when 'align cameras' is on (the screen overview is not).
Beside the PNG: <name>.txt (settings, run time) and <name>_tiles.csv (row, column, name, source files per tile).
No Tk in here: stack_browser.py calls build_sheet from a worker thread.
"""
import csv
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import visiview_data as fd

TILE_SIZES = (512, 1024, 2048)
DEFAULT_TILE = 1024
GAP = 6          # as GRID_GAP of the screen
BACK = 23        # 0.09 of the screen's float canvas
S_PER_FILE = 1.6   # wall seconds per file with the parallel reads, measured 2026-12-05 (240 files, MIP, 8 threads,
                   # 379 s, from a network share); only for the estimate shown in the window


class Cancelled(Exception):
    pass


def sheet_size(n: int, tile: int):
    """(width, height) in px of a sheet of n square tiles of `tile` px (real tiles can be smaller)."""
    cols = int(math.ceil(math.sqrt(n)))
    rows = int(math.ceil(n / cols))
    return cols * tile + (cols - 1) * GAP, rows * tile + (rows - 1) * GAP


def ram_gb(n: int, tile: int, n_grey: int = 0) -> float:
    """Upper estimate: the tiles and the sheet, both 8-bit RGB (full-resolution planes come on top, within the cache)."""
    w, h = sheet_size(n, tile)
    return (w * h * 3 + n * tile * tile * (3 + n_grey)) / 1e9   # n_grey: one-channel (grey) tiles held besides


def peak_gb() -> str:
    """Peak working set of this process since it started (Windows), as text; "unknown" if it cannot be asked."""
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + \
                       [(n, ctypes.c_size_t) for n in ("peak", "ws", "qpp", "qp", "qpnp", "qnp", "pf", "ppf")]
        c = Counters()
        c.cb = ctypes.sizeof(c)
        k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return "unknown"
        return f"{c.peak / 1024 ** 3:.1f} GB"
    except Exception:
        return "unknown"


def members(refs):
    return sorted({fd.parse_ref(r)[:2] for r in refs})


def n_to_read(jobs) -> int:
    """Files (zip members) of these jobs that are not in RAM yet."""
    need = {m for j in jobs for _c, refs in j["chans"] if refs for m in members(refs)}
    return sum(1 for z, m in need if fd.STORE.peek(z, m) is None)


def estimate_min(jobs) -> float:
    return n_to_read(jobs) * S_PER_FILE / 60


def _full_plane(refs):
    """Full-resolution plane (one ref) or maximum projection (several) of a channel."""
    out = None
    for r in refs:
        z, m, p = fd.parse_ref(r)
        a = fd.STORE.get(z, m).pages[p]
        if out is None:
            out = a if len(refs) == 1 else a.copy()
        else:
            np.maximum(out, a, out=out)
    return out


def shrink(a: np.ndarray, tile: int):
    """(block mean of `a` with its longest side <= tile, factor)."""
    f = max(1, int(math.ceil(max(a.shape) / tile)))
    if f == 1:
        return a.astype(np.float32), 1
    h, w = a.shape[0] // f * f, a.shape[1] // f * f
    return a[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3), dtype=np.float32), f


def _font(size: int):
    for p in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _label(draw, x0: int, y0: int, w: int, h: int, name: str, marked: bool, tile: int, grey: bool = False) -> None:
    """Name bottom left inside the cell on a dark box; one line if it fits, else the screen's two lines; shrunk to fit."""
    size = max(12, tile // 26)
    text = ("* " if marked else "") + name.replace("\n", "  ")
    while True:
        font = _font(size)
        box = draw.multiline_textbbox((0, 0), text, font=font)
        if box[2] <= w - 16:
            break
        if "  " in text:
            text = text.replace("  ", "\n")
        elif size > 9:
            size -= 1
        else:
            break
    pad = max(3, size // 4)
    tx, ty = x0 + 6 + pad, y0 + h - 6 - pad - box[3]
    draw.rectangle([tx - pad, ty + box[1] - pad, tx + box[2] + pad, ty + box[3] + pad],
                   fill=13 if grey else (13, 13, 16))
    ink = (255 if marked else 235) if grey else ((255, 205, 70) if marked else (235, 235, 240))
    draw.multiline_text((tx, ty), text, font=font, fill=ink)


def _t_badge(draw, x0: int, y0: int, tile: int, grey: bool = False) -> None:
    """"T" on a dark box in the top left corner of the cell: this image has a time course (the sheet shows one T)."""
    font = _font(max(16, tile // 16))
    box = draw.textbbox((0, 0), "T", font=font)
    pad = max(4, tile // 120)
    tx, ty = x0 + 6 + pad - box[0], y0 + 6 + pad - box[1]
    draw.rectangle([x0 + 6, y0 + 6, tx + box[2] + pad, ty + box[3] + pad], fill=13 if grey else (13, 13, 16))
    draw.text((tx, ty), "T", font=font, fill=255 if grey else (255, 255, 255))


def channel_path(out: str, c: int) -> str:
    """File of the one-channel sheet that belongs to the merged sheet `out`."""
    stem, ext = os.path.splitext(out)
    return f"{stem}_C{c}{ext or '.png'}"


def _write_sheet(items, tile: int, out: str, note: str, only=None):
    """items: [(job, tile array, factor)] in screen order; RGB tiles, or 2-D tiles for the sheet of channel `only`.
    Writes <out> and <out>_tiles.csv; returns (width, height, columns, rows)."""
    grey = only is not None
    h = max(a.shape[0] for _j, a, _f in items)
    w = max(a.shape[1] for _j, a, _f in items)
    cols = int(math.ceil(math.sqrt(len(items))))
    rows = int(math.ceil(len(items) / cols))
    shape = (rows * h + (rows - 1) * GAP, cols * w + (cols - 1) * GAP) + (() if grey else (3,))
    sheet = np.full(shape, BACK, np.uint8)
    cells = []
    for i, (job, a, factor) in enumerate(items):
        r, c = divmod(i, cols)
        y0, x0 = r * (h + GAP), c * (w + GAP)
        oy, ox = (h - a.shape[0]) // 2, (w - a.shape[1]) // 2
        sheet[y0 + oy:y0 + oy + a.shape[0], x0 + ox:x0 + ox + a.shape[1]] = a
        cells.append((job, r, c, x0, y0, factor))
    img = Image.fromarray(sheet)
    del sheet
    draw = ImageDraw.Draw(img)
    for job, _r, _c, x0, y0, _f in cells:
        _label(draw, x0, y0, w, h, job["name"], job["marked"], tile, grey)
        if job.get("n_t", 1) > 1:
            _t_badge(draw, x0, y0, tile, grey)
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("Description", note + (f" | channel C{only} grey" if grey else ""))
    img.save(out, pnginfo=info, compress_level=4)
    with open(os.path.splitext(out)[0] + "_tiles.csv", "w", newline="", encoding="utf-8-sig") as fh:
        wr = csv.writer(fh)
        wr.writerow(["row", "column", "x_px", "y_px", "name", "marked", "downsample", "um_per_px_in_sheet", "time_points", "sources"])
        for job, r, c, x0, y0, factor in cells:
            src = "; ".join(f"C{ch}: " + ("UNREADABLE, blank: " if ch in job.get("bad", {}) else "")
                            + (", ".join(f"{z} :: {m}" for z, m in members(refs)) if refs else "blank")
                            for ch, refs in job["chans"] if only is None or ch == only)
            wr.writerow([r + 1, c + 1, x0, y0, job["name"].replace("\n", " "), int(job["marked"]), factor,
                         f"{job['um'] * factor:.5g}" if job["um"] else "", job.get("n_t", 1), src])
    return img.width, img.height, cols, rows


def build_sheet(jobs, tile: int, out: str, compose, align=None, note: str = "", progress=None, cancelled=None,
                compose_grey=None):
    """jobs: one dict per image in screen order: key, name, marked, um (pixel size or None), chans = [(c, [refs] | None)]
    (several refs = MIP; None = blank, the stack ends before this Z).
    compose(channel list, planes) -> uint8 RGB (the browser's composite with the screen's settings).
    compose_grey(c, plane) -> uint8 2-D: given = also one grey sheet per channel (<out>_C<c>.png), holding the images
    that have this channel (same layout as the merged sheet when all of them have it).
    align(job) -> function(ref, plane) -> plane, or None.
    Returns (written png, width, height, seconds, failed names, [per-channel pngs])."""
    t0 = time.time()
    done = [0]

    def one(job):
        if cancelled and cancelled():
            raise Cancelled()
        try:
            try:   # measuring the camera shift reads both cameras: a broken file must not cost the whole tile
                shift = align(job) if align else None
            except MemoryError:
                raise
            except Exception:
                shift = None
            planes, factor, bad = [], 1, {}
            for c, refs in job["chans"]:
                if not refs:
                    planes.append(None)
                    continue
                try:   # a broken file blanks its channel only, as on screen
                    a = _full_plane(refs)
                    if shift:
                        a = shift(refs[0], a)
                    a, factor = shrink(a, tile)
                except MemoryError:
                    raise
                except Exception as e:
                    bad[c] = f"{type(e).__name__}: {e}"
                    a = None
                planes.append(a)
            job["bad"] = bad
            have = [p for p in planes if p is not None]
            if not have:
                return ("; ".join(f"C{c} {e}" for c, e in bad.items()) or "no plane at this Z"), {}, 1
            th, tw = min(p.shape[0] for p in have), min(p.shape[1] for p in have)
            planes = [np.zeros((th, tw), np.float32) if p is None else p[:th, :tw] for p in planes]
            cs = [c for c, _r in job["chans"]]
            greys = {c: compose_grey(c, p) for c, p in zip(cs, planes) if c not in bad} if compose_grey else {}
            return compose(cs, planes), greys, factor
        except MemoryError:
            raise
        except Exception as e:
            return str(e), {}, 1
        finally:
            done[0] += 1
            if progress:
                progress(done[0], len(jobs), time.time() - t0)

    with ThreadPoolExecutor(max_workers=max(1, fd.IO_THREADS)) as ex:
        results = list(ex.map(one, jobs))
    if cancelled and cancelled():
        raise Cancelled()
    shown = [(j, r, g, f) for j, (r, g, f) in zip(jobs, results) if isinstance(r, np.ndarray)]
    failed = [f"{j['name']}: {r}".replace("\n", " ") for j, (r, _g, _f) in zip(jobs, results)
              if not isinstance(r, np.ndarray)]
    if not shown:
        raise ValueError("no image could be read" + (f" ({failed[0]})" if failed else ""))
    del results
    failed += [f"{j['name']}: C{c} blank, {e}".replace("\n", " ") for j, _r, _g, _f in shown
               for c, e in j.get("bad", {}).items()]
    width, height, cols, rows = _write_sheet([(j, r, f) for j, r, _g, f in shown], tile, out, note)
    extra, extra_lines = [], []
    for c in sorted({c for _j, _r, g, _f in shown for c in g}):
        if cancelled and cancelled():
            raise Cancelled()
        items = [(j, g[c], f) for j, _r, g, f in shown if c in g]
        path = channel_path(out, c)
        w_, h_, _cols, _rows = _write_sheet(items, tile, path, note, only=c)
        extra.append(path)
        extra_lines.append(f"{os.path.basename(path)}: channel C{c} grey, {len(items)} images, {w_} x {h_} px")
    seconds = time.time() - t0
    stem = os.path.splitext(out)[0]
    with open(stem + ".txt", "w", encoding="utf-8") as fh:
        fh.write(note + f"\ntile size <= {tile} px (block mean, never enlarged); {len(shown)} images, {cols} x {rows}; "
                 f"sheet {width} x {height} px; no common scale bar (tiles differ in pixel size / downsampling: "
                 f"see {os.path.basename(stem)}_tiles.csv)\nrun time {seconds:.0f} s, {fd.IO_THREADS} read threads, "
                 f"member cache {fd.CACHE_MB} MB, peak memory of the program {peak_gb()}, "
                 f"computer {os.environ.get('COMPUTERNAME', 'unknown')}\n"
                 + ("one sheet per channel (each with its own _tiles.csv):\n  " + "\n  ".join(extra_lines) + "\n"
                    if extra_lines else "")
                 + ("unreadable (whole tile left out, or one channel blank):\n  " + "\n  ".join(failed) + "\n" if failed else ""))
    return out, width, height, seconds, failed, extra
