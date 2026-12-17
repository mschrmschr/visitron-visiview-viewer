"""VisiView viewer: shift the pictures of camera 2 onto camera 1 in dual-camera data (2026-12-03, user: "yes fix open
items"; display only, switch 'align cameras').

Measured before building (internal test): camera 2 sits a few pixels off camera 1, constant within
an acquisition (companion .ome), different between acquisitions (one acquisition: -3, 6 px at 18 of 18 positions; one acquisition
C3-1: -1, 0, organoidC31: -4, 6).
Rule: one whole-pixel shift per acquisition, measured by phase correlation on the central 1024 px of the MIDDLE Z plane
(full resolution) of the first image of it that is shown; accepted only if peak / sd >= MIN_PEAK and |shift| <= MAX_SHIFT
(the two bad measurements of the check: -65, -8 at 7 sd; 2 px off at 14 sd). Not accepted = no shift, said in the status
line, tried again on the next image. The 2-3 px scale difference between the cameras is NOT corrected. Camera 2 = the
file whose name has w2conf...dual; names without w1 / w2 are left alone. All-images thumbnails are not shifted.
Accepted shifts are remembered on this computer (not with VISIVIEW_LOCAL_CACHE=off).
Which planes are shifted: the browser calls apply(ref, array) on full-resolution planes where they are USED; what is
cached, kept or written to temporary files stays raw.
"""
import hashlib
import json
import os
import re
import threading

import numpy as np

import visiview_data as fd

MIN_PEAK = 20.0
MAX_SHIFT = 15
SIZE = 1024
_CAM = re.compile(r"(?i)^w([12])conf\d{3}-\d{3}dual$")
_DIR = os.path.join(fd._LOCAL, "camera_align")


def camera_of(member: str):
    """1 / 2 for a dual-camera file named w1conf...dual / w2conf...dual, else None."""
    m = fd._NAME_RE.match(os.path.basename(member))
    c = _CAM.match(m.group("ch") or "") if m else None
    return int(c.group(1)) if c else None


def measure(a: np.ndarray, b: np.ndarray):
    """(dy, dx, peak / sd): the whole-pixel shift to apply to b (camera 2) to lie on a (camera 1)."""
    n = int(min(SIZE, a.shape[0], a.shape[1], b.shape[0], b.shape[1])) // 2 * 2

    def cut(x):
        h, w = x.shape
        c = x[h // 2 - n // 2:h // 2 + n // 2, w // 2 - n // 2:w // 2 + n // 2].astype(np.float32)
        return (c - c.mean()) * np.outer(np.hanning(n), np.hanning(n))
    r = np.fft.fft2(cut(a)) * np.conj(np.fft.fft2(cut(b)))
    k = np.fft.fftfreq(n)
    low = np.exp(-(k[:, None] ** 2 + k[None, :] ** 2) / (2 * 0.15 ** 2))   # damp pixel noise
    c = np.fft.ifft2(r / (np.abs(r) + 1e-9) * low).real
    y, x = np.unravel_index(np.argmax(c), c.shape)
    sd = float(c.std())
    return int((y + n // 2) % n - n // 2), int((x + n // 2) % n - n // 2), float(c[y, x] / sd) if sd > 0 else 0.0


def accepted(dy: int, dx: int, peak: float) -> bool:
    return peak >= MIN_PEAK and max(abs(dy), abs(dx)) <= MAX_SHIFT


def shifted(arr: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """arr moved down by dy and right by dx; the strip that nothing moves into repeats the edge row / column (never
    wrapped around). Until 2026-12-07 the strip was 0: 'clean' (top-hat) then took the background next to it as 0 and
    left a bright band about one haze radius wide (green left edge of the merged videos, internal test)."""
    if not dy and not dx:
        return arr
    h, w = arr.shape[-2:]
    kept = arr[..., max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    pad = [(0, 0)] * (arr.ndim - 2) + [(max(dy, 0), max(-dy, 0)), (max(dx, 0), max(-dx, 0))]
    return np.pad(kept, pad, mode="edge")


class CameraAlign:
    def __init__(self):
        self.enabled = True
        self._lock = threading.Lock()
        self._shift = {}    # (spec, acquisition) -> (dy, dx, peak)
        self._member = {}   # (zip / folder path, camera-2 member) -> (spec, acquisition)
        self._tried = set()   # (spec, key, t) measured without an accepted result

    @staticmethod
    def _acq(ki):
        return ki.companion or f"{ki.sample}|{ki.sg}"

    def _path(self, spec, acq):
        zip_path, folder = fd.parse_spec(spec)
        ident = f"{os.path.normcase(os.path.abspath(zip_path))}|{folder}|{acq}|{MIN_PEAK}|{MAX_SHIFT}"
        return os.path.join(_DIR, hashlib.sha1(ident.encode("utf-8")).hexdigest()[:24] + ".json")

    def _pair(self, spec, index, key, t):
        """(ref of camera 1, ref of camera 2), middle plane, of image `key` at `t`; None if it is not a dual image."""
        ref = {}
        for c, zl in index.get(key, {}).get(t, {}).items():
            if zl:
                r = zl[len(zl) // 2][1]
                cam = camera_of(fd.parse_ref(r)[1])
                if cam:
                    ref[cam] = r
        return (ref[1], ref[2]) if 1 in ref and 2 in ref else None

    def prepare(self, cache, spec, index, key, t) -> str:
        """Make the shift of this image's acquisition known (reads both cameras' middle plane once if needed; call in a
        worker thread). -> the text for the status line and export notes ('' = not a dual-camera image, or switched off)."""
        ds = fd.dataset(spec)
        ki = ds.keys.get(key) if ds else None
        if ki is None or not self.enabled:
            return ""
        pair = self._pair(spec, index, key, t)
        if pair is None and not any(camera_of(m) == 2 for m in ki.members.values()):
            return ""
        acq = (spec, self._acq(ki))
        with self._lock:
            got = self._shift.get(acq)
        if got is None and not fd._LOCAL_OFF:
            try:
                with open(self._path(*acq), encoding="utf-8") as fh:
                    d = json.load(fh)
                got = (int(d["dy"]), int(d["dx"]), float(d["peak"]))
            except (OSError, ValueError, KeyError):
                got = None
        why = "no camera 1 file"
        if got is None and pair is not None and (spec, key, t) not in self._tried:
            dy, dx, peak = measure(cache.get(pair[0]), cache.get(pair[1]))
            if accepted(dy, dx, peak):
                got = (dy, dx, peak)
                if not fd._LOCAL_OFF:
                    try:
                        os.makedirs(_DIR, exist_ok=True)
                        with open(self._path(*acq), "w", encoding="utf-8") as fh:
                            json.dump(dict(dy=dy, dx=dx, peak=peak, measured_on=fd.parse_ref(pair[1])[1]), fh)
                    except OSError:
                        pass
            else:
                self._tried.add((spec, key, t))
                why = f"weak match on this image: {dy}, {dx} px at {peak:.0f} sd"
        elif got is None and pair is not None:
            why = "weak match on this image"
        if got is None:
            return f"cameras NOT aligned ({why})"
        with self._lock:
            self._shift[acq] = got
            for k2 in ds.keys.values():
                if self._acq(k2) == acq[1]:
                    for m in k2.members.values():
                        if camera_of(m) == 2:
                            self._member[(os.path.normcase(ds.zip_path), m)] = acq
        return f"cameras aligned: camera 2 moved {got[0]:+d}, {got[1]:+d} px (down, right)"

    def shift_of(self, ref):
        """(dy, dx) to apply to the plane(s) of this ref; (0, 0) when off, not camera 2, or not known."""
        if not self.enabled:
            return 0, 0
        zp, member, _page = fd.parse_ref(ref)
        with self._lock:
            acq = self._member.get((os.path.normcase(zp), member))
            got = self._shift.get(acq) if acq else None
        return (got[0], got[1]) if got else (0, 0)

    def apply(self, ref, arr: np.ndarray) -> np.ndarray:
        return shifted(arr, *self.shift_of(ref))
