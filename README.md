# SnapScale

A tiny, portable image tool with one headline feature: **fit an image under a
maximum file size — aspect ratio kept automatically.** It also resizes by exact
dimensions, applies black-and-white filters, crops, and adds text.

Flat, minimal frameless Qt interface — true anti-aliased vector rendering,
rounded squircle controls, matching dropdown and bloom color-picker sheets
(custom titlebar: drag to move, double-click to maximize, edge-drag to resize).
No install, no web browser, no Electron.

## Screenshots

<table>
  <tr>
    <td><img src="assets/screenshots/01-light.png" width="560" alt="SnapScale in light mode, Dimensions"></td>
    <td><img src="assets/screenshots/03-dark.png" width="560" alt="SnapScale in dark mode"></td>
  </tr>
  <tr>
    <td align="center">Light mode</td>
    <td align="center">Dark mode</td>
  </tr>
</table>

<p align="center"><img src="assets/screenshots/02-target-file-size.png" width="760" alt="Fit-to-file-size mode: 250 KB max, JPG, Balanced strategy"></p>

<p align="center"><img src="assets/screenshots/04-color-picker.png" width="300" alt="Bloom color picker"></p>

## The three editions

One algorithm (`docs/TARGET_SIZE.md`), three implementations — pick whichever
runs best on your machine. All are dependency-light and fast.

| Edition | Interface | Build | Size |
|---|---|---|---|
| **Python** (`snapscale_qt.py`, core in `snapscale.py`) | Full flat-design GUI (PySide6/Qt, anti-aliased) | `python snapscale_qt.py` · portable exe via `build.ps1` | ~90 MB exe |
| **C++** (`cpp/`) | CLI, zero runtime dependencies (vendored stb headers) | `g++ -O2 -std=c++17 -o snapscale cpp/snapscale.cpp` | ~0.8 MB |
| **Rust** (`rust/`) | CLI, pure-Rust codecs, LTO/stripped release | `cargo build --release` | small single binary |

The Python edition is the full app. The C++ and Rust editions are command-line
tools implementing the same fit-to-file-size engine, for scripting and for
machines where you want the smallest possible footprint.

## Quick start (Python GUI)

```bat
python snapscale_qt.py            :: sample photo loads so you can play immediately
python snapscale_qt.py photo.jpg  :: or open a specific image
```

The Qt GUI (`snapscale_qt.py`) reuses the image pipeline in `snapscale.py`;
the original Tkinter GUI in `snapscale.py` is still runnable as a lightweight
legacy fallback (`python snapscale.py`).

With no argument it loads `assets/Little bird color.*` if present (the sample
photo that ships in the repo folder), otherwise a built-in demo image.
Drag & drop images onto the window any time to open them (native Qt drop).

Dependencies: Pillow + PySide6-Essentials (`pip install -r requirements.txt`).

**Portable exe:** `.\build.ps1` → `dist\SnapScale.exe` (single file, copy anywhere;
you can also drag an image file onto it).

**Linux:** all three editions run as-is — Python needs a venv with
`requirements.txt` (Tk edition additionally needs your distro's Tk bindings,
e.g. `python3-tk` / `tk`; the Qt edition only needs PySide6):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python snapscale_qt.py photo.jpg   # or snapscale.py (Tk)
```

Verified on Omarchy/Arch: 34 pipeline unit tests pass; C++ and Rust CLIs fit a
565 KB noisy JPG under a 100 KB target; both GUIs launch under XWayland.

**CLI editions:**

```bash
# C++ (g++, clang, zig c++, or MSVC cl — any C++17 compiler)
g++ -O2 -std=c++17 -o snapscale cpp/snapscale.cpp -lm
./snapscale photo.jpg out.jpg --max-kb 500

# Rust
cargo build --release --manifest-path rust/Cargo.toml
./rust/target/release/snapscale photo.jpg out.jpg --max-kb 500 --strategy quality
```

## Headline feature: fit to a maximum file size

In the GUI, tick **File size** at the top of the sidebar (or pass `--max-kb` /
`--max-mb` on the CLIs):

1. Set the maximum size (KB = 1000 bytes) and format (JPG / WebP / PNG).
2. Pick a strategy:
   - **Balanced** — keep full resolution while quality ≥ 60 suffices, then shrink,
     then tune quality back up to fill the budget.
   - **Keep resolution** — drop quality first, shrink only as a last resort.
   - **Keep quality** — never touch quality; shrink pixels only.
3. The preview shows the estimated dimensions live; on export the fit is
   recomputed at full resolution so the result is guaranteed ≤ your max
   (or the smallest achievable, reported honestly in the status line).

Aspect ratio is always preserved and the image is never upscaled beyond its
original size. Algorithm details: [`docs/TARGET_SIZE.md`](docs/TARGET_SIZE.md).

## Everything else

### Resize by dimensions
- **Type an exact width or height** (Enter or click away fills in the other side).
- **Lock/unlock aspect ratio** — unlocked gives Stretch / Fit (pad) / Fill (crop) modes.
- **Scroll on the image** to resize the output ~5% per notch; **Shift+Scroll**
  zooms the preview only (drag to pan when zoomed).
- Scale % slider and preset widths (1920 / 1280 / 800 / 400, 1080×1080).

### Filters, crop & text
- **Black & white:** Classic Grayscale, Pure B&W Threshold (0–255 slider),
  High-Contrast Mono — plus Sepia, Pencil Sketch, Invert, Warm, Cool.
  The filter list is collapsed by default — click **Expand** to reveal it.
- Brightness/contrast, rotate/flip, drag-to-crop on the preview, text overlay
  drawn crisply at export size, margin/padding with color.
- Export PNG/JPG/WebP/BMP/TIFF; Ctrl+V pastes images from the clipboard.
- **Light/dark mode** toggle in the top-right corner.
- **Export settings** (bottom of the sidebar): exports default to the
  original image's folder; optionally choose a default export folder and a
  file-name prefix (e.g. `small-`) applied to every export. Saved across
  sessions in `snapscale_settings.json` next to the app.

### Shortcuts
`Ctrl+O` open · `Ctrl+S` export · `Ctrl+V` paste · `Esc` cancels crop mode.

## Performance notes

- Python preview works on a ≤1600px working copy with cached filter stages;
  full resolution is touched once, at export. The target-size search encodes
  trial sizes in memory (each size once, cached) — no temp files.
- C++: encode-to-memory search over stb codecs, `-O2`, no runtime DLLs.
- Rust: release profile with LTO, single codegen unit, stripped binary.

## Tests

```bat
python -m unittest -v test_snapscale   :: Python core (incl. target-size fit)
```

The C++ and Rust CLIs were verified against the same noise-photo targets
(JPG/PNG/WebP ≤ budget, aspect preserved).

## Credits & licenses

MIT for the code (`LICENSE`). Bundled third-party bits: Lucide icons (ISC,
`assets/icons/`) in the GUI and the public-domain/MIT stb headers in
`cpp/third_party/`. See `CREDITS.md`.
If you want to restyle it, `CREDITS.md` lists six license-verified free CC0
itch.io packs (Pixemith, Hearthmark, Flatus, Ninja Adventure, Top Bit
Studios, VerzatileDev) with credit lines.

## Project layout

```
snapscale_qt.py    Qt GUI (primary, anti-aliased PySide6 interface)
snapscale.py       Shared image pipeline + target-size engine (+ legacy Tk GUI)
test_snapscale.py  Unit tests
cpp/               C++ CLI edition (stb headers vendored in third_party/)
rust/              Rust CLI edition (Cargo project)
docs/              TARGET_SIZE.md — the shared fit algorithm spec
build.ps1          Builds dist\SnapScale.exe (Python edition, portable)
```