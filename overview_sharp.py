"""VisiView viewer: sharper tiles in the zoomed "All images" overview (2026-12-05, user chose "a+d" from
internal test).

The sheet is made of 256 px thumbnails. Zoomed in close, the visible images are read again and block-averaged to 512 or
1024 px (as the overview PNG export does) and drawn over their thumbnails. Contrast stays that of the thumbnail: a channel
without a locked range gets the percentiles the thumbnail used. No Tk in here.
"""
import math
import threading
from collections import OrderedDict

import numpy as np

import overview_png

NEEDED_FROM = 1.2   # sharpen when a tile is shown larger than this many screen px per thumbnail px
MID_PX, MAX_PX = 512, 1024
MID_UP_TO = 600     # a tile shown at most this many screen px wide gets MID_PX, a larger one MAX_PX
MAX_TILES = 30      # per zoom position, nearest to the middle of the view first
CACHE_BYTES = 320 * 2 ** 20


def level_for(tile_screen_px: float, thumb_px: int) -> int:
    """Wanted longest side of a sharper tile, 0 = the thumbnail is good enough."""
    if tile_screen_px <= NEEDED_FROM * thumb_px:
        return 0
    return MID_PX if tile_screen_px <= MID_UP_TO else MAX_PX


def visible(n: int, cols: int, h: int, w: int, gap: int, xlim, ylim):
    """Indices of the tiles that intersect the view, nearest to its middle first."""
    x0, x1 = sorted(xlim)
    y0, y1 = sorted(ylim)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hit = []
    for i in range(n):
        r, c = divmod(i, cols)
        left, top = c * (w + gap), r * (h + gap)
        if left < x1 and left + w > x0 and top < y1 and top + h > y0:
            hit.append(((left + w / 2 - cx) ** 2 + (top + h / 2 - cy) ** 2, i))
    return [i for _d, i in sorted(hit)]


class PlaneCache:
    """Block-averaged planes by (refs, level), least recently used dropped."""

    def __init__(self, limit: int = CACHE_BYTES):
        self.limit, self.bytes = limit, 0
        self._d: "OrderedDict" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, refs, level: int):
        """(plane, factor, full shape) of one channel (several refs = maximum projection)."""
        key = (tuple(refs), level)
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        full = overview_png._full_plane(list(refs))
        a, f = overview_png.shrink(full, level)
        val = (a, f, full.shape)
        with self._lock:
            if key not in self._d:
                self._d[key] = val
                self.bytes += a.nbytes
            while self.bytes > self.limit and len(self._d) > 1:
                _k, (old, _f, _s) = self._d.popitem(last=False)
                self.bytes -= old.nbytes
        return val

    def clear(self) -> None:
        with self._lock:
            self._d.clear()
            self.bytes = 0


def tile(job: dict, level: int, cache: PlaneCache, compose, thumb_px: int):
    """The sharper picture of one tile and where it goes.

    job: chans = [(c, [refs] | None)] (None = blank, as on the sheet), thumbs = [thumbnail plane | None] in the same
    order, size = (th, tw) of the thumbnail picture inside its cell.
    compose(channel list, planes, thumbnail planes) -> uint8 RGB.
    Returns (rgb, width, height) with width / height in sheet px, or None if nothing sharper can be made."""
    th, tw = job["size"]
    planes, shape, factor = [], None, 1
    for _c, refs in job["chans"]:
        if not refs:
            planes.append(None)
            continue
        a, factor, shape = cache.get(refs, level)
        planes.append(a)
    if shape is None:
        return None
    step = max(1, int(math.ceil(max(shape) / thumb_px)))   # original px per thumbnail (= sheet) px, as fd.thumbnail
    if factor >= step:
        return None
    have = [p for p in planes if p is not None]
    ph = min(min(p.shape[0] for p in have), int(th * step // factor))
    pw = min(min(p.shape[1] for p in have), int(tw * step // factor))
    planes = [np.zeros((ph, pw), np.float32) if p is None else p[:ph, :pw] for p in planes]
    thumbs = [np.zeros((th, tw), np.float32) if t is None else t[:th, :tw] for t in job["thumbs"]]
    rgb = compose([c for c, _r in job["chans"]], planes, thumbs)
    return rgb, pw * factor / step, ph * factor / step


def refs_of(zl, mip: bool, zi: int):
    """The refs of one channel's stack `zl` [(z, ref)] that the sheet shows (None: the stack ends before this Z)."""
    if mip:
        return [r for _z, r in zl]
    return [zl[zi][1]] if zi < len(zl) else None
