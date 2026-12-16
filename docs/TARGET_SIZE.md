# Fit-to-target-file-size algorithm (shared spec)

All three SnapScale implementations (Python GUI, C++ CLI, Rust CLI) implement
the same algorithm, so a given input/target/strategy produces the same output
dimensions in each (byte counts may differ slightly per encoder library).

## Goal

Given an image and a maximum file size in bytes, find output dimensions
`(w, h)` that **preserve the source aspect ratio** (`h = round(w * src_h / src_w)`),
never upscale beyond the source size, and encode to **≤ target bytes** whenever
that is achievable.

## Strategies

| Strategy | Behaviour |
|---|---|
| `balanced` (default) | 1. Try the full size, dropping JPEG/WebP quality (search 97 → 35). If a quality ≥ 60 fits, done. 2. Otherwise binary-search the largest width that fits at the base quality (default 85, or the app's quality slider). 3. Polish: binary-search quality at that width to fill the budget. |
| `resolution` | Keep the full pixel dimensions if *any* quality ≥ 35 fits; otherwise fall back to the balanced path. |
| `quality` | Keep the base quality exactly; binary-search only the width. The user's quality setting is never traded away. |

PNG is lossless (no quality), so all strategies binary-search width only.

## Search details

- Encoded size is assumed monotonic in both width and quality, enabling
  binary search (~7 encodes per quality search, ~11 per width search).
- Every trial encode is cached by `(width, quality)`, so no size is encoded twice.
- A final step-down guard (×0.97, up to 80 iterations, floor width 16px)
  handles rare non-monotonic encoder behaviour (PNG filtering, JPEG blocks).
- If even the smallest candidate exceeds the target, the smallest candidate
  is written anyway and reported as over target (exit code 2 in the CLIs).
- KB means 1000 bytes in SnapScale (the stricter, upload-limit convention).

## Formats

- **JPEG** — quality search; alpha flattened onto white.
- **WebP** — quality search in Python (libwebp via Pillow); lossless scale-only
  in Rust (the `image` crate's WebP encoder is lossless-only).
- **PNG** — width search only.

## Where it runs

- **Python** (`snapscale.py`): GUI estimates on a ≤1600px working copy
  (debounced, cached); export recomputes the exact fit at full resolution.
- **C++** (`cpp/snapscale.cpp`): single-file CLI using stb_image / stb_image_write /
  stb_image_resize2 (vendored in `cpp/third_party/`, public domain/MIT).
- **Rust** (`rust/`): single-binary CLI using the pure-Rust `image` crate,
  built with LTO + strip for size/speed.
