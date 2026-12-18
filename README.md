# <img src="assets/logo_64.png" height="40" align="top" alt=""> Visitron VisiView viewer

Fast, read-only viewer for data written by **VisiView** on **Visitron spinning-disk systems**: browse acquisitions, positions,
Z, channels and time courses straight from the zip archives (nothing is extracted) or from the unzipped folders, stitch tile
scans on the fly, align the two cameras of dual-camera images, and export figures and videos. Raw data are never changed.

![The viewer on a brightfield stack](docs/images/screenshot_brightfield.png)

Developed on data of a Visitron spinning disk (Yokogawa CSU-W1 on a Nikon Ti2 stand) running VisiView 6.0. Files of other
VisiView versions or set-ups may carry other metadata entries.

## Install

### Windows program (no Python needed)

1. Open the [latest release](https://github.com/mschrmschr/visitron-visiview-viewer/releases/latest) and, under **Assets**,
   download `visitron-visiview-viewer-windows-<version>.zip` (about 75 MB; not "Source code").
2. Right-click the zip → **Extract All...**, e.g. into `%USERPROFILE%\Programs\`. Do not start it from inside the zip.
3. In the extracted folder `visitron-visiview-viewer`, double-click **`visitron-visiview-viewer.exe`** (first start 10-20 s).
4. If Windows shows "Windows protected your PC": **More info** → **Run anyway** (the program is not signed with a paid
   certificate).

Shortcut: right-click the `.exe` → **Send to** → **Desktop (create shortcut)**. Update: delete the folder, extract the
new zip. Nothing is installed; keep all files in the folder together.

### With Python (any system)

Needs [Miniconda or Anaconda](https://www.anaconda.com/download/success) (Windows 10 / 11, no admin rights). Download the ZIP
(green **Code** button) or `git clone https://github.com/mschrmschr/visitron-visiview-viewer.git`, then in the
**Anaconda Prompt**, in that folder:

```
conda env create -f environment.yml
conda activate visiview-viewer
python tests/test_synthetic.py
```

The last line checks the installation (ends with `synthetic test ok`). Step by step, with requirements, settings, the pip
route without conda, updating, removing and problems: **[installation guide](docs/INSTALL.md)**.

## Start

- **Windows program:** double-click `visitron-visiview-viewer.exe`, or drag a zip or a data folder onto it.
- **Windows with Python:** double-click `start_viewer.bat`, or drag a zip or a data folder onto it.
- **Any system:** `python stack_browser.py ["<zip or folder>"]`

Then pick an image folder from the list (a zip, a folder of zips, or a folder of unzipped files).

## More

- [Install guide](docs/INSTALL.md): get it, install, update, remove
- [User guide](docs/USER_GUIDE.md): what you can open, keys, features, files it writes, settings
- [Reading VisiView metadata](docs/VISIVIEW_METADATA.md): where VisiView keeps channel, pixel size, z step, time and camera
  entries, with a small read-only script ([tools/read_visiview_metadata.py](tools/read_visiview_metadata.py))
- [For developers](docs/DEVELOPER.md): code map, test

Sibling of the [Yokogawa CQ1 viewer](https://github.com/mschrmschr/yokogawa-cq1-viewer). Tested on Windows 10 with Python 3.10.

## License

MIT, see [LICENSE](LICENSE).
