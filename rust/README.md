# SnapScale — Rust edition

A small, single-binary command-line build of SnapScale's fit-to-file-size
engine (see `../docs/TARGET_SIZE.md`), using the pure-Rust `image` crate
(JPEG/PNG/WebP/BMP/GIF decode; JPEG/PNG/WebP encode). The release profile
enables LTO, one codegen unit and stripping for a tiny, fast binary.

## Build

```bash
cargo build --release
# binary: target/release/snapscale(.exe)
```

## Usage

```
snapscale <input> <output> [--max-kb N | --max-mb N]
          [--format jpg|webp|png|auto] [--strategy balanced|resolution|quality]
          [--quality 85]
```

Examples:

```bash
snapscale photo.jpg out.jpg --max-kb 500
snapscale photo.png out.webp --max-kb 300 --strategy quality
```

- KB = 1000 bytes. Exit code 0 = fits target, 2 = smallest possible is still
  over target (file is still written), 1 = usage/IO error.
- Strategies: `balanced` (quality ≥60 at full res if possible, else shrink +
  polish), `resolution` (drop quality first), `quality` (fixed quality, shrink).
- Note: the `image` crate's WebP encoder is lossless-only, so WebP fits by
  scaling (like PNG). JPEG uses the full quality search.
