# file: visiview_data.py
"""Data layer of the VisiView viewer: VisiView (Visitron spinning disk) OME-TIFFs inside zip archives, or in a folder
with the unzipped files (2026-12-02, see _Folder). No GUI imports.

The data are only READ: nothing is extracted to disk, zip members
are read into RAM. What is written, only under %LOCALAPPDATA%\\visitron-visiview-viewer (VISIVIEW_LOCAL_CACHE=off: nothing):
thumbs\\ (all-images sheet), member_info\\ (page count of files without companion), placement\\ (measured tile
positions, JSON); kept_mips\\ (MIPs and in-focus windows kept ON REQUEST, button "Keep for fast reopening"); mips\\
(automatic MIP copies) ONLY if VISIVIEW_MIP_DISK_MB > 0 (off since 2026-11-29). MIP and placement copies are keyed by
zip path + size + mtime + member + page (refs_identity), so a changed zip is read again.
Parallel member reads: _default_io_threads (8 with >= 32 GB RAM, else 6, lite 2; VISIVIEW_IO_THREADS). Same interface as cq1_data.py of the CQ1 viewer (forked 2026-11-27), so the GUI works unchanged:

    Index = {(well, field): {T: {C: [(Z, ref), ...]}}}

Here
    dataset spec = "<zip path>::<folder inside the zip>"  (one folder that directly holds tif files)
    well  = acquisition number in that folder: 1, 2 ... for each (sample name, scan group sg) in sorted order
    field = position number s (the _s<n> of the file name; 1 if the name has none)
    T     = time point (TiffData FirstT + 1 of the companion .ome = the _t<n> of the file name; 1 if none)
    C     = channel number in this folder (one per channel token: w1conf561-488dual, conf488, Brightfield ...)
    Z     = page (IFD) of the file, as mapped by the companion .ome (TiffData IFD / FirstZ)
    ref   = "<zip path>::<member> [page <n>]"   (a plain str: CSVs and notes show where a plane came from)

Read cost (measured 2026-11-27 on one acquisition.zip): the tif members are deflate-compressed inside the zip, so a page
can only be reached by inflating everything before it. One 343 MB member (41 z x 2048 x 2044 uint16, 144 MB compressed)
takes ~3.3 s to read + inflate from a network share. So the unit of reading is the WHOLE member: it is read once, its pages are kept
as zero-copy views of the bytes in a RAM LRU (MemberStore), and Z stepping / MIPs are then instant.

Files without a companion .ome (e.g. pos1.tif, snap.tif, one acquisition/test, pre-stitched *.tf2.tif): their page
count is only known after reading the file. They are listed with ONE plane until first opened; then `ensure()` fills in
their pages (and remembers them on this computer, see INFO_DIR), and the GUI re-renders.
"""
from __future__ import annotations

import builtins
import hashlib
import io
import json
import math
import os
import re
import statistics
import threading
import zipfile
import zlib
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field as dc_field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
from tifffile import TiffFile

# ----------------------------
# Performance profile (same idea as cq1_data; env VISIVIEW_LITE=1, VISIVIEW_STORE_MB=<MB>)
# ----------------------------

def system_memory_mb():
    """(total, available) physical RAM in MB, or None (non-Windows)."""
    try:
        import ctypes

        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = _MS()
        m.dwLength = ctypes.sizeof(_MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullTotalPhys / 2 ** 20, m.ullAvailPhys / 2 ** 20
    except Exception:
        return None


_MEM = system_memory_mb()
LITE = (os.environ.get("VISIVIEW_LITE", "") not in ("", "0")
        or (_MEM is not None and _MEM[0] < 8192)
        or (os.cpu_count() or 4) <= 2)


def _default_store_mb() -> int:
    """RAM for whole members. One single-channel 40x stack is ~343 MB, a dual-camera position ~690 MB, a 4x4 tile scan
    ~5.5 GB: a 2 GB cap (cq1_data's) would hold ~6 stacks. Default: 40 % of the free RAM, 1 GB .. 32 GB (lite: <= 2 GB)."""
    env = os.environ.get("VISIVIEW_STORE_MB", "")
    if env.isdigit():
        return int(env)
    if _MEM is None:
        return 1024 if LITE else 4096
    return int(max(1024, min(2048 if LITE else 32768, 0.4 * _MEM[1])))


CACHE_MB = _default_store_mb()          # the GUI shows "cache x / CACHE_MB MB"
def _default_io_threads() -> int:
    """Parallel whole-member reads from the share. 2026-11-28 (option D, internal test on one acquisition, 96
    members never read before, rounds interleaved): 4 threads 58 MB/s, 6: 56, 8: 75, 12: 74 (two rounds each, noisy
    network) -> 8 when the computer has >= 32 GB RAM (each read holds one inflated member, up to ~700 MB), else 6.
    VISIVIEW_IO_THREADS overrides."""
    env = os.environ.get("VISIVIEW_IO_THREADS", "")
    if env.isdigit() and int(env) > 0:
        return int(env)
    if LITE:
        return 2
    return 8 if (_MEM is not None and _MEM[0] >= 32 * 1024) else 6


IO_THREADS = _default_io_threads()     # whole-member reads: network bound; see _default_io_threads
MIP_CACHE_MB = 512 if LITE else 2048    # computed MIPs (real copies), separate small LRU


def profile_text() -> str:
    return f"{'lite' if LITE else 'standard'} profile: RAM for zip members {CACHE_MB} MB, {IO_THREADS} read threads"


Index = Dict[Tuple[int, int], Dict[int, Dict[int, List[Tuple[int, str]]]]]

ZIP_SEP = "::"
_CH_TOKEN = re.compile(r"(?i)^(w\d+conf[^_.]*|conf\d+(?:-\d+dual)?|brightfield)$")
_NAME_RE = re.compile(
    r"^(?P<name>.*?)(?:_(?P<ch>w\d+conf[^_.]*|conf\d+(?:-\d+dual)?|[Bb]rightfield))?(?:_sg(?P<sg>\d+))?"
    r"(?:_s(?P<s>\d+))?(?:_t(?P<t>\d+))?(?P<ext>(?:\.ome)?(?:\.tf2)*(?:\.ome)?\.tiff?)$")
NOTE_SKIP = re.compile(r"(?i)tileconfiguration|robocopy|desktop\.ini|thumbs")

_LOCAL = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "visitron-visiview-viewer")
INFO_DIR = os.path.join(_LOCAL, "member_info")    # page count / shape of files without a companion, once read
THUMB_DIR = os.path.join(_LOCAL, "thumbs")        # 256 px middle plane + MIP per member (all-images sheet)
THUMB_PX = 256
THUMB_MAX_MB = int(os.environ.get("VISIVIEW_THUMB_MB", "3000") or 3000)
_LOCAL_OFF = os.environ.get("VISIVIEW_LOCAL_CACHE", "").lower() == "off"
# 2026-11-28 (user: "make it quicker without losing quality", options A + B): exact copies on this computer of
# computed MIPs (uint16, zlib-packed, ~4 MB per 2048 px tile) and of measured tile placements (JSON).
# 2026-11-29 (user: "switch off the permanent MIP copies"; "in general for browsing this would add too much space"):
# the MIP copies (A) are OFF by default: none is written and old ones are not read (they stay in MIP_DIR until
# deleted). VISIVIEW_MIP_DISK_MB > 0 switches them on again with that size cap (the copies used longest ago are then
# removed first; only files this browser wrote in MIP_DIR). The placements (B) stay: keyed by zip path + zip size + zip
# mtime + member + page, so a changed zip is never served from an old one. VISIVIEW_LOCAL_CACHE=off: nothing written.
MIP_DIR = os.path.join(_LOCAL, "mips")
PLACE_DIR = os.path.join(_LOCAL, "placement")
MIP_DISK_MB = int(os.environ.get("VISIVIEW_MIP_DISK_MB", "0") or 0)
# 2026-11-29 (user: "add the keep-for-fast-reopening button"): MIPs kept ON REQUEST only (button "Keep for fast
# reopening"), in their own folder, read whenever they are there; no size cap, never removed except through the button
# (or by deleting the folder). With clean + MIP also the chosen in-focus window is kept (*.win.json), so that reopening
# needs no pass over all planes.
KEEP_DIR = os.path.join(_LOCAL, "kept_mips")


# ----------------------------
# Specs and listings
# ----------------------------

def make_spec(zip_path: str, folder: str) -> str:
    return f"{os.path.normpath(zip_path)}{ZIP_SEP}{folder}"


def parse_spec(spec: str) -> Tuple[str, Optional[str]]:
    """'<zip>::<folder>' -> (zip, folder); '<zip>' -> (zip, None)."""
    spec = spec.strip().strip('"')
    if ZIP_SEP in spec:
        z, f = spec.split(ZIP_SEP, 1)
        return os.path.normpath(z), f.strip("/")
    return os.path.normpath(spec), None


def is_spec(spec: str) -> bool:
    z, f = parse_spec(spec)
    return f is not None and os.path.exists(z)   # a zip, or (unzipped copy, 2026-12-02) a folder


# ----------------------------
# Unzipped copies (2026-12-02, user: "i unzipped everything", "we should keep both versions")
# ----------------------------
# Everywhere in this module the "zip path" of a spec / ref may also be a FOLDER that holds the unzipped files: the
# member "one acquisition/x.tif" is then the file <folder>\one acquisition\x.tif. Only reading and identity differ.

class _FileInfo:
    """What zipfile.ZipInfo is used for here, for a plain file."""
    CRC = 0

    def __init__(self, filename: str, file_size: int):
        self.filename, self.file_size = filename, file_size

    def is_dir(self) -> bool:
        return False


class _Folder:
    """A folder of unzipped files, read like a ZipFile (the few calls this module makes). Read only."""

    def __init__(self, root: str):
        self.root = root

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def path(self, member: str) -> str:
        return os.path.join(self.root, *member.split("/"))

    def infolist(self, folder: Optional[str] = None) -> List[_FileInfo]:
        """The files of one folder (`folder`), or of the whole tree (None)."""
        out, todo = [], [folder or ""]
        while todo:
            d = todo.pop()
            with os.scandir(self.path(d) if d else self.root) as it:
                for e in it:
                    rel = f"{d}/{e.name}" if d else e.name
                    if e.is_dir():
                        if folder is None:
                            todo.append(rel)
                    else:
                        out.append(_FileInfo(rel, e.stat().st_size))
        return sorted(out, key=lambda i: i.filename)

    def getinfo(self, member: str) -> _FileInfo:
        return _FileInfo(member, os.path.getsize(self.path(member)))

    def read(self, member) -> bytes:
        with open(self.path(getattr(member, "filename", member)), "rb") as f:
            return f.read()


def _open_source(path: str):
    """The zip file, or the folder of unzipped files, at `path`."""
    return _Folder(path) if os.path.isdir(path) else zipfile.ZipFile(path)


def _stat_path(path: str, member: str) -> str:
    """The file on disk whose size and time identify `member`: the zip itself, or the unzipped file (a folder's own
    time stamp does not change when a file in it is overwritten)."""
    return _Folder(path).path(member) if os.path.isdir(path) else path


def ref_of(zip_path: str, member: str, page: int) -> str:
    return f"{zip_path}{ZIP_SEP}{member} [page {page}]"


_REF_RE = re.compile(r"^(?P<zip>.*?)::(?P<member>.*) \[page (?P<page>\d+)\]$")


def parse_ref(ref: str) -> Tuple[str, str, int]:
    m = _REF_RE.match(ref)
    if not m:
        raise ValueError(f"not a VisiView plane ref: {ref}")
    return m.group("zip"), m.group("member"), int(m.group("page"))


def _tif_folders(zf: zipfile.ZipFile) -> Dict[str, Tuple[int, int]]:
    """folder inside the zip -> (number of tif members, uncompressed bytes)."""
    out: Dict[str, List[int]] = {}
    for i in zf.infolist():
        if i.is_dir() or not i.filename.lower().endswith((".tif", ".tiff")):
            continue
        d = os.path.dirname(i.filename)
        e = out.setdefault(d, [0, 0])
        e[0] += 1
        e[1] += i.file_size
    return {k: (v[0], v[1]) for k, v in out.items()}


def list_datasets(path: str) -> List[Tuple[str, str]]:
    """Datasets under `path` (a folder with zips, one zip, or a folder WITHOUT zips = unzipped files, searched with its
    subfolders): [(spec, one-line summary)], sorted."""
    path = path.strip().strip('"')
    zips = [path] if path.lower().endswith(".zip") else sorted(
        os.path.join(path, f) for f in os.listdir(path) if f.lower().endswith(".zip"))
    out = []
    if not zips:   # unzipped files
        root = os.path.normpath(path)
        for d, (n, b) in sorted(_tif_folders(_Folder(root)).items()):
            out.append((make_spec(root, d), f"{d or os.path.basename(root)}   {n} tif, {b / 1e9:.1f} GB"))
        return out
    for z in zips:
        try:
            with zipfile.ZipFile(z) as zf:
                for d, (n, b) in sorted(_tif_folders(zf).items()):
                    out.append((make_spec(z, d), f"{os.path.basename(z)} :: {d or '(zip root)'}   "
                                                 f"{n} tif, {b / 1e9:.1f} GB"))
        except (OSError, zipfile.BadZipFile) as e:
            out.append(("", f"{os.path.basename(z)}: cannot be read ({e})"))
    return out


# ----------------------------
# Companion .ome parsing (regex: the files are small, < 3 MB, and of one fixed VisiView layout)
# ----------------------------

def _attr(tag: str, name: str) -> Optional[str]:
    m = re.search(r'\b' + name + r'="([^"]*)"', tag)
    return m.group(1) if m else None


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _parse_date(s: str) -> Optional[datetime]:
    if not s:
        return None
    s = s.strip()
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(.*)$", s)
    if not m:
        return None
    frac = (m.group(2) or ".0")[:7]
    try:
        return datetime.strptime(m.group(1) + frac, "%Y-%m-%dT%H:%M:%S.%f")   # local clock time as written (tz dropped)
    except ValueError:
        return None


@dataclass
class _ImgInfo:
    name: str
    date: Optional[datetime]
    px: Optional[float]
    size_yx: Tuple[int, int]
    stage_xy: Optional[Tuple[float, float]]
    objective: str
    ch_names: Dict[int, str]                      # companion C index -> "conf488 (488 nm)"
    delta: Dict[Tuple[int, int, int], float]      # (z, t, c) -> DeltaT s
    posz: Dict[int, float]                        # z -> stage PositionZ um (t0, c0)
    first_t: int = 0                              # lowest T referenced by this Image


def inverted_axes(text: str) -> str:
    """"", "X", "Y" or "XY": the stage axes a companion marks as inverted (ScanStageDirection?Invert = True)."""
    return "".join(sorted(set(re.findall(r"ScanStageDirection([XY])Invert</Description><Value>True<", text))))


def parse_companion(text: str):
    """-> (images [_ImgInfo], member basename -> [(ifd, z, t, c, image no)])."""
    objs = {m.group(1): m.group(1).replace("Objective:", "") + (f" NA {m.group(2)}" if m.group(2) else "")
            for m in re.finditer(r'<Objective ID="([^"]*)"(?:[^>]*LensNA="([^"]*)")?', text)}
    images, files = [], defaultdict(list)
    for no, im in enumerate(re.findall(r"<Image ID=.*?</Image>", text, re.S)):
        itag = re.match(r"<Image [^>]*>", im).group(0)
        pt = re.search(r"<Pixels [^>]*>", im)
        pt = pt.group(0) if pt else ""
        dm = re.search(r"<AcquisitionDate>([^<]*)<", im)
        sl = re.search(r"<StageLabel [^>]*>", im)
        os_ = re.search(r'<ObjectiveSettings ID="([^"]*)"', im)
        chn = {}
        for i, cm in enumerate(re.finditer(r"<Channel [^>]*>", im)):
            nm, ex = _attr(cm.group(0), "Name"), _attr(cm.group(0), "ExcitationWavelength")
            chn[i] = (nm or f"C{i}") + (f" ({ex} nm)" if ex else "")
        delta, posz, first_pos = {}, {}, None
        for p in re.finditer(r"<Plane [^>]*>", im):
            tag = p.group(0)
            z, t, c = (int(_num(_attr(tag, a), 0)) for a in ("TheZ", "TheT", "TheC"))
            dt = _num(_attr(tag, "DeltaT"))
            if dt is not None:
                delta[(z, t, c)] = dt
            if c == 0 and _num(_attr(tag, "PositionZ")) is not None:
                posz.setdefault(z, _num(_attr(tag, "PositionZ")))
            if first_pos is None and _num(_attr(tag, "PositionX")) is not None:
                first_pos = (_num(_attr(tag, "PositionX")), _num(_attr(tag, "PositionY")))
        if first_pos is None and sl:
            first_pos = (_num(_attr(sl.group(0), "X")), _num(_attr(sl.group(0), "Y")))
        info = _ImgInfo(name=_attr(itag, "Name") or "", date=_parse_date(dm.group(1)) if dm else None,
                        px=_num(_attr(pt, "PhysicalSizeX")),
                        size_yx=(int(_num(_attr(pt, "SizeY"), 0)), int(_num(_attr(pt, "SizeX"), 0))),
                        stage_xy=first_pos if first_pos and None not in first_pos else None,
                        objective=objs.get(os_.group(1), os_.group(1).replace("Objective:", "")) if os_ else "",
                        ch_names=chn, delta=delta, posz=posz)
        ts = []
        for td in re.finditer(r"<TiffData([^>]*)>\s*<UUID[^>]*FileName=\"([^\"]+)\"", im):
            a = td.group(1)
            ifd, z, t, c = (int(_num(_attr(a, k), 0)) for k in ("IFD", "FirstZ", "FirstT", "FirstC"))
            files[td.group(2)].append((ifd, z, t, c, no))
            ts.append(t)
        info.first_t = min(ts) if ts else 0
        images.append(info)
    return images, dict(files)


# ----------------------------
# Dataset (one folder of one zip)
# ----------------------------

@dataclass
class KeyInfo:
    label: str                 # "C41 sg1 s3"
    sample: str
    sg: Optional[int]
    s: Optional[int]
    voxel: Optional[Tuple[float, float, float]]    # (z, y, x) um; None = unknown (no scale bar)
    z_source: str              # where the z step comes from
    objective: str
    stage_xy: Optional[Tuple[float, float]]
    companion: str             # basename of the companion .ome, "" = none
    members: Dict[Tuple[int, int], str] = dc_field(default_factory=dict)   # (T, C) -> member
    times: Dict[int, datetime] = dc_field(default_factory=dict)            # T -> acquisition time (measured)
    pending_tc: set = dc_field(default_factory=set)   # (T, C) whose pages are unknown until the file is read (no companion)
    bad: Dict[Tuple[int, int], str] = dc_field(default_factory=dict)       # (T, C) -> why the file cannot be read
    size_yx: Optional[Tuple[int, int]] = None   # (rows, cols) of one plane from the companion (2026-12-06, plate window: field footprint)

    @property
    def pending(self) -> bool:
        return bool(self.pending_tc)

    def channels_at(self, t: int) -> List[int]:
        return sorted(c for (tt, c) in self.members if tt == t)


@dataclass
class Dataset:
    spec: str
    zip_path: str
    folder: str
    index: Index
    ch_names: Dict[int, str]
    keys: Dict[Tuple[int, int], KeyInfo]
    notes: List[str]
    sources: Dict[Tuple[int, int], str]
    lock: threading.Lock = dc_field(default_factory=threading.Lock)
    stage_warning: str = ""    # set when a companion says a stage axis is inverted (2026-12-07)


_DATASETS: Dict[str, Dataset] = {}


def dataset(spec: str) -> Optional[Dataset]:
    return _DATASETS.get(spec)


def _ch_sort_key(tok: str):
    t = tok.lower()
    m = re.match(r"w(\d+)", t)
    return (0 if m else 1, int(m.group(1)) if m else 0, "brightfield" in t, t)


_LASER_RE = re.compile(r"(?i)^(?:w(?P<w>\d+))?conf(?P<nm>\d{3})(?P<dual>-\d{3}dual)?$")


def _laser_of(tok: str) -> Optional[Tuple[int, bool]]:
    """(excitation nm, dual camera) of a file-name token ('w1conf561-488dual' -> (561, True)); None = not a laser token."""
    m = _LASER_RE.match(tok)
    return (int(m.group("nm")), bool(m.group("dual"))) if m else None


ILLUM_MAX_ZIP_BYTES = 60_000_000   # in a zip the whole member must be read for its tags: single snaps are ~8 MB


def illumination_token(zip_path: str, info) -> Optional[str]:
    """The channel token of a plain VisiView snap without one in its name, from the file's own MetaMorph tag
    `_IllumSetting_` ('Brightfield', 'conf488', ...). 2026-12-03 (user: "it should be deduced by metadata"):
    a snap was drawn as blue fluorescence, and names mislead (a snap is conf488).
    None = not written, not readable, or a zip member over ILLUM_MAX_ZIP_BYTES. Remembered on this computer."""
    cache = None
    if not _LOCAL_OFF:
        try:
            cache = _member_info_path(zip_path, info)[:-5] + ".illum.json"
            with open(cache, encoding="utf-8") as fh:
                return json.load(fh)["illum"]
        except (OSError, ValueError, KeyError):
            pass
    try:
        if os.path.isdir(zip_path):
            source = _Folder(zip_path).path(info.filename)   # only the tags are read
        elif info.file_size <= ILLUM_MAX_ZIP_BYTES:
            with zipfile.ZipFile(zip_path) as zf:
                source = io.BytesIO(zf.read(info.filename))
        else:
            return None
        with TiffFile(source, _multifile=False) as tf:
            props = (tf.stk_metadata or {}).get("PlaneProperty") if tf.is_stk else None
        value = next((str(p["value"]).strip() for p in props or [] if p.get("name") == "_IllumSetting_"), None)
    except Exception:   # a broken file is reported when it is opened
        return None
    value = value if value and _CH_TOKEN.match(value) else None
    if cache:
        try:
            os.makedirs(INFO_DIR, exist_ok=True)
            with open(cache, "w", encoding="utf-8") as fh:
                json.dump({"illum": value}, fh)
        except OSError:
            pass
    return value


def channel_numbers(basenames, from_file: Optional[Dict[str, str]] = None) -> Tuple[Dict[str, int], Dict[int, str]]:
    """({token: channel number}, {number: name}) of a folder; `from_file` = {basename: token} for files whose name has
    none (illumination_token). 2026-12-03 (user: "the channel selection/deselection
    because of the dual laser is confusing"; yes to one box per laser): all tokens of one laser line share a channel,
    dual-camera and one-laser files apart (their brightness differs, and a channel has one contrast range). Tokens that
    would put two files of ONE image and time point into one channel stay apart under their own name.
    Order: wavelength, one-laser before dual, then other tokens, files without a channel, brightfield."""
    slots = defaultdict(set)   # (name, ext, sg, s, t) -> tokens
    toks = set()
    for base in basenames:
        m = _NAME_RE.match(base)
        tok = (m.group("ch") if m else None) or (from_file or {}).get(base) or "-"
        toks.add(tok)
        if m:
            slots[(m.group("name"), m.group("ext").lower(), m.group("sg"), m.group("s"), m.group("t"))].add(tok)
    apart = set()
    for here in slots.values():
        by = defaultdict(list)
        for tok in here:
            if _laser_of(tok):
                by[_laser_of(tok)].append(tok)
        apart.update(t for lst in by.values() if len(lst) > 1 for t in lst)

    def group(tok):
        las = _laser_of(tok)
        if las and tok not in apart:
            return (0, las[0], las[1], "")
        if tok.lower() == "brightfield":
            return (3, 0, False, "brightfield")
        if tok == "-":
            return (2, 0, False, "-")
        return (0, las[0], las[1], tok) if las else (1, 0, False, tok)

    members = defaultdict(list)
    for tok in toks:
        members[group(tok)].append(tok)
    ch_of, names = {}, {}
    for n, g in enumerate(sorted(members), start=1):
        kind, nm, dual, own = g
        if kind == 0:
            cams = {_LASER_RE.match(t).group("w") for t in members[g]} - {None}
            name = f"{nm} nm" + (" dual" + (f" (cam {cams.pop()})" if len(cams) == 1 else "") if dual else "")
            if own:
                name += f" [{own}]"
        else:
            name = {1: own, 2: "(no channel in name)", 3: "Brightfield"}[kind]
        names[n] = name
        ch_of.update({t: n for t in members[g]})
    return ch_of, names


def _z_step(posz: Dict[int, float]) -> Optional[float]:
    if len(posz) < 2:
        return None
    zz = [posz[k] for k in sorted(posz)]
    d = [abs(b - a) for a, b in zip(zz, zz[1:]) if abs(b - a) > 1e-9]
    return round(statistics.median(d), 4) if d else None


def _member_info_path(zip_path: str, info: zipfile.ZipInfo) -> str:
    st = os.stat(_stat_path(zip_path, info.filename))
    h = hashlib.sha1(f"{os.path.normcase(os.path.abspath(zip_path))}|{st.st_size}|{int(st.st_mtime)}|"
                     f"{info.filename}|{info.CRC}|{info.file_size}".encode("utf-8")).hexdigest()[:24]
    return os.path.join(INFO_DIR, h + ".json")


def _was_temporary(error: Optional[str]) -> bool:
    """True if a stored error text ("PermissionError: ...") names an OSError: the reading failed (network, drive, lock),
    which says nothing about the file. Only errors from decoding the file are remembered (2026-12-07, review B5)."""
    cls = getattr(builtins, (error or "").split(":", 1)[0], None)
    return isinstance(cls, type) and issubclass(cls, OSError)


def _load_member_info(zip_path: str, info: zipfile.ZipInfo) -> Optional[dict]:
    if _LOCAL_OFF:
        return None
    try:
        with open(_member_info_path(zip_path, info), encoding="utf-8") as fh:
            d = json.load(fh)
        if _was_temporary(d.get("error")):   # saved by an earlier version after a network error: read the file again
            return None
        return d if d.get("member") == info.filename else None
    except (OSError, ValueError):
        return None


def _save_member_info(zip_path: str, info: zipfile.ZipInfo, d: dict) -> None:
    if _LOCAL_OFF:
        return
    try:
        os.makedirs(INFO_DIR, exist_ok=True)
        p = _member_info_path(zip_path, info)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        os.replace(tmp, p)
    except OSError:
        pass


def build_source(spec: str):
    """Index one zip folder: returns (index, channel names, key -> source text, mode, projection index) like
    cq1_data.build_source. Reads the zip's file list and the folder's companion .ome files only (no image data)."""
    zip_path, folder = parse_spec(spec)
    if folder is None:
        raise ValueError("give a dataset as '<zip>::<folder>' (use Browse... to pick one)")
    spec = make_spec(zip_path, folder)
    with _open_source(zip_path) as zf:
        listing = zf.infolist(folder) if isinstance(zf, _Folder) else zf.infolist()
        infos = [i for i in listing if not i.is_dir() and os.path.dirname(i.filename) == folder]
        tifs = [i for i in infos if i.filename.lower().endswith((".tif", ".tiff"))]
        comps = [i for i in infos if i.filename.lower().endswith(".ome") and i.file_size < 20_000_000]
        notes = _notes(zf, infos)
        comp_data, inverted = {}, {}
        for c in comps:
            try:
                text = zf.read(c).decode("utf-8", "ignore")
                axes = inverted_axes(text)
                if axes:
                    inverted[os.path.basename(c.filename)] = axes
                comp_data[os.path.basename(c.filename)] = parse_companion(text)
            except Exception as e:   # one broken companion must not stop the folder
                notes.append(f"companion {os.path.basename(c.filename)} could not be read: {e}")
    # member basename -> (companion, [(ifd, z, t, c, image)], images)
    by_member = {}
    for cname, (images, files) in comp_data.items():
        for fn, lst in files.items():
            by_member.setdefault(fn, (cname, lst, images))

    # channel numbers: one per laser line in this folder, dual-camera and one-laser files apart (channel_numbers)
    from_file = {}   # files without a channel in their name: what the file itself says
    for i in tifs:
        base = os.path.basename(i.filename)
        m = _NAME_RE.match(base)
        if m and not m.group("ch") and base not in by_member:
            tok = illumination_token(zip_path, i)
            if tok:
                from_file[base] = tok
    ch_of, ch_names = channel_numbers([os.path.basename(i.filename) for i in tifs], from_file)

    groups: Dict[Tuple[str, Optional[int]], Dict[Optional[int], list]] = defaultdict(lambda: defaultdict(list))
    unparsed = []
    for i in tifs:
        base = os.path.basename(i.filename)
        m = _NAME_RE.match(base)
        if not m:
            unparsed.append(base)
            continue
        sg = int(m.group("sg")) if m.group("sg") else None
        s = int(m.group("s")) if m.group("s") else None
        t = int(m.group("t")) if m.group("t") else None
        # a non-standard extension stays in the name: "C7_on_sg4_max.ome.tf2.tif" and "...ome.tf2.ome.tif" are two
        # different pre-stitched files (found 2026-11-27: they overwrote each other in two folders)
        ext = m.group("ext").lower()
        extra = "" if ext in (".ome.tif", ".ome.tiff", ".tif", ".tiff") else re.sub(r"\.tiff?$", "", m.group("ext"))
        groups[(m.group("name") + extra, sg)][s].append((i, m.group("ch") or from_file.get(base) or "-", t))
    acq_keys = sorted(groups, key=lambda k: (k[0].lower(), k[1] or 0))

    index: Index = {}
    keys: Dict[Tuple[int, int], KeyInfo] = {}
    sources: Dict[Tuple[int, int], str] = {}
    n_pending = 0
    for well, ak in enumerate(acq_keys, start=1):
        name, sg = ak
        for s in sorted(groups[ak], key=lambda v: v or 0):
            key = (well, s or 1)
            tdict: Dict[int, Dict[int, List[Tuple[int, str]]]] = {}
            ki = KeyInfo(label=f"{name}" + (f" sg{sg}" if sg is not None else "") + (f" s{s}" if s is not None else ""),
                         sample=name, sg=sg, s=s, voxel=None, z_source="", objective="", stage_xy=None, companion="")
            pxs, zsteps = [], []
            for info, tok, t_name in sorted(groups[ak][s], key=lambda e: (e[2] or 0, _ch_sort_key(e[1]))):
                c = ch_of[tok]
                base = os.path.basename(info.filename)
                comp = by_member.get(base)
                if comp:
                    cname, lst, images = comp
                    ki.companion = ki.companion or cname
                    per_t = defaultdict(list)
                    for ifd, z, tt, cc, imno in lst:
                        per_t[tt].append((z, ifd, cc, imno))
                    for tt, zl in per_t.items():
                        T = tt + 1
                        zl.sort()
                        tdict.setdefault(T, {})[c] = [(z, ref_of(zip_path, info.filename, ifd)) for z, ifd, _cc, _im in zl]
                        ki.members[(T, c)] = info.filename
                        cc, imno = zl[0][2], zl[0][3]
                        img = images[imno]
                        # time: the Image that STARTS at this T (VisiView repeats earlier T in later Images), + DeltaT
                        cand = [k for k, im_ in enumerate(images) if im_.first_t <= tt and any(
                            e[4] == k and e[2] == tt for e in lst)]
                        best = max(cand, key=lambda k: images[k].first_t) if cand else imno
                        bi = images[best]
                        if bi.date is not None:
                            from datetime import timedelta
                            ki.times.setdefault(T, bi.date + timedelta(seconds=bi.delta.get((0, tt, cc), 0.0)))
                        if img.px:
                            pxs.append(img.px)
                        st = _z_step(img.posz)
                        if st:
                            zsteps.append(st)
                        ki.stage_xy = ki.stage_xy or img.stage_xy
                        ki.objective = ki.objective or img.objective
                        if ki.size_yx is None and img.size_yx and img.size_yx[0] and img.size_yx[1]:
                            ki.size_yx = img.size_yx
                else:
                    T = t_name or 1
                    mi = None
                    try:
                        mi = _load_member_info(zip_path, info)
                    except OSError:
                        pass
                    if mi and mi.get("error"):
                        tdict.setdefault(T, {})[c] = [(0, ref_of(zip_path, info.filename, 0))]
                        ki.bad[(T, c)] = mi["error"]
                    elif mi:
                        _apply_member_info(tdict, T, c, zip_path, info.filename, mi)
                        if mi.get("px"):
                            pxs.append(mi["px"])
                        if mi.get("z_um"):
                            zsteps.append(mi["z_um"])
                    else:
                        tdict.setdefault(T, {})[c] = [(0, ref_of(zip_path, info.filename, 0))]
                        ki.pending_tc.add((T, c))
                        n_pending += 1
                    ki.members[(T, c)] = info.filename
            if pxs:
                px = statistics.median(pxs)
                if zsteps:
                    zs, ki.z_source = statistics.median(zsteps), "z step = stage PositionZ step of the planes (no PhysicalSizeZ in the files)"
                else:
                    zs, ki.z_source = 1.0, "z step unknown (one plane or no PositionZ)"
                ki.voxel = (zs, px, px)
            lost = len(groups[ak][s]) - len(set(ki.members.values()))
            if lost > 0:   # two files claimed the same (T, C): say so, never drop one silently
                notes.append(f"{ki.label}: {lost} file(s) share a time point and channel with another file; only one "
                             f"is shown: " + ", ".join(sorted({os.path.basename(e[0].filename) for e in groups[ak][s]}
                                                              - {os.path.basename(v) for v in ki.members.values()})))
            first = min(ki.members.items())[1] if ki.members else ""
            sources[key] = f"{zip_path}{ZIP_SEP}{first}"
            index[key] = tdict
            keys[key] = ki
    if unparsed:
        notes.append(f"{len(unparsed)} tif name(s) not understood, not listed: " + ", ".join(unparsed[:10]))
    if n_pending:
        notes.append(f"{n_pending} file(s) without a companion .ome: their planes are known once a file is opened "
                     f"(read once, then remembered on this computer)")
    warn = ""
    if inverted:
        axes = "/".join(sorted(set("".join(inverted.values()))))
        warn = (f"⚠ stage axis {axes} is INVERTED in {len(inverted)} companion file(s): stitched pictures and the plate "
                "window assume the normal direction and may be mirrored")
        notes.append(warn + ": " + ", ".join(sorted(inverted)[:10]))
    ds = Dataset(spec, zip_path, folder, index, ch_names, keys, notes, sources, stage_warning=warn)
    _DATASETS[spec] = ds
    return index, ch_names, sources, "zip", {}


def _apply_member_info(tdict, T, c, zip_path, member, mi) -> None:
    n, nt = int(mi["pages"]), int(mi.get("size_t") or 1)
    if nt > 1 and n == nt:       # own OME says T (e.g. overview.ome.tif: SizeZ 1, SizeT 165): pages are time points
        for k in range(n):
            tdict.setdefault(T + k, {})[c] = [(0, ref_of(zip_path, member, k))]
    else:
        tdict.setdefault(T, {})[c] = [(z, ref_of(zip_path, member, z)) for z in range(n)]


def ensure(spec: str, key, t: Optional[int] = None) -> bool:
    """Make the pages of `key` at time point `t` (None = all) known for files without a companion: reads those members
    once (in parallel) and remembers the result on this computer. True if the index changed. A file that cannot be read
    is recorded in KeyInfo.bad (and remembered too) instead of failing again on every visit."""
    ds = _DATASETS.get(spec)
    if ds is None or key not in ds.keys:
        return False
    ki = ds.keys[key]
    todo = [(T, c) for (T, c) in sorted(ki.pending_tc) if t is None or T == t]
    if not todo:
        return False

    def one(tc):
        T, c = tc
        member = ki.members[(T, c)]
        try:
            with _open_source(ds.zip_path) as zf:
                info = zf.getinfo(member)
            st = STORE.get(ds.zip_path, member)
            mi = {"member": member, "pages": len(st.pages), "shape": list(st.pages[0].shape),
                  "dtype": str(st.pages[0].dtype), "size_t": st.size_t, "px": st.px, "z_um": None}
        except Exception as e:
            known = STORE.failed.get((ds.zip_path, member))   # the file itself is broken (decoding failed before)
            if known is None and isinstance(e, OSError):      # could not be read now: nothing is remembered
                return tc, member, {"member": member, "temporary": f"{type(e).__name__}: {e}"}
            mi = {"member": member, "error": known or f"{type(e).__name__}: {e}"}
        _save_member_info(ds.zip_path, info, mi)
        return tc, member, mi

    with ThreadPoolExecutor(max_workers=max(1, min(IO_THREADS, len(todo)))) as ex:
        results = list(ex.map(one, todo))
    changed = False
    later = []   # reading failed for now: stays pending, so the next view tries again
    for (T, c), member, mi in results:
        if mi.get("temporary"):
            later.append(f"{member}: {mi['temporary']}")
            continue
        with ds.lock:
            ki.pending_tc.discard((T, c))
            if mi.get("error"):
                ki.bad[(T, c)] = mi["error"]
                continue
            tdict = ds.index[key]
            if mi["pages"] > 1 or int(mi.get("size_t") or 1) > 1:
                if T in tdict and c in tdict[T]:
                    del tdict[T][c]
                    if not tdict[T]:
                        del tdict[T]
                _apply_member_info(tdict, T, c, ds.zip_path, member, mi)
                changed = True
        if mi.get("px") and ki.voxel is None:
            ki.voxel = (1.0, mi["px"], mi["px"])
            ki.z_source = "pixel size from the file's own header; z step unknown"
    if later:   # raised, not returned: a silent return would make the screen ask again at once, over and over
        raise OSError(f"could not be read just now (network or drive?), choose the image again to retry. {later[0]}")
    return changed


def _notes(zf: zipfile.ZipFile, infos) -> List[str]:
    """Notes kept next to the images: empty .txt files (the name is the note), short .txt files, README."""
    out = []
    for i in sorted(infos, key=lambda e: e.filename):
        base = os.path.basename(i.filename)
        if not base.lower().endswith(".txt") or NOTE_SKIP.search(base):
            continue
        stem = os.path.splitext(base)[0]
        if i.file_size == 0:
            out.append(f'"{stem}"   (empty file: the name is the note)')
        elif i.file_size <= 6000:
            out.append(f"{base}: " + re.sub(r"\s+", " ", zf.read(i).decode("utf-8", "ignore")).strip())
        else:
            out.append(f"{base} ({i.file_size} bytes, not shown)")
    extra = sorted({os.path.splitext(i.filename)[1].lower() for i in infos} - {".tif", ".tiff", ".ome", ".txt", ""})
    if extra:
        counts = defaultdict(int)
        for i in infos:
            counts[os.path.splitext(i.filename)[1].lower()] += 1
        out.append("other files here (not shown by the browser): " + ", ".join(f"{counts[e]} {e}" for e in extra))
    return out


def read_measurement_description(spec: str):
    """Stand-in for the CQ1 MeasurementDescription panel: (title, [(date, user, text)]) from the folder's notes."""
    ds = _DATASETS.get(spec)
    if ds is None:
        return None
    lines = list(ds.notes) or ["(no notes next to the images in this folder)"]
    objs = sorted({k.objective for k in ds.keys.values() if k.objective})
    pxs = sorted({round(k.voxel[2], 4) for k in ds.keys.values() if k.voxel})
    lines.append(f"objective(s): {', '.join(objs) or 'unknown'};  pixel size(s) um: {', '.join(map(str, pxs)) or 'unknown'}")
    lines.append("No sample / treatment / plate field exists in these files: only the names typed at acquisition (A1-org1 ...) and the stage "
                 "positions. Both give the well on a 96-well plate (Plate window, key w; plate assumed = ibidi square wells).")
    return (f"Notes in {ds.zip_path} :: {ds.folder}", [("", "", "\n".join(lines))])


def key_info(spec: str, key) -> Optional[KeyInfo]:
    ds = _DATASETS.get(spec)
    return ds.keys.get(key) if ds else None


def mosaic_id(_src):
    return None   # CQ1 pre-stitched Stacks\ naming: not used here


def read_voxel_size(spec: str, _index=None):
    """Voxel of the first key with a known pixel size (the GUI uses key_info(...).voxel per key; this is the fallback)."""
    ds = _DATASETS.get(spec)
    if ds is None:
        return None
    return next((k.voxel for k in ds.keys.values() if k.voxel), None)


# ----------------------------
# Time points
# ----------------------------

def format_elapsed(seconds: float, span: float = None) -> str:
    """'00:20 h', '2 d 03:40' (series of 100 h and more), or '04:10 min' for series shorter than an hour."""
    span = seconds if span is None else span
    if span < 3600:
        m, s = divmod(int(round(seconds)), 60)
        return f"{m:02d}:{s:02d} min"
    total = int((seconds + 30) // 60)
    h, m = divmod(total, 60)
    if span >= 360000:
        d, h = divmod(h, 24)
        return f"{d} d {h:02d}:{m:02d}"
    return f"{h:02d}:{m:02d} h"


def time_points(spec: str, index, key):
    """(elapsed {T: s since the first T}, clock {T: datetime}, source) from the companion .ome: AcquisitionDate of the
    Image that starts at that T + DeltaT of its first plane. No nominal fallback (there is no protocol interval)."""
    ki = key_info(spec, key)
    times = sorted(index[key])
    have = [t for t in times if ki is not None and t in ki.times]
    if not have:
        return None, None, "no time information in the files (no companion .ome for this image)"
    got = {t: ki.times[t] for t in have}
    src = "companion .ome: AcquisitionDate + DeltaT (VisiView clock)"
    miss = [t for t in times if t not in got]
    if miss:   # e.g. a last _t file the companion does not list (one acquisition one acquisition sg1 t38): no stamp, never a guess
        src += f"; no time for T {', '.join(map(str, miss[:8]))}{' ...' if len(miss) > 8 else ''} (file not in the companion)"
    return ({t: (got[t] - got[have[0]]).total_seconds() for t in have}, got, src)


# ----------------------------
# Reading whole members
# ----------------------------

@dataclass
class Stack:
    pages: List[np.ndarray]     # read-only views into `buf`
    nbytes: int
    size_t: int = 1             # SizeT of the file's own OME header (files without a companion)
    px: Optional[float] = None  # PhysicalSizeX of the file's own OME header, if any
    buf: bytes = b""


_TLS = threading.local()


def _zip_handle(zip_path: str) -> zipfile.ZipFile:
    """One ZipFile per thread and zip: a ZipFile shares one file handle under one lock, so parallel reads need their own."""
    d = getattr(_TLS, "zips", None)
    if d is None:
        d = _TLS.zips = {}
    zf = d.get(zip_path)
    if zf is None:
        zf = d[zip_path] = _open_source(zip_path)
    return zf


def _drop_zip_handle(zip_path: str) -> None:
    """Forget this thread's open handle after a read error: after a network drop the old handle stays dead."""
    zf = getattr(_TLS, "zips", {}).pop(zip_path, None)
    if zf is not None:
        try:
            zf.close()
        except Exception:
            pass


def read_member(zip_path: str, member: str) -> Stack:
    """Read + inflate one member, decode all pages. Uncompressed contiguous pages are zero-copy views of the bytes."""
    buf = _zip_handle(zip_path).read(member)
    pages: List[np.ndarray] = []
    size_t, px = 1, None
    with TiffFile(io.BytesIO(buf)) as tf:
        if not len(tf.pages):
            raise ValueError(f"no readable image page in {member} ({len(buf)} bytes; broken TIFF header)")
        desc = tf.pages[0].description or ""
        if "<Pixels" in desc:
            m = re.search(r"<Pixels [^>]*>", desc).group(0)
            size_t = int(_num(_attr(m, "SizeT"), 1))
            px = _num(_attr(m, "PhysicalSizeX"))
        for pg in tf.pages:
            if pg.is_contiguous and int(pg.compression) == 1 and pg.samplesperpixel == 1 and len(pg.shape) == 2:
                off = pg.is_contiguous[0] if isinstance(pg.is_contiguous, tuple) else pg.dataoffsets[0]
                dt = pg.dtype
                a = np.frombuffer(buf, dtype=dt, count=int(np.prod(pg.shape)), offset=int(off)).reshape(pg.shape)
                pages.append(a)
            else:
                a = pg.asarray()
                a.setflags(write=False)
                pages.append(a)
    return Stack(pages, len(buf), size_t, px, buf)


class MemberStore:
    """Thread-safe LRU of whole members (zip, member) -> Stack, capped by bytes; never reads one member twice at once.
    A loaded member also leaves its thumbnails on this computer (see THUMB_DIR)."""

    def __init__(self, max_mb: int = None):
        self.max_bytes = (CACHE_MB if max_mb is None else max_mb) * 1024 * 1024
        self._d: "OrderedDict[tuple, Stack]" = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self._busy: Dict[tuple, threading.Event] = {}
        self.failed: Dict[tuple, str] = {}   # (zip, member) -> error: a broken file is not read again in this session (read errors are retried)
        self.read_s = 0.0
        self.read_n = 0

    def peek(self, zip_path: str, member: str) -> Optional[Stack]:
        with self._lock:
            return self._d.get((zip_path, member))

    def get(self, zip_path: str, member: str) -> Stack:
        k = (zip_path, member)
        if k in self.failed:
            raise OSError(f"cannot be read: {member}: {self.failed[k]}")
        while True:
            with self._lock:
                st = self._d.get(k)
                if st is not None:
                    self._d.move_to_end(k)
                    return st
                busy = self._busy.get(k)
                if busy is None:
                    busy = self._busy[k] = threading.Event()
                    break
            busy.wait()
        try:
            import time as _t
            t0 = _t.time()
            try:
                st = read_member(zip_path, member)
            except OSError:   # network / drive / lock: try again next time, with a new handle
                _drop_zip_handle(zip_path)
                raise
            except Exception as e:
                self.failed[k] = f"{type(e).__name__}: {e}"
                raise
            with self._lock:
                self.read_s += _t.time() - t0
                self.read_n += 1
                self._d[k] = st
                self._bytes += st.nbytes
                while self._bytes > self.max_bytes and len(self._d) > 1:
                    _, old = self._d.popitem(last=False)
                    self._bytes -= old.nbytes
            _save_thumbs(zip_path, member, st)
            return st
        finally:
            with self._lock:
                self._busy.pop(k, None)
            busy.set()

    @property
    def used_mb(self) -> float:
        return self._bytes / 2 ** 20


STORE = MemberStore()


def _read_plane(ref: str) -> np.ndarray:
    """One plane (read-only view) of a member; reads the whole member on first use."""
    z, m, p = parse_ref(ref)
    st = STORE.get(z, m)
    if p >= len(st.pages):
        raise IndexError(f"{m} has {len(st.pages)} page(s), page {p} asked")
    return st.pages[p]


class PlaneCache:
    """Same API as cq1_data.PlaneCache, on top of MemberStore (which is the real cache). Planes are not copied, and not
    cached a second time: a plane view would keep its whole member's bytes alive after the store dropped it.
    MIPs are real arrays in their own small LRU."""

    def __init__(self, max_mb: int = None):
        self.max_bytes = STORE.max_bytes
        self._pool = ThreadPoolExecutor(max_workers=IO_THREADS)
        self._pf: list = []
        self._pf_lock = threading.Lock()
        self._mips: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
        self._mip_bytes = 0
        self._lock = threading.Lock()
        self.disk_hits = 0   # MIPs served from MIP_DIR (status line / tests)

    def get(self, ref) -> np.ndarray:
        return _read_plane(ref)

    def get_many(self, refs: List[str]) -> List[np.ndarray]:
        return list(self._pool.map(self.get, refs))

    def has(self, key) -> bool:
        """True if `key` (a get_mip key, or a plane ref whose zip member is in RAM) is cached; no LRU change.
        (2026-11-27, port of the CQ1 Play T + clean speed-up: _prefetch_focus asks before reading ahead.)"""
        if isinstance(key, tuple) and key and key[0] == "mip":
            with self._lock:
                return key in self._mips
        try:
            zp, mem, _p = parse_ref(key)
        except (TypeError, ValueError):
            return False
        return STORE.peek(zp, mem) is not None

    def get_now(self, refs: List) -> List[np.ndarray]:
        if len(refs) < 2:
            return [self.get(r) for r in refs]
        with ThreadPoolExecutor(max_workers=min(len(refs), IO_THREADS)) as ex:
            return list(ex.map(self.get, refs))

    def get_mip(self, refs: List) -> np.ndarray:
        key = ("mip", refs[0], refs[-1], len(refs))
        with self._lock:
            hit = self._mips.get(key)
            if hit is not None:
                self._mips.move_to_end(key)
                return hit
        kp = mip_kept_path(refs)
        out = mip_disk_load(kp) if kp and os.path.isfile(kp) else None   # kept with the button
        dp = None if out is not None else mip_disk_path(refs)   # automatic copies: only if VISIVIEW_MIP_DISK_MB > 0
        if out is None and dp:
            out = mip_disk_load(dp)
        if out is not None:
            self.disk_hits += 1
        else:
            for r in refs:
                a = self.get(r)
                if out is None:
                    out = np.array(a)
                else:
                    np.maximum(out, a, out=out)
            if dp:
                mip_disk_save(dp, out)
        with self._lock:
            old_same = self._mips.get(key)   # two threads can compute the same MIP: count it once
            if old_same is not None:
                self._mip_bytes -= old_same.nbytes
            self._mips[key] = out
            self._mip_bytes += out.nbytes
            while self._mip_bytes > MIP_CACHE_MB * 2 ** 20 and len(self._mips) > 1:
                _, old = self._mips.popitem(last=False)
                self._mip_bytes -= old.nbytes
        return out

    def prefetch(self, refs: List) -> None:
        """Read the members of `refs` in the background (one read per member, skips loaded ones)."""
        members = []
        for r in dict.fromkeys(refs):
            try:
                z, m, _p = parse_ref(r)
            except ValueError:
                continue
            if (z, m) not in members and STORE.peek(z, m) is None:
                members.append((z, m))
        with self._pf_lock:
            self._pf = [f for f in self._pf if not f.done()]
            self._pf += [self._pool.submit(STORE.get, z, m) for z, m in members[:IO_THREADS]]

    def cancel_prefetch(self) -> None:
        with self._pf_lock:
            for f in self._pf:
                f.cancel()
            self._pf = []

    @property
    def used_mb(self) -> float:
        return STORE.used_mb + self._mip_bytes / 2 ** 20


# ----------------------------
# MIP and placement copies on this computer (2026-11-28, see MIP_DIR)
# ----------------------------

_MIP_MAGIC = b"FBMIP1\n"
_MIP_LOCK = threading.Lock()
_MIP_USED = [None]   # bytes in MIP_DIR, counted on the first save of a session
_ZIP_TAGS: Dict[str, str] = {}


def _zip_tag(zip_path: str, member: str) -> str:
    """size|mtime of a zip, or of the unzipped file (asked once per session: the data on a network share do not change while the
    browser runs)."""
    k = (zip_path, member) if os.path.splitext(zip_path)[1].lower() != ".zip" else zip_path
    t = _ZIP_TAGS.get(k)
    if t is None:
        try:
            st = os.stat(_stat_path(zip_path, member))
            t = f"{st.st_size}|{int(st.st_mtime)}"
        except OSError:
            t = ""
        _ZIP_TAGS[k] = t
    return t


def refs_identity(refs) -> Optional[str]:
    """Text naming exactly these planes (zip path + size + mtime, member, page); None if a ref is not a zip plane."""
    parts = []
    try:
        for r in refs:
            z, m, p = parse_ref(r)
            tag = _zip_tag(z, m)
            if not tag:
                return None
            parts.append(f"{os.path.normcase(os.path.abspath(z))}|{tag}|{m}|{p}")
    except (TypeError, ValueError):
        return None
    return "\n".join(parts)


def mip_disk_path(refs) -> Optional[str]:
    if _LOCAL_OFF or MIP_DISK_MB <= 0:
        return None
    ident = refs_identity(refs)
    if ident is None:
        return None
    return os.path.join(MIP_DIR, hashlib.sha1(("mip|" + ident).encode("utf-8")).hexdigest()[:32] + ".mip")


def mip_disk_load(path: str) -> Optional[np.ndarray]:
    """The saved MIP, or None (missing / damaged: zlib's own checksum and the size are checked, then it is recomputed)."""
    try:
        with open(path, "rb") as f:
            b = f.read()
        if not b.startswith(_MIP_MAGIC):
            return None
        head_end = b.index(b"\n", len(_MIP_MAGIC))
        head = json.loads(b[len(_MIP_MAGIC):head_end].decode("ascii"))
        raw = bytearray(zlib.decompress(b[head_end + 1:]))
        dt = np.dtype(head["dtype"])
        shape = tuple(head["shape"])
        if len(raw) != int(np.prod(shape)) * dt.itemsize:
            return None
        try:
            os.utime(path)   # "used now" for the size cap
        except OSError:
            pass
        return np.frombuffer(raw, dtype=dt).reshape(shape)
    except Exception:
        return None


def _mip_trim(adding: int) -> None:
    """Keep MIP_DIR under MIP_DISK_MB: remove the copies used longest ago (only *.mip files in MIP_DIR)."""
    cap = MIP_DISK_MB * 2 ** 20
    with _MIP_LOCK:
        if _MIP_USED[0] is None:   # first save of the session: the count already includes the file just written
            try:
                _MIP_USED[0] = sum(e.stat().st_size for e in os.scandir(MIP_DIR) if e.name.endswith(".mip"))
            except OSError:
                _MIP_USED[0] = adding
        else:
            _MIP_USED[0] += adding
        if _MIP_USED[0] <= cap:
            return
        try:
            files = sorted((e for e in os.scandir(MIP_DIR) if e.name.endswith(".mip")), key=lambda e: e.stat().st_mtime)
        except OSError:
            return
        for e in files:
            if _MIP_USED[0] <= 0.9 * cap:
                break
            try:
                sz = e.stat().st_size
                os.remove(e.path)
                _MIP_USED[0] -= sz
            except OSError:
                pass


def _write_mip(path: str, a: np.ndarray) -> int:
    """Write one MIP copy (whole file, then renamed into place). -> bytes written. Raises on failure."""
    a = np.ascontiguousarray(a)
    body = zlib.compress(a.tobytes(), 1)
    head = json.dumps({"dtype": a.dtype.str, "shape": list(a.shape)}).encode("ascii")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(_MIP_MAGIC + head + b"\n" + body)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):   # only after a failed write
            os.remove(tmp)
    return len(_MIP_MAGIC) + len(head) + 1 + len(body)


def mip_disk_save(path: str, a: np.ndarray) -> None:
    """Automatic copy (VISIVIEW_MIP_DISK_MB > 0): failures are ignored, the folder is kept under its cap."""
    try:
        _mip_trim(_write_mip(path, a))
    except Exception:
        pass


# ---- kept on request ("Keep for fast reopening") ----
def _kept_file(refs, tag: str, ext: str) -> Optional[str]:
    if _LOCAL_OFF:
        return None
    ident = refs_identity(refs)
    if ident is None:
        return None
    return os.path.join(KEEP_DIR, hashlib.sha1((tag + "|" + ident).encode("utf-8")).hexdigest()[:32] + ext)


def mip_kept_path(refs) -> Optional[str]:
    return _kept_file(refs, "mip", ".mip")


def mip_kept(refs) -> bool:
    p = mip_kept_path(refs)
    return p is not None and os.path.isfile(p)


def keep_mip(refs, a: np.ndarray) -> int:
    """Keep the MIP of `refs`. -> bytes newly written (0: a good copy is there already). Raises if it cannot be kept."""
    p = mip_kept_path(refs)
    if p is None:
        raise OSError("copies on this computer are not possible here (VISIVIEW_LOCAL_CACHE=off, or not a zip plane)")
    if os.path.isfile(p) and mip_disk_load(p) is not None:
        return 0
    return _write_mip(p, a)


def window_path(refs, n: int) -> Optional[str]:
    """Record of the in-focus window chosen on the stacks `refs` (all shown channels) for `n` planes."""
    return _kept_file(refs, f"win{int(n)}", ".win.json")


def window_load(refs, n: int) -> Optional[tuple]:
    p = window_path(refs, n)
    if p is None or not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return int(d["z0"]), int(d["z1"])
    except Exception:
        return None


def keep_window(refs, n: int, win) -> None:
    p = window_path(refs, n)
    if p is None:
        raise OSError("copies on this computer are not possible here (VISIVIEW_LOCAL_CACHE=off, or not a zip plane)")
    os.makedirs(KEEP_DIR, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"z0": int(win[0]), "z1": int(win[1])}, f)


def kept_total() -> tuple:
    """(number of kept MIPs, bytes of all files) in KEEP_DIR."""
    try:
        files = [e for e in os.scandir(KEEP_DIR) if e.is_file()]
    except OSError:
        return 0, 0
    return sum(e.name.endswith(".mip") for e in files), sum(e.stat().st_size for e in files)


def placement_path(refs_by_tile: List, extra: str) -> Optional[str]:
    """File for a measured placement: identity of every MIP it was measured on (+ `extra`, e.g. the method version)."""
    if _LOCAL_OFF:
        return None
    ids = []
    for refs in refs_by_tile:
        i = refs_identity(refs)
        if i is None:
            return None
        ids.append(i)
    h = hashlib.sha1(("place|" + extra + "|" + "\n#\n".join(ids)).encode("utf-8")).hexdigest()[:32]
    return os.path.join(PLACE_DIR, h + ".json")


def placement_load(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def placement_save(path: str, d: dict) -> None:
    try:
        os.makedirs(PLACE_DIR, exist_ok=True)
        tmp = f"{path}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, path)
    except Exception:
        pass


# ----------------------------
# Thumbnails on this computer (all-images sheet)
# ----------------------------

_THUMB_LOCK = threading.Lock()
_THUMB_FULL = [None]   # None = not checked yet, True/False


def _thumb_path(zip_path: str, member: str) -> str:
    try:
        st = os.stat(_stat_path(zip_path, member))
        tag = f"{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        tag = ""
    h =hashlib.sha1(f"{os.path.normcase(os.path.abspath(zip_path))}|{tag}|{member}|{THUMB_PX}".encode("utf-8")).hexdigest()[:24]
    return os.path.join(THUMB_DIR, h + ".npz")


def _thumb_room() -> bool:
    if _LOCAL_OFF:
        return False
    with _THUMB_LOCK:
        if _THUMB_FULL[0] is None:
            try:
                used = sum(e.stat().st_size for e in os.scandir(THUMB_DIR)) if os.path.isdir(THUMB_DIR) else 0
            except OSError:
                used = 0
            _THUMB_FULL[0] = used > THUMB_MAX_MB * 2 ** 20
        return not _THUMB_FULL[0]


def _small(a: np.ndarray) -> np.ndarray:
    step = max(1, int(math.ceil(max(a.shape) / THUMB_PX)))
    return np.ascontiguousarray(a[::step, ::step])


def _save_thumbs(zip_path: str, member: str, st: Stack) -> None:
    if not st.pages or not _thumb_room():
        return
    p = _thumb_path(zip_path, member)
    if os.path.exists(p):
        return
    try:
        mid = len(st.pages) // 2
        mip = st.pages[0].copy()
        for a in st.pages[1:]:
            np.maximum(mip, a, out=mip)
        os.makedirs(THUMB_DIR, exist_ok=True)
        tmp = p + ".tmp.npz"
        np.savez(tmp, mid=_small(st.pages[mid]), mip=_small(mip), n=np.array([len(st.pages), mid]),
                 shape=np.array(st.pages[0].shape))
        os.replace(tmp, p)
    except Exception:
        pass


def thumbnail(ref_list: List[str], which, px: int) -> Tuple[np.ndarray, str]:
    """Small plane for the all-images sheet: `which` = "mip" or a page index. From the local thumbnail file when it has it
    (middle plane, MIP), else from the member (read). Returns (array, "disk" | "read")."""
    z, m, _p = parse_ref(ref_list[0])
    st = STORE.peek(z, m)
    if st is None and not _LOCAL_OFF:
        p = _thumb_path(z, m)
        if os.path.exists(p):
            try:
                with np.load(p) as d:
                    n, mid = (int(v) for v in d["n"])
                    if which == "mip" and n == len(ref_list):
                        return d["mip"], "disk"
                    if which != "mip" and n == len(ref_list) and int(which) == mid:
                        return d["mid"], "disk"
            except Exception:
                pass
    if which == "mip":
        st = STORE.get(z, m)
        pages = [st.pages[parse_ref(r)[2]] for r in ref_list]
        out = pages[0].copy()
        for a in pages[1:]:
            np.maximum(out, a, out=out)
    else:
        out = _read_plane(ref_list[int(which)])
    # the same size as the thumbnails on disk, so a sheet of disk + freshly read tiles has one tile size
    step = max(1, int(math.ceil(max(out.shape) / min(px, THUMB_PX))))
    return out[::step, ::step].copy(), "read"


# ----------------------------
# Tile scans (stage positions of the companion .ome)
# ----------------------------

def load_scan_info(spec: str):
    """tile_scan.ScanInfo for this dataset: one grid per acquisition (sample, sg) whose positions lie about one field
    apart (median nearest-neighbour spacing <= 1.3 x field width; the rule of an earlier overview script). VisiView
    orientation: image x = +stage X, image y = +stage Y (y_down; found by an earlier overview script on 2026-11-18)."""
    import tile_scan
    ds = _DATASETS.get(spec)
    if ds is None:
        return None
    by_well: Dict[int, List[Tuple[int, KeyInfo]]] = defaultdict(list)
    for (w, f), ki in ds.keys.items():
        by_well[w].append((f, ki))
    grids, field_grid = {}, {}
    for w, lst in by_well.items():
        pts = [(f, ki) for f, ki in lst if ki.stage_xy and ki.voxel]
        if len(pts) < 2:
            continue
        px = pts[0][1].voxel[2]
        size = pts[0][1].size_yx or _key_size(ds, (w, pts[0][0]))   # known from opening the folder: no re-read
        if size is None:
            continue
        h, w_px = size
        field_um = w_px * px
        xy = [ki.stage_xy for _f, ki in pts]
        nn = [min(math.hypot(a[0] - b[0], a[1] - b[1]) for j, b in enumerate(xy) if j != i) for i, a in enumerate(xy)]
        if statistics.median(nn) > 1.3 * field_um or statistics.median(nn) < 0.2 * field_um:
            continue      # spaced positions (not a tile scan), or the same position several times
        tiles = [tile_scan.Tile(f, ki.stage_xy[0], ki.stage_xy[1]) for f, ki in sorted(pts, key=lambda e: e[0])]
        # acquisition order (earliest first) from the measured time of each position's first T; else by s
        t_first = {f: (min(ki.times.values()) if ki.times else None) for f, ki in pts}
        order = (sorted(t_first, key=lambda f: (t_first[f], f)) if all(t_first.values())
                 else sorted(t_first))
        g = tile_scan.Grid(w, 1, tiles, (px, px), (h, w_px), y_down=True, order=order)
        grids[(w, 1)] = g
        for tl in tiles:
            field_grid[(w, tl.f)] = (w, 1)
    if not grids:
        return None
    return tile_scan.ScanInfo(grids, field_grid, spec)


_SIZES: Dict[Tuple[str, Tuple[int, int]], Tuple[int, int]] = {}


def _key_size(ds: Dataset, key) -> Optional[Tuple[int, int]]:
    """(h, w) px of a key's planes from its companion (without reading image data)."""
    hit = _SIZES.get((ds.spec, key))
    if hit:
        return hit
    ki = ds.keys[key]
    if not ki.companion:
        return None
    with _open_source(ds.zip_path) as zf:
        name =(ds.folder + "/" if ds.folder else "") + ki.companion
        images, files = parse_companion(zf.read(name).decode("utf-8", "ignore"))
    for k2, kk in ds.keys.items():   # fill every key of this companion at once (one parse per companion)
        if kk.companion != ki.companion or not kk.members:
            continue
        lst = files.get(os.path.basename(next(iter(kk.members.values()))))
        if lst and all(images[lst[0][4]].size_yx):
            _SIZES[(ds.spec, k2)] = images[lst[0][4]].size_yx
    return _SIZES.get((ds.spec, key))
