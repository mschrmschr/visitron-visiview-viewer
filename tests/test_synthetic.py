"""Smoke test on a made-up VisiView acquisition (no real data needed).

    python tests/test_synthetic.py

Writes, into a temporary folder, one image folder `acq1` the way VisiView does:
  - a dual-camera tile scan `org1` (scan group 1, positions s1 + s2, 5 Z, cameras w1 = 561 nm and w2 = 488 nm) with its
    `org1.companion.ome` (pixel size 0.5 um, z step 1 um from the planes' PositionZ),
  - a brightfield stack `bfscan` (1 position, 5 Z) with `bfscan.companion.ome`,
once as plain files (unzipped) and once inside `data.zip`. Then checks:
  1. both copies are listed and every plane is read back unchanged, with three channel boxes, pixel size and z step;
  2. the window icon and the vendored pretty.py are the ones in this repository;
  3. (if a display is available) the window opens the zip, shows an image, switches MIP, Ortho, all images, 'clean',
     the next field and the stitched tile scan without an error, and closes. Windows are placed off-screen.
Nothing is written outside the temporary folder (VISIVIEW_LOCAL_CACHE=off). Ends with "synthetic test ok".
"""
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile

os.environ["VISIVIEW_LOCAL_CACHE"] = "off"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

SIZE, N_Z, PX, DZ = 96, 5, 0.5, 1.0
FOLDER = "acq1"


def _planes(seed, bright):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:SIZE, :SIZE]
    out = []
    for z in range(N_Z):
        blob = np.exp(-((yy - 30 - 5 * z) ** 2 + (xx - 40 - seed % 7) ** 2) / 80.0)
        out.append((bright + 3000 * blob * (1 + (z == 2)) + rng.normal(0, 20, blob.shape)).clip(0, 65535).astype(np.uint16))
    return np.stack(out)


def _companion(name, positions, channels, files):
    """OME-XML in VisiView's layout: one <Image> per position, TiffData pointing at files[(s, c)] page z."""
    images = []
    for i, (s, (x, y)) in enumerate(positions):
        ch = "".join(
            f'<Channel ID="Channel:{c}" Name="{nm}" SamplesPerPixel="1"'
            + (f' ExcitationWavelength="{ex}" EmissionWavelength="{em}"' if ex else "")
            + f'><LightSourceSettings ID="LightSource:0:0"' + (f' Attenuation="0.3" Wavelength="{ex}"' if ex else "")
            + f' /><DetectorSettings ID="Detector:0" Binning="1x1" /></Channel>'
            for c, (nm, ex, em) in enumerate(channels))
        td = "".join(
            f'<TiffData IFD="{z}" FirstZ="{z}" FirstC="{c}" PlaneCount="1"><UUID FileName="{files[(s, c)]}">urn:uuid:0</UUID></TiffData>'
            for c in range(len(channels)) for z in range(N_Z))
        planes = "".join(
            f'<Plane TheZ="{z}" TheT="0" TheC="{c}" DeltaT="{0.1 * z:.1f}" PositionX="{x}" PositionXUnit="µm" '
            f'PositionY="{y}" PositionYUnit="µm" PositionZ="{100 + DZ * z}" PositionZUnit="µm" />'
            for c in range(len(channels)) for z in range(N_Z))
        images.append(
            f'<Image ID="Image:{i}" Name="{name}_{i}:Number{s}_sg:0"><AcquisitionDate>2026-01-01T10:00:0{i}.0</AcquisitionDate>'
            f'<ObjectiveSettings ID="Objective:40x Sil" RefractiveIndex="1.406" />'
            f'<StageLabel Name="{i}:Number{s}_sg:0" X="{x}" XUnit="µm" Y="{y}" YUnit="µm" />'
            f'<Pixels ID="Pixels:{i}:0" DimensionOrder="XYZCT" Type="uint16" SizeX="{SIZE}" SizeY="{SIZE}" SizeZ="{N_Z}" '
            f'SizeC="{len(channels)}" SizeT="1" PhysicalSizeX="{PX}" PhysicalSizeY="{PX}">{ch}{td}{planes}</Pixels></Image>')
    return ('<?xml version="1.0" encoding="utf-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
            '<Instrument ID="Instrument:0"><Objective ID="Objective:40x Sil" LensNA="1.25" /></Instrument>'
            + "".join(images) + "</OME>")


def make_folder(root):
    """-> {basename: stack} of every .tif written into root/acq1."""
    d = os.path.join(root, FOLDER)
    os.makedirs(d)
    written = {}
    # dual-camera tile scan: two positions 40 um apart (80 px of 96: 16 px overlap)
    pos = [(1, (0.0, 0.0)), (2, (40.0, 0.0))]
    chans = [("conf561-488dual", 561, 610), ("conf488-561dual", 488, 525)]
    files = {}
    for s, _xy in pos:
        for c, tok in enumerate(("w1conf561-488dual", "w2conf488-561dual")):
            files[(s, c)] = f"org1_{tok}_sg1_s{s}.ome.tif"
            written[files[(s, c)]] = _planes(10 * s + c, 200 + 100 * c)
    for f, a in written.items():
        tifffile.imwrite(os.path.join(d, f), a, description='<OME><BinaryOnly MetadataFile="org1.companion.ome" /></OME>',
                         metadata=None)
    with open(os.path.join(d, "org1.companion.ome"), "w", encoding="utf-8") as fh:
        fh.write(_companion("org1", pos, chans, files))
    # brightfield stack
    bf = "bfscan_Brightfield_s1.ome.tif"
    written[bf] = _planes(99, 20000)
    tifffile.imwrite(os.path.join(d, bf), written[bf], description='<OME><BinaryOnly MetadataFile="bfscan.companion.ome" /></OME>',
                     metadata=None)
    with open(os.path.join(d, "bfscan.companion.ome"), "w", encoding="utf-8") as fh:
        fh.write(_companion("bfscan", [(1, (5000.0, 0.0))], [("Brightfield", None, None)], {(1, 0): bf}))
    return written


def make_zip(root, zpath):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(os.listdir(os.path.join(root, FOLDER))):
            zf.write(os.path.join(root, FOLDER, f), f"{FOLDER}/{f}")


def check_data_layer(source, written):
    import visiview_data as fd
    listed = [spec for spec, _ in fd.list_datasets(source) if spec]
    spec = fd.make_spec(source, FOLDER)
    assert listed == [spec], (listed, spec)
    index, ch_names, _sources, _mode, _proj = fd.build_source(spec)
    names = sorted(ch_names.values())
    assert len(names) == 3 and any("Brightfield" in n for n in names) and any("561" in n for n in names) \
        and any("488" in n for n in names), names
    assert sorted(index) == [(1, 1), (2, 1), (2, 2)], sorted(index)   # well 1 = bfscan, well 2 = org1 sg1 (s1, s2)
    n = 0
    for key, tdict in index.items():
        ki = fd.key_info(spec, key)
        assert ki.voxel and abs(ki.voxel[0] - DZ) < 1e-6 and abs(ki.voxel[2] - PX) < 1e-6, (key, ki.voxel)
        for t, cdict in tdict.items():
            for c, zlist in cdict.items():
                assert [z for z, _ in zlist] == list(range(N_Z)), (key, c, zlist)
                for z, ref in zlist:
                    _src, member, page = fd.parse_ref(ref)
                    assert page == z
                    assert np.array_equal(fd._read_plane(ref), written[os.path.basename(member)][page]), ref
                    n += 1
    assert n == len(written) * N_Z, n
    print(f"data layer ok ({'zip' if source.endswith('.zip') else 'folder'}): {n} planes, channels {names}")
    return spec


def check_repo_files():
    import pretty
    assert os.path.normcase(os.path.dirname(os.path.abspath(pretty.__file__))) == os.path.normcase(REPO), pretty.__file__
    import app_icon
    with open(os.path.join(REPO, "assets", "logo_32.png"), "rb") as f:
        assert app_icon.png_bytes(32) == f.read(), "window icon is not assets/logo_32.png"
    print("vendored pretty.py + icon ok")


def check_window(spec):
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print("no display, window test skipped:", e)
        return
    geometry = tk.Wm.wm_geometry

    def away(self, new=None):   # every window off-screen
        if new is None:
            return geometry(self)
        return geometry(self, re.sub(r"[+-]-?\d+[+-]-?\d+$", "", new) + "+4000+4000")
    tk.Wm.wm_geometry = tk.Wm.geometry = away
    root.geometry("+4000+4000")

    import stack_browser as sb
    assert not hasattr(sb.StackBrowser, "_open_napari") and not hasattr(sb.StackBrowser, "_open_cq1map")
    errors = []
    root.report_callback_exception = lambda *a: errors.append(a)
    app = sb.StackBrowser(root, spec)

    def pump(timeout=60):
        t0 = time.time()
        while time.time() - t0 < timeout:
            root.update()
            if getattr(app, "_im", None) is not None and "oading" not in app.status_var.get():
                return
            time.sleep(0.02)
        raise SystemExit(f"timeout, status: {app.status_var.get()}")

    pump()
    steps = [("MIP", lambda: (app.mip_var.set(True), app._render())),
             ("Ortho", lambda: app._set_view("ortho")),
             ("all images", lambda: app._set_view("all")),
             ("single", lambda: app._set_view("single")),
             ("clean", lambda: (app.clean_var.set(True), app._render())),
             ("next field", lambda: app._step_list(1)),
             ("tile scan", lambda: app._set_view("scan"))]
    for label, action in steps:
        action()
        pump()
        print(f"  {label:12} | {app.status_var.get()[:100]}")
    root.destroy()
    assert not errors, errors
    print("window ok")


def main():
    tmp = tempfile.mkdtemp(prefix="visiview_viewer_test_")
    try:
        folder_root = os.path.join(tmp, "unzipped")
        written = make_folder(folder_root)
        zpath = os.path.join(tmp, "data.zip")
        make_zip(folder_root, zpath)
        check_repo_files()
        check_data_layer(folder_root, written)
        spec = check_data_layer(zpath, written)
        check_window(spec)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("synthetic test ok")


if __name__ == "__main__":
    main()
