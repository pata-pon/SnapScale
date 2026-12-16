# SnapScale — C++ edition

A tiny, zero-dependency command-line build of SnapScale's fit-to-file-size
engine (see `../docs/TARGET_SIZE.md`). Image loading, resizing and JPEG/PNG
encoding come from the public-domain **stb** single-header libraries vendored
in `third_party/` — no packages to install, no runtime DLLs.

## Build

Any C++17 compiler works:

```bash
g++  -O2 -std=c++17 -o snapscale snapscale.cpp -lm     # Linux/macOS/MinGW
zig c++ -O2 -std=c++17 -o snapscale.exe snapscale.cpp  # portable, no install
cl /O2 /std:c++17 snapscale.cpp                        # MSVC
```

## Usage

```
snapscale <input> <output> [--max-kb N | --max-mb N]
          [--format jpg|png|auto] [--strategy balanced|resolution|quality]
          [--quality 85]
```

Examples:

```bash
snapscale photo.jpg out.jpg --max-kb 500                          # balanced
snapscale photo.png out.png --max-kb 200 --strategy quality       # shrink only
snapscale big.jpg small.jpg --max-mb 1 --format jpg --quality 80
```

- KB = 1000 bytes. Exit code 0 = fits target, 2 = smallest possible is still
  over target (file is still written), 1 = usage/IO error.
- Strategies: `balanced` (quality ≥60 at full res if possible, else shrink +
  polish), `resolution` (drop quality first), `quality` (fixed quality, shrink).
- JPG/PNG only (stb has no WebP encoder). For WebP use the Python edition.
