"""Print what a VisiView (Visitron) file says about how it was taken. Read only.
Takes a plain .tif (single snap), a .companion.ome, or an .ome.tif that sits next to its companion.
Call:  python read_visiview_metadata.py "<file>" ["<file>" ...]
Needs tifffile. Guide: docs/VISIVIEW_METADATA.md."""
import html
import os
import re
import sys

import tifffile


def attr(tag, name):
    m = re.search(r"\b" + name + r'="([^"]*)"', tag)
    return m.group(1) if m else None


def plain_tif(path):
    with tifffile.TiffFile(path, _multifile=False) as tf:
        if not tf.is_stk:
            print("  not a VisiView plain .tif (no UIC tags)")
            return
        md = tf.stk_metadata
    prop = {p["name"]: p["value"] for p in md.get("PlaneProperty") or []}
    desc = " | ".join(" | ".join(str(d).replace("\x00", "").split("\r\n")) for d in md.get("PlaneDescriptions") or [])
    print(f"  illumination     {prop.get('_IllumSetting_', 'not written')}")
    print(f"  objective        {prop.get('_MagSetting_', '?')}, NA {prop.get('_MagNA_', '?')}, immersion RI {prop.get('_MagRI_', '?')}")
    print(f"  pixel size       {md.get('XCalibration')} x {md.get('YCalibration')} {md.get('CalibrationUnits')}")
    print(f"  emission field   {md.get('wavelength')}   (0 for brightfield; NOT the laser line)")
    print(f"  camera           {desc}")
    print(f"  taken            {md.get('CreateTime')}")
    print(f"  stage            position {md.get('StagePosition')}  z {md.get('AbsoluteZ')}")


def companion(path, only=None):
    s = open(path, encoding="utf-8", errors="ignore").read()
    images = re.findall(r"<Image ID=.*?</Image>", s, re.S)
    if only:
        images = [im for im in images if f'FileName="{only}"' in im] or images
        print(f"  {len(images)} image(s) in the companion use this file")
    im = images[0]
    pix = re.search(r"<Pixels [^>]*>", im).group(0)
    obj = re.search(r"<Objective [^>]*>", s)
    ref = re.search(r"<ObjectiveSettings [^>]*>", im)
    pz = sorted({float(attr(p, "PositionZ")) for p in re.findall(r"<Plane [^>]*>", im) if attr(p, "PositionZ")})
    steps = sorted({round(b - a, 3) for a, b in zip(pz, pz[1:])})
    print(f"  images in file   {len(re.findall(r'<Image ID=', s))} (one per stage position / time block)")
    print(f"  image shown      {attr(re.match(r'<Image [^>]*>', im).group(0), 'Name')}")
    print(f"  objective        {attr(obj.group(0), 'ID') if obj else '?'}, NA {attr(obj.group(0), 'LensNA') if obj else '?'}, "
          f"immersion RI {attr(ref.group(0), 'RefractiveIndex') if ref else '?'}")
    print(f"  pixel size       {attr(pix, 'PhysicalSizeX')} um;  size X {attr(pix, 'SizeX')} Y {attr(pix, 'SizeY')} "
          f"Z {attr(pix, 'SizeZ')} C {attr(pix, 'SizeC')} T {attr(pix, 'SizeT')}")
    print(f"  z step           {steps or 'one plane'} um (from the planes' stage PositionZ)")
    for ch in re.finditer(r"<Channel [^>]*>(.*?)</Channel>", im, re.S):
        tag = ch.group(0)[: ch.group(0).index(">") + 1]
        light = re.search(r"<LightSourceSettings [^>]*>", ch.group(0))
        light = light.group(0) if light else ""
        print(f"  channel          Name {attr(tag, 'Name')}; excitation {attr(tag, 'ExcitationWavelength')} nm, "
              f"emission {attr(tag, 'EmissionWavelength')} nm; light source Wavelength {attr(light, 'Wavelength')}, "
              f"Attenuation {attr(light, 'Attenuation')}")
    seen = []
    for m in re.finditer(r'<TagAnnotation ID="([^"]*)"><Description>(GeneralDescription|CameraName|ScanOverlap|ScanAngle)'
                         r"</Description><Value>(.*?)</Value>", s, re.S):
        line = (m.group(2), " | ".join(x.strip() for x in html.unescape(m.group(3)).splitlines() if x.strip()))
        if (m.group(1), line) not in seen:
            seen.append((m.group(1), line))
    for ident, (k, v) in seen[:12]:
        print(f"  {k:16s} [{ident.replace('Annotation:', '')}] {v[:200]}")


for path in sys.argv[1:]:
    print(f"\n=== {path}".encode("ascii", "replace").decode())
    low = path.lower()
    if low.endswith(".companion.ome"):
        companion(path)
    elif low.endswith((".ome.tif", ".ome.tiff")):
        with tifffile.TiffFile(path, _multifile=False) as tf:
            head = tf.pages[0].description or ""
        m = re.search(r'MetadataFile="([^"]+)"', head)
        if not m:
            print("  this .ome.tif names no companion file")
            continue
        comp = os.path.join(os.path.dirname(path), m.group(1))
        print(f"  its header only points to: {m.group(1)}")
        companion(comp, only=os.path.basename(path))
    else:
        plain_tif(path)
