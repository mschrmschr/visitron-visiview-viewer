# Installation guide

[Back to the README](../README.md)

Two ways on Windows. Neither needs admin rights.

- **[Windows program](#windows-program-no-python)**: unzip and start. Nothing to install. Best if you only want to use the viewer.
- **With Python** (all sections below it): about 10-15 minutes the first time, most of it downloading. Works on any
  system, updates with `git pull`, and you can change the code.

**Contents:** [Windows program](#windows-program-no-python) · [What you need](#what-you-need) · [1 Install Miniconda](#1-install-miniconda-once) ·
[2 Get the viewer](#2-get-the-viewer) · [3 Create the environment](#3-create-the-python-environment-once) ·
[4 Check the installation](#4-check-the-installation) · [5 Start](#5-start) · [6 Settings](#6-optional-settings) ·
[Without conda](#without-conda-python--pip) · [Other systems](#other-systems) · [Update](#update-to-a-newer-version) ·
[Remove](#remove) · [Problems](#problems)

## Windows program (no Python)

1. On <https://github.com/mschrmschr/visitron-visiview-viewer/releases/latest> download
   `visitron-visiview-viewer-windows-<version>.zip` (about 75 MB).
2. Unzip it where you keep programs, e.g. `%USERPROFILE%\Programs\`. Do not start it from inside the zip.
   Keep all files of the folder together.
3. Double-click **`visitron-visiview-viewer.exe`**, or drag a zip or a data folder onto it. The first start takes 10-20 s.
   Tip: right-click the `.exe` → **Send to** → **Desktop (create shortcut)**.

"Windows protected your PC": the program is not signed with a paid certificate. Click **More info** → **Run anyway**.
Company PCs may block unsigned programs entirely; then use the Python way below or ask your IT.

Check the download (optional): each zip has a `.sha256.txt` next to it. In PowerShell,
`Get-FileHash <zip> -Algorithm SHA256` must show the same number.

Memory and data as for the Python way ([What you need](#what-you-need)); the program needs about 200 MB on disk instead of
the Python environment. Settings ([section 6](#6-optional-settings)) work the same, except `VISIVIEW_PYTHON`.

**Update:** download the new zip, delete the old folder, unzip the new one. **Remove:** delete the folder (and optionally
`%LOCALAPPDATA%\visitron-visiview-viewer\`).

Video export (MP4) works out of the box: ffmpeg is included (GPL v3, see `licenses\ffmpeg\` in the program folder).

## What you need

| | |
|---|---|
| System | Windows 10 or 11 (tested: Windows 10, Python 3.10). Other systems: see [Other systems](#other-systems) |
| Memory | 16 GB RAM or more recommended: VisiView stacks are read whole (a 2048 x 2048 x 41 stack is about 350 MB) and kept in memory (up to 40 % of the free RAM) |
| Disk | about 1.5 GB for the Python environment; thumbnails and kept files up to a few GB in `%LOCALAPPDATA%` (section [Files it writes](USER_GUIDE.md#16-files-it-writes)) |
| Network | only for the installation (packages from conda-forge) |
| Data | VisiView acquisitions: `.companion.ome` + `.ome.tif` stacks, single `.tif` snaps; zipped or not. They are only read |

## 1. Install Miniconda (once)

Skip this if Anaconda or Miniconda is already installed (Start menu has **Anaconda Prompt**).

1. Download **Miniconda** for Windows (64-bit) from <https://www.anaconda.com/download/success> (section "Miniconda
   Installers"). Anaconda works too; it is larger.
2. Run the installer: **Just Me**, keep the suggested folder (`%USERPROFILE%\miniconda3`), leave **"Add Miniconda3 to my
   PATH"** unticked.
3. Open **Anaconda Prompt (miniconda3)** from the Start menu and type `conda --version`: it prints a version number.

All `conda` commands below are typed in the **Anaconda Prompt**, not in the normal command window.

## 2. Get the viewer

**Option A, without git (simplest):**

1. On <https://github.com/mschrmschr/visitron-visiview-viewer> click the green **Code** button → **Download ZIP**.
2. Unzip it where you keep programs, e.g. `%USERPROFILE%\Programs\`. The folder is called `visitron-visiview-viewer-main`;
   rename it to `visitron-visiview-viewer` (the steps below use that name). Keep all files together.

**Option B, with git** (makes updating one command):

```
cd %USERPROFILE%\Programs
git clone https://github.com/mschrmschr/visitron-visiview-viewer.git
```

## 3. Create the Python environment (once)

The viewer runs in its own conda environment named **`visiview-viewer`**, so it does not change any other Python on the
computer. In the Anaconda Prompt:

```
cd %USERPROFILE%\Programs\visitron-visiview-viewer
conda env create -f environment.yml
```

This reads [`environment.yml`](../environment.yml) and installs from **conda-forge** only:

| Package | Why |
|---|---|
| python 3.10 | the language |
| numpy | image arrays |
| tifffile | reading `.ome.tif` / `.tif` (and the MetaMorph tags of snaps) |
| matplotlib-base | drawing the picture in the window |
| pillow | PNG export, icons, thumbnails |
| tk | the window toolkit (tkinter) |
| imageio-ffmpeg (pip) | MP4 videos; brings its own ffmpeg. Without it, videos are saved as TIFF series |

It ends with `To activate this environment, use $ conda activate visiview-viewer`. Check that it is there:

```
conda env list
```

lists `visiview-viewer` with its folder.

## 4. Check the installation

```
conda activate visiview-viewer
python -c "import numpy, tifffile, matplotlib, PIL, tkinter; print('packages ok')"
python tests/test_synthetic.py
```

The test writes a small made-up VisiView acquisition (a folder and a zip) into a temporary folder, reads every plane back,
opens the window off-screen and switches through the views. It ends with **`synthetic test ok`** (a window may flash
briefly) and deletes what it wrote.

## 5. Start

- Double-click **`start_viewer.bat`** in the viewer folder. It finds the `visiview-viewer` environment by itself (in
  `%USERPROFILE%\miniconda3`, `%USERPROFILE%\anaconda3`, `%LOCALAPPDATA%\...` or `%ProgramData%\...`); you do not need to
  activate anything.
- Drag a zip or a data folder onto `start_viewer.bat` to open it directly.
- Desktop shortcut: right-click `start_viewer.bat` → **Send to** → **Desktop (create shortcut)**.
- From the Anaconda Prompt: `conda activate visiview-viewer`, then `python stack_browser.py ["<zip or folder>"]`.

Then pick an image folder: [user guide, section 1](USER_GUIDE.md#1-start).

## 6. Optional settings

Environment variables (all optional; full list in the [user guide, section 17](USER_GUIDE.md#17-settings)):

| Variable | Use |
|---|---|
| `VISIVIEW_DATA_ROOT` | the folder with your zips (or unzipped data): its list opens at every start |
| `VISIVIEW_PYTHON` | the `python.exe` that `start_viewer.bat` should use (an environment with another name or a venv) |
| `VISIVIEW_STORE_MB` | memory for read files, e.g. `8000` on a computer with little RAM |

Set one permanently for your user (normal command window or Anaconda Prompt; takes effect in windows opened afterwards):

```
setx VISIVIEW_DATA_ROOT "%USERPROFILE%\data\visiview_zips"
```

Remove it again: Windows Settings → "Edit environment variables for your account", or `reg delete HKCU\Environment /v VISIVIEW_DATA_ROOT /f`.

## Without conda (Python + pip)

With Python 3.10 or newer from <https://www.python.org> (its Windows installer includes tkinter):

```
cd %USERPROFILE%\Programs\visitron-visiview-viewer
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python tests/test_synthetic.py
```

Then either start with `python stack_browser.py` in the activated venv, or set
`VISIVIEW_PYTHON` to `%USERPROFILE%\Programs\visitron-visiview-viewer\.venv\Scripts\python.exe` and use `start_viewer.bat`.

## Other systems

Not tested. The code is plain Python + tkinter; `start_viewer.bat` and a few Windows-only extras (Show file in Explorer,
the dark title bar) are Windows-only. On Linux / macOS: `conda env create -f environment.yml`, `conda activate
visiview-viewer`, `python stack_browser.py`. On Linux without conda, tkinter comes from the system package (e.g.
`python3-tk`).

## Update to a newer version

- **Option A (ZIP):** download the ZIP again and replace the folder.
- **Option B (git):** in the viewer folder: `git pull`.
- If `environment.yml` changed: `conda env update -f environment.yml --prune` (Anaconda Prompt, viewer folder).

Your kept files are not in the viewer folder ([Files it writes](USER_GUIDE.md#16-files-it-writes)), so replacing the folder
loses nothing.

## Remove

1. `conda env remove -n visiview-viewer` (Anaconda Prompt).
2. Delete the viewer folder.
3. Optional: delete `%LOCALAPPDATA%\visitron-visiview-viewer\` (thumbnails, tile placements, kept MIPs).
4. Optional: remove variables you set with `setx` (section 6).

## Problems

| What you see | What to do |
|---|---|
| `conda` is not recognised | use the **Anaconda Prompt**, not the normal command window |
| `conda env create` fails with an SSL or connection error | a proxy or firewall blocks conda-forge: ask your IT for the proxy and set it with `conda config --set proxy_servers.https http://<proxy>:<port>`, or use the [pip route](#without-conda-python--pip) |
| `CondaValueError: prefix already exists` | the environment exists: `conda env update -f environment.yml --prune`, or remove it first (`conda env remove -n visiview-viewer`) |
| Double-click on `start_viewer.bat` shows "Could not start ..." | the environment is missing or has another name: do step 3, or set `VISIVIEW_PYTHON` |
| The window closes at once without a message | start with `start_viewer.bat` (it puts the environment's DLL folders on PATH), not the environment's `python.exe` directly; or run `python stack_browser.py` in the activated environment to see the error |
| `ModuleNotFoundError: No module named 'tkinter'` | pip route: install Python from python.org (with "tcl/tk and IDLE" ticked); Linux: `python3-tk` |
| Videos are saved as TIFF, not MP4 | `imageio-ffmpeg` is missing: `pip install imageio-ffmpeg` in the activated environment |
| Windows asks whether to run the `.bat` | it is a plain text file: right-click → Edit shows what it does |
| Windows program: "Windows protected your PC" | **More info** → **Run anyway** (unsigned program); blocked on company PCs: use the Python way |
| Windows program: nothing happens / error about missing files | unzip the whole folder first; do not move the `.exe` out of its folder |
| Slow or "out of memory" on large scans | set `VISIVIEW_STORE_MB` lower, or `VISIVIEW_LITE=1` ([settings](USER_GUIDE.md#17-settings)) |
