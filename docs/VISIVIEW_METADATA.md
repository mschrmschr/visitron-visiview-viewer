# How to read the metadata of Visitron (VisiView) files

[Back to the README](../README.md)

Checked on files written by **VisiView 6.0.0**. Other versions or set-ups may write other entries: check one file before
relying on this.

## 1. Which file holds the information

| You have | Where the metadata is |
|---|---|
| a single snap, `name.tif` | inside the file, in MetaMorph (STK / UIC) tags |
| `name_..._s1.ome.tif` with a `name.companion.ome` in the same folder | in the **companion**; the `.ome.tif` header only names it |
| `*.acq` | saved acquisition settings in a binary format; not the record of an image, not decoded here |

Keep the companion together with its `.ome.tif` files. Without it, the channel, pixel size and z positions are missing.

## 2. Quick way: the script

[tools/read_visiview_metadata.py](../tools/read_visiview_metadata.py) prints the main entries. It only reads. It takes a
`.tif`, an `.ome.tif` or a `.companion.ome`:

```
python tools/read_visiview_metadata.py "<file>" ["<file>" ...]
```

Any Python with the package `tifffile` works.

## 3. Single snaps (`.tif`)

In Python: `tifffile.TiffFile(path).stk_metadata`.

| Question | Entry | Example |
|---|---|---|
| **Brightfield or which laser?** | `PlaneProperty` → `_IllumSetting_` | `Brightfield`, `conf488` |
| Objective | `PlaneProperty` → `_MagSetting_`, `_MagNA_`, `_MagRI_` | `40x Sil`, 1.25, 1.406 |
| Pixel size | `XCalibration`, `YCalibration`, `CalibrationUnits` | 0.1672 µm |
| Exposure, binning, gain, digitizer | `PlaneDescriptions` (text) | `Exposure: 50 ms` |
| Date and time | `CreateTime` | |
| Stage | `StagePosition`, `AbsoluteZ` | |

**Do not use** the entry `wavelength` as the laser line: it read 525 for `conf488` snaps and 0 for brightfield.

**Do not trust the file name.** A snap named `BF_...` can be a `conf488` image, and a name like `pos1` says nothing:
`_IllumSetting_` is what tells.

## 4. Stacks and scans (`.companion.ome`)

The companion is a text file (OME-XML): it opens in any editor. There is one `<Image>` block per stage position (and time
block), in it one `<Channel>` per camera / laser, one `<Plane>` per Z / T / channel, and `<TiffData>` lines that say which
file and page holds which plane.

| Question | Where | Example |
|---|---|---|
| Channel and laser | `<Channel Name= ExcitationWavelength= EmissionWavelength=>` | `conf488`, 488, 525 |
| **Brightfield?** | `<Channel Name="Brightfield">`, without wavelengths | |
| Laser setting | `<LightSourceSettings Wavelength= Attenuation=>` | 488, 0.5 |
| Pixel size | `<Pixels PhysicalSizeX= PhysicalSizeY=>` | 0.1673 µm |
| Size | `<Pixels SizeX SizeY SizeZ SizeC SizeT>` | |
| **Z step** | not written as `PhysicalSizeZ`: take the difference of `<Plane PositionZ=>` | 0.5 or 1.0 µm |
| Time | `<AcquisitionDate>` of the image + `<Plane DeltaT=>` (seconds) | |
| Stage position | `<StageLabel X= Y=>`, `<Plane PositionX= PositionY=>` | |
| Objective | `<Objective ID= LensNA=>`, `<ObjectiveSettings RefractiveIndex=>` | `40x Sil`, 1.25 |
| **Exposure, binning, gain** | at the end, `<TagAnnotation>` with `<Description>GeneralDescription` | `Exposure: 200 ms` |
| Overlap of a scan | `<Description>ScanOverlap` | 0.1 |
| Stage direction | `<Description>ScanStageDirectionXInvert` / `...YInvert` | `False` |
| Camera name | `<Description>CameraName` | often empty |

What to watch:
- **`Attenuation`**: whether VisiView means laser power or attenuation by this number is **not verified**. Compare with a
  setting you know before writing it in a Methods text.
- The refractive index is what was set in the software; it need not match the immersion used.
- The end of the file also holds `AcquisitionSettings`, a long coded block; not decoded here.
- VisiView can repeat earlier time points in later `<Image>` blocks: for the time of a plane take the block that **starts**
  at that time point.

## 5. Dual-camera files

Names like `x_w1conf561-488dual` and `x_w2conf488-561dual`: **the first number is the laser of that file**, the second the
other one running at the same time. `w1` / `w2` = camera 1 / 2. In the companion both are channels of one image.

**Is the offset between the two cameras written in the files?** Not in anything readable: `XOffset`, `YOffset`,
`ImageRegion*`, `Offset: 0,0` and `CameraName` were the same for both cameras in acquisitions whose measured shift differed
by several pixels. `CameraSettingFlipX` can differ between the cameras. The coded `AcquisitionSettings` block was not
decoded, so a value hidden there cannot be excluded. The viewer therefore **measures** the shift ('align cameras').

## 6. Not in these files

Sample, staining and treatment: only what was typed into the file or folder name. Plate: no plate field; the viewer infers
the well from typed names (`A1`, `C41`, ...) and stage positions on an assumed 96-well layout (user guide, section 12).
