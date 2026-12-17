"""Temporary store of 'Load all + play' for a time course that does not fit in memory (2026-11-29; VisiView viewer).

One temporary file per opened folder, in the Windows temp folder. It is made with `tempfile.TemporaryFile`, so Windows
deletes it when it is closed: another folder is opened, the browser is closed, and also if the browser is killed or
crashes. Nothing is kept for a later session. Only the pictures Play T shows are stored (one plane or one MIP per channel
and time point, full size, no compression), not the 343 MB files they come from.
TempStore / room: same code as the CQ1 viewer's play_temp.py. (The permanent MIP copies of 2026-11-28,
visiview_data.MIP_DIR, are switched off since 2026-11-29.)
"""
import os
import shutil
import tempfile
import threading
from typing import Optional

import numpy as np

from visiview_data import PlaneCache

KEEP_FREE = 5 * 1024 ** 3   # bytes that stay free on the disk of the temp folder


def room(need: int, folder: Optional[str] = None):
    """May `need` more bytes be written to the temp folder? -> (True, "") or (False, why)."""
    folder = os.path.abspath(folder or tempfile.gettempdir())
    if os.name == "nt":
        import ctypes
        drive = os.path.splitdrive(folder)[0] + "\\"
        if ctypes.windll.kernel32.GetDriveTypeW(drive) not in (3, 6):   # fixed disk or RAM disk
            return False, f"the temp folder {folder} is not on a disk of this computer"
    free = shutil.disk_usage(folder).free
    if need > free - KEEP_FREE:
        return False, (f"the temp folder's disk has {free / 1024 ** 3:.1f} GB free, {need / 1024 ** 3:.1f} GB are needed and "
                       f"{KEEP_FREE / 1024 ** 3:.0f} GB are kept free")
    return True, ""


class TempStore:
    """Arrays by cache key in one temporary file (appended, never rewritten). Thread-safe; after close() it is empty."""

    def __init__(self, folder: Optional[str] = None):
        self._f = tempfile.TemporaryFile(prefix="fb_play_", dir=folder, buffering=0)
        self.path = self._f.name
        self._lock = threading.Lock()
        self._at: dict = {}   # key -> (offset, shape, dtype)
        self.bytes = 0

    def has(self, key) -> bool:
        with self._lock:
            return key in self._at

    def save(self, key, arr: np.ndarray) -> None:
        a = np.ascontiguousarray(arr, dtype=arr.dtype.newbyteorder("="))
        view = memoryview(a).cast("B")
        with self._lock:
            if self._f.closed or key in self._at:
                return
            self._f.seek(self.bytes)
            done = 0
            while done < view.nbytes:
                done += self._f.write(view[done:])
            self._at[key] = (self.bytes, a.shape, a.dtype)
            self.bytes += view.nbytes

    def load(self, key) -> Optional[np.ndarray]:
        with self._lock:
            entry = self._at.get(key)
            if entry is None or self._f.closed:
                return None
            offset, shape, dtype = entry
            out = np.empty(shape, dtype)
            view = memoryview(out).cast("B")
            self._f.seek(offset)
            done = 0
            while done < view.nbytes:
                k = self._f.readinto(view[done:])
                if not k:
                    raise OSError(f"temporary file {self.path} is shorter than expected")
                done += k
            return out

    def close(self) -> None:
        with self._lock:
            self._at.clear()
            self.bytes = 0
            self._f.close()   # Windows deletes the file here


def mip_key(refs) -> tuple:
    """The key of PlaneCache.get_mip(refs)."""
    return ("mip", refs[0], refs[-1], len(refs))


class PlayCache(PlaneCache):
    """visiview_data.PlaneCache that looks in the temporary store of 'Load all' before it reads from the zip. Planes and
    MIPs taken from the temporary file are not kept a second time (the MIP cache and the member store stay as they are)."""

    temp: Optional[TempStore] = None

    def _from_temp(self, key) -> Optional[np.ndarray]:
        store = self.temp
        return None if store is None or PlaneCache.has(self, key) else store.load(key)

    def get(self, ref) -> np.ndarray:
        arr = self._from_temp(ref)
        return arr if arr is not None else super().get(ref)

    def get_mip(self, refs) -> np.ndarray:
        arr = self._from_temp(mip_key(refs))
        return arr if arr is not None else super().get_mip(refs)

    def has(self, key) -> bool:
        """True if reading `key` needs no access to the zip (in memory or in the temporary file)."""
        store = self.temp
        return super().has(key) or (store is not None and store.has(key))

    def prefetch(self, refs) -> None:
        store = self.temp
        super().prefetch(refs if store is None else [r for r in refs if not store.has(r)])

    def drop_temp(self) -> None:
        store, self.temp = self.temp, None
        if store is not None:
            store.close()
