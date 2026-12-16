#!/usr/bin/env python3
"""
SnapScale — a lightweight, portable desktop image tool (flat design).

Headline feature: fit an image under a maximum file size while keeping its
aspect ratio (see docs/TARGET_SIZE.md; C++ and Rust CLI editions implement
the same algorithm in cpp/ and rust/). Also: resize by exact dimensions
(type, presets, or scroll the preview), zoom with Shift+Scroll, crop, add
margins/text, adjust brightness/contrast, rotate/flip, and apply simple
filters (collapsed by default) including three black-and-white looks.

Dependencies: Pillow only (plus the stdlib Tkinter GUI).
Run:  python snapscale.py [image-path]
Build a portable exe:  pyinstaller --onefile --windowed --name SnapScale snapscale.py
"""

import colorsys
import io
import json
import os
import re
import sys
import math
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
except Exception:  # drag-and-drop is optional; the app runs fine without it
    TkinterDnD = None
    DND_FILES = None

from PIL import (
    Image,
    ImageChops,
    ImageTk,
    ImageDraw,
    ImageEnhance,
    ImageFilter,
    ImageFont,
    ImageGrab,
    ImageOps,
)

APP_NAME = "SnapScale"
VERSION = "1.0.0"
MAX_WORKING_DIM = 1600          # preview works on a downscaled copy; export uses full res
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")

# --------------------------------------------------------------------------
# Flat design themes (light / dark). Widgets read the C_* globals at build
# time; switching theme mutates them and rebuilds the window (see toggle_theme).
# --------------------------------------------------------------------------
THEMES = {
    "light": {
        "bg": "#eceff3", "panel": "#ffffff", "panel2": "#ffffff", "hover": "#f0f2f6",
        "line": "#d5dbe3", "text": "#1e2430", "muted": "#68707d",
        "accent": "#2563eb", "accent_dark": "#1d4ed8", "green": "#16a34a",
        "preview_bg": "#e3e7ee", "inset": "#ffffff", "trough": "#dfe4ec",
        "card": "#eaf0fe", "scroll_thumb": "#c3cad4", "scroll_trough": "#eef0f3",
    },
    "dark": {
        "bg": "#101216", "panel": "#191c21", "panel2": "#22262e", "hover": "#2b313c",
        "line": "#2c313a", "text": "#e9ebef", "muted": "#9aa3af",
        "accent": "#4c8dff", "accent_dark": "#2f6fe4", "green": "#4ade80",
        "preview_bg": "#0a0c0f", "inset": "#191c21", "trough": "#262b33",
        "card": "#1b2740", "scroll_thumb": "#454e5c", "scroll_trough": "#14171c",
    },
}


def _apply_palette(name):
    t = THEMES[name]
    globals().update({
        "C_BG": t["bg"], "C_PANEL": t["panel"], "C_PANEL2": t["panel2"], "C_HOVER": t["hover"],
        "C_LINE": t["line"], "C_TEXT": t["text"], "C_MUTED": t["muted"],
        "C_ACCENT": t["accent"], "C_ACCENT_D": t["accent_dark"], "C_GREEN": t["green"],
        "C_PREVIEW_BG": t["preview_bg"], "C_INSET": t["inset"], "C_TROUGH": t["trough"],
        "C_CARD": t["card"], "C_SCROLL_THUMB": t["scroll_thumb"], "C_SCROLL_TROUGH": t["scroll_trough"],
    })


_apply_palette("light")

TEXT_POSITIONS = [
    "Bottom center", "Bottom left", "Bottom right",
    "Top center", "Top left", "Top right",
    "Center",
]
RESIZE_MODES = ["Stretch", "Fit (pad)", "Fill (crop)"]

FILTERS = [
    ("none", "Original"),
    ("grayscale", "Classic Grayscale"),
    ("threshold", "Pure B&W Threshold"),
    ("highcontrast", "High-Contrast Mono"),
    ("sepia", "Sepia Vintage"),
    ("sketch", "Pencil Sketch"),
    ("invert", "Invert"),
    ("warm", "Warm Tone"),
    ("cool", "Cool Tone"),
]


# --------------------------------------------------------------------------
# Small pure helpers (unit-testable, no GUI)
# --------------------------------------------------------------------------
def clamp(value, lo, hi):
    return max(lo, min(hi, value))


def hex_to_rgb(value):
    """'#ff8800' / 'ff8800' -> (255, 136, 0); invalid -> None."""
    if not value:
        return None
    s = str(value).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return None
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def rgb_to_hex(rgb):
    return "#{:02x}{:02x}{:02x}".format(
        clamp(int(rgb[0]), 0, 255), clamp(int(rgb[1]), 0, 255), clamp(int(rgb[2]), 0, 255)
    )


def locked_height(width, aspect_h_over_w):
    return max(1, int(round(width * aspect_h_over_w)))


def locked_width(height, aspect_h_over_w):
    if aspect_h_over_w <= 0:
        return height
    return max(1, int(round(height / aspect_h_over_w)))


def wheel_resize_size(w, h, delta, lock, aspect_h_over_w):
    """Plain mouse-wheel resize: one notch ~= +/-5% of the output size."""
    if not delta:
        return w, h
    steps = max(1, int(abs(delta) // 120)) if abs(delta) >= 40 else 1
    factor = 1.05 ** (steps * (1 if delta > 0 else -1))
    new_w = clamp(int(round(w * factor)), 1, 20000)
    if lock:
        new_h = locked_height(new_w, aspect_h_over_w)
    else:
        new_h = clamp(int(round(h * factor)), 1, 20000)
    return new_w, new_h


def compose_crop(old, new_relative):
    """Compose a crop drawn on an already-cropped preview with the old crop."""
    if old is None:
        return tuple(new_relative)
    ox0, oy0, ox1, oy1 = old
    nx0, ny0, nx1, ny1 = new_relative
    return (
        ox0 + (ox1 - ox0) * nx0,
        oy0 + (oy1 - oy0) * ny0,
        ox0 + (ox1 - ox0) * nx1,
        oy0 + (oy1 - oy0) * ny1,
    )


def final_size(out_w, out_h, margin_pct):
    pad = int(round(out_w * (margin_pct or 0) / 100.0))
    return out_w + 2 * pad, out_h + 2 * pad


def _lut(multiplier, offset=0.0):
    return [clamp(int(round(i * multiplier + offset)), 0, 255) for i in range(256)]


def _channel_scale(rgb, r_mul, g_mul, b_mul, r_off=0.0, g_off=0.0, b_off=0.0):
    r, g, b = rgb.split()
    r = r.point(_lut(r_mul, r_off))
    g = g.point(_lut(g_mul, g_off))
    b = b.point(_lut(b_mul, b_off))
    return Image.merge("RGB", (r, g, b))


def replace_color(rgb, target, replacement, tolerance):
    """
    Replace every pixel within `tolerance` (per channel) of `target` with
    `replacement`. Done entirely with Pillow mask ops (C-speed, no pixel loop).
    """
    if rgb.mode != "RGB":
        rgb = rgb.convert("RGB")
    tol = clamp(int(tolerance), 0, 255)
    channels = rgb.split()
    mask = None
    for ch, t in zip(channels, target):
        diff = ImageChops.difference(ch, Image.new("L", ch.size, int(t)))
        m = diff.point([255 if i <= tol else 0 for i in range(256)])
        mask = m if mask is None else ImageChops.darker(mask, m)
    if mask is None:
        return rgb.copy()
    repl_img = Image.new("RGB", rgb.size, tuple(int(c) for c in replacement))
    return Image.composite(repl_img, rgb, mask)


def apply_filter(rgb, name, threshold=128):
    """Apply a named filter to an RGB image. Alpha is handled by the caller."""
    if rgb.mode != "RGB":
        rgb = rgb.convert("RGB")
    if not name or name == "none":
        return rgb.copy()
    if name == "grayscale":
        return rgb.convert("L").convert("RGB")
    if name == "threshold":
        t = clamp(int(threshold), 0, 255)
        return rgb.convert("L").point([255 if i >= t else 0 for i in range(256)]).convert("RGB")
    if name == "highcontrast":
        gray = ImageOps.autocontrast(rgb.convert("L"), cutoff=0)
        gray = ImageEnhance.Contrast(gray).enhance(1.45)
        # gentle S-curve LUT for extra punch
        lut = []
        for i in range(256):
            v = 128 + (i - 128) * 1.25
            lut.append(clamp(int(round(v)), 0, 255))
        return gray.point(lut).convert("RGB")
    if name == "sepia":
        return ImageOps.colorize(rgb.convert("L"), black=(43, 24, 10), white=(255, 233, 190))
    if name == "sketch":
        gray = rgb.convert("L")
        radius = clamp(min(gray.size) // 220, 1, 6)
        blurred = gray.filter(ImageFilter.GaussianBlur(radius))
        edges = ImageChops.subtract(gray, blurred, scale=3.0, offset=0)
        sketch = ImageOps.autocontrast(ImageOps.invert(edges), cutoff=0)
        return ImageEnhance.Contrast(sketch).enhance(1.3).convert("RGB")
    if name == "invert":
        return ImageOps.invert(rgb)
    if name == "warm":
        return _channel_scale(rgb, 1.12, 1.0, 0.88, r_off=6)
    if name == "cool":
        return _channel_scale(rgb, 0.90, 1.0, 1.13, g_off=3, b_off=8)
    return rgb.copy()


def load_font(size):
    size = max(6, int(size))
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for path in candidates:
        try:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def add_text(img, text, size_pct, color_rgb, position):
    """Draw text (shrunk automatically to fit) onto a copy of img."""
    text = (text or "").strip()
    if not text:
        return img
    out = img.copy()
    draw = ImageDraw.Draw(out)
    w, h = out.size
    is_rgba = out.mode == "RGBA"
    size = max(8, int(round(w * size_pct / 100.0)))
    font = load_font(size)
    # shrink-to-fit
    for _ in range(30):
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if tw <= max(10, int(w * 0.92)) or size <= 8:
            break
        size = max(8, int(size * 0.9))
        font = load_font(size)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pos = (position or "Bottom center").lower()
    inset = max(6, int(size * 0.7))
    if "left" in pos:
        x = inset - bbox[0]
    elif "right" in pos:
        x = w - inset - tw - bbox[0]
    else:
        x = (w - tw) // 2 - bbox[0]
    if pos.startswith("top"):
        y = inset - bbox[1]
    elif pos.startswith("center"):
        y = (h - th) // 2 - bbox[1]
    else:
        y = h - inset - th - bbox[1]
    stroke_w = max(1, size // 28)
    shadow = (0, 0, 0, 200) if is_rgba else (0, 0, 0)
    fill = tuple(color_rgb) + (255,) if is_rgba else tuple(color_rgb)
    off = max(1, size // 22)
    draw.text((x + off, y + off), text, font=font, fill=shadow, stroke_width=stroke_w, stroke_fill=shadow)
    draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_w, stroke_fill=shadow)
    return out


def _separate(img):
    """Return (rgb, alpha-or-None) without destroying RGB values."""
    if img.mode == "RGBA":
        rgba = img.copy()
        return rgba.convert("RGB"), rgba.split()[3]
    if img.mode == "LA" or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        return rgba.convert("RGB"), rgba.split()[3]
    return img.convert("RGB"), None


def _merge(rgb, alpha):
    if alpha is None:
        return rgb
    return Image.merge("RGBA", list(rgb.split()) + [alpha])


def render_stage(base, rotate_cw=0, flip_h=False, flip_v=False, crop_frac=None,
                 brightness=100, contrast=100,
                 filter_name="none", threshold=128):
    """
    Stage 1 (cacheable): orient -> crop -> brightness/contrast -> filter.
    Returns (rgb, alpha-or-None). Input is never mutated.
    """
    rgb, alpha = _separate(base)
    deg = int(rotate_cw) % 360
    transpose_map = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}

    def apply(op):
        nonlocal rgb, alpha
        rgb = op(rgb)
        if alpha is not None:
            alpha = op(alpha)

    if flip_h:
        apply(ImageOps.mirror)
    if flip_v:
        apply(ImageOps.flip)
    if deg in transpose_map:
        t = transpose_map[deg]
        apply(lambda im, t=t: im.transpose(t))
    if crop_frac:
        w, h = rgb.size
        x0, y0, x1, y1 = crop_frac
        box = (
            clamp(int(round(x0 * w)), 0, w - 1),
            clamp(int(round(y0 * h)), 0, h - 1),
            clamp(int(round(x1 * w)), 1, w),
            clamp(int(round(y1 * h)), 1, h),
        )
        if box[2] > box[0] and box[3] > box[1]:
            apply(lambda im, b=box: im.crop(b))
    if abs(brightness - 100) > 0.01:
        rgb = ImageEnhance.Brightness(rgb).enhance(brightness / 100.0)
    if abs(contrast - 100) > 0.01:
        rgb = ImageEnhance.Contrast(rgb).enhance(contrast / 100.0)
    rgb = apply_filter(rgb, filter_name, threshold)
    return rgb, alpha


def render_finish(stage_rgb, stage_alpha, out_w, out_h, mode="Stretch", bg=(255, 255, 255),
                  margin_pct=0, text="", text_size_pct=6, text_color=(255, 255, 255),
                  text_position="Bottom center", resample=Image.LANCZOS):
    """
    Stage 2: resize (Stretch/Fit/Fill) -> margin padding -> text.
    The stage images are not mutated (resize/margin always create new images).
    """
    rgb = stage_rgb
    alpha = stage_alpha
    out_w = max(1, int(out_w))
    out_h = max(1, int(out_h))
    mode = (mode or "Stretch").lower()
    w, h = rgb.size

    if mode.startswith("fit"):
        scale = min(out_w / w, out_h / h)
        nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        new_rgb = Image.new("RGB", (out_w, out_h), tuple(bg))
        new_rgb.paste(rgb.resize((nw, nh), resample), ((out_w - nw) // 2, (out_h - nh) // 2))
        rgb = new_rgb
        if alpha is not None:
            new_a = Image.new("L", (out_w, out_h), 255)
            new_a.paste(alpha.resize((nw, nh), resample), ((out_w - nw) // 2, (out_h - nh) // 2))
            alpha = new_a
    elif mode.startswith("fill"):
        scale = max(out_w / w, out_h / h)
        nw, nh = max(1, int(math.ceil(w * scale))), max(1, int(math.ceil(h * scale)))
        rgb_big = rgb.resize((nw, nh), resample)
        x0, y0 = (nw - out_w) // 2, (nh - out_h) // 2
        rgb = rgb_big.crop((x0, y0, x0 + out_w, y0 + out_h))
        if alpha is not None:
            alpha_big = alpha.resize((nw, nh), resample)
            alpha = alpha_big.crop((x0, y0, x0 + out_w, y0 + out_h))
    else:  # stretch
        rgb = rgb.resize((out_w, out_h), resample)
        if alpha is not None:
            alpha = alpha.resize((out_w, out_h), resample)

    margin_pct = float(margin_pct or 0)
    if margin_pct > 0:
        pad = int(round(out_w * margin_pct / 100.0))
        if pad > 0:
            nw, nh = out_w + 2 * pad, out_h + 2 * pad
            new_rgb = Image.new("RGB", (nw, nh), tuple(bg))
            new_rgb.paste(rgb, (pad, pad))
            rgb = new_rgb
            if alpha is not None:
                new_a = Image.new("L", (nw, nh), 255)
                new_a.paste(alpha, (pad, pad))
                alpha = new_a

    img = _merge(rgb, alpha)
    img = add_text(img, text, text_size_pct, text_color, text_position)
    return img


def full_pipeline(base, out_w, out_h, **kwargs):
    """Stage kwargs go to render_stage; the rest to render_finish."""
    stage_keys = {"rotate_cw", "flip_h", "flip_v", "crop_frac", "brightness", "contrast",
                  "filter_name", "threshold"}
    stage_kw = {k: v for k, v in kwargs.items() if k in stage_keys}
    finish_kw = {k: v for k, v in kwargs.items() if k not in stage_keys}
    rgb, alpha = render_stage(base, **stage_kw)
    return render_finish(rgb, alpha, out_w, out_h, **finish_kw)


def make_demo_image(size=(960, 640)):
    """A cheerful built-in sample so the app is useful the second it opens."""
    sw, sh = 240, 160
    small = Image.new("RGB", (sw, sh))
    px = small.load()
    for y in range(sh):
        for x in range(sw):
            r = int(40 + 190 * (x / sw) * 0.4 + 120 * (y / sh))
            g = int(90 + 130 * (y / sh))
            b = int(220 - 120 * (x / sw))
            px[x, y] = (clamp(r, 0, 255), clamp(g, 0, 255), clamp(b, 0, 255))
    img = small.resize(size, Image.BICUBIC)
    d = ImageDraw.Draw(img)
    w, h = size
    d.ellipse([w * 0.68, h * 0.08, w * 0.86, h * 0.36], fill=(255, 186, 60))
    d.polygon([(0, h * 0.78), (w * 0.30, h * 0.42), (w * 0.55, h * 0.78)], fill=(38, 52, 84))
    d.polygon([(w * 0.38, h * 0.82), (w * 0.68, h * 0.48), (w, h * 0.82)], fill=(30, 96, 120))
    d.rectangle([w * 0.06, h * 0.84, w * 0.22, h * 0.94], fill=(235, 60, 60))
    d.rectangle([w * 0.26, h * 0.84, w * 0.42, h * 0.94], fill=(60, 200, 90))
    d.rectangle([w * 0.46, h * 0.84, w * 0.62, h * 0.94], fill=(70, 130, 245))
    font = load_font(54)
    d.text((w * 0.07, h * 0.10), "SnapScale demo", font=font, fill=(255, 255, 255),
           stroke_width=2, stroke_fill=(0, 0, 0))
    font2 = load_font(28)
    d.text((w * 0.07, h * 0.20), "Open an image to make it yours", font=font2, fill=(255, 255, 255),
           stroke_width=1, stroke_fill=(0, 0, 0))
    return img


def _normalize_loaded(img):
    img.load()
    try:
        if getattr(img, "is_animated", False):
            img.seek(0)
    except Exception:
        pass
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        return img.convert("RGBA")
    return img.convert("RGB")


# --------------------------------------------------------------------------
# Target file-size core (shared algorithm — see docs/TARGET_SIZE.md)
# --------------------------------------------------------------------------
def encode_image_bytes(img, fmt, quality=90):
    # Encode an image to bytes in memory (JPEG / WebP / PNG). Alpha is
    # flattened onto white for JPEG, matching the export path exactly.
    fmt = (fmt or "jpg").lower().lstrip(".")
    if fmt == "jpeg":
        fmt = "jpg"
    buf = io.BytesIO()
    if fmt == "jpg":
        out = img
        if out.mode == "RGBA":
            bg = Image.new("RGB", out.size, (255, 255, 255))
            bg.paste(out, (0, 0), out.split()[3])
            out = bg
        elif out.mode != "RGB":
            out = out.convert("RGB")
        out.save(buf, format="JPEG", quality=int(quality), optimize=True)
    elif fmt == "webp":
        img.save(buf, format="WEBP", quality=int(quality), method=4)
    elif fmt == "png":
        img.save(buf, format="PNG", optimize=True)
    else:
        raise ValueError(f"Unsupported target format: {fmt}")
    return buf.getvalue()


def fit_to_target_bytes(render, src_w, src_h, fmt, target_bytes, strategy="balanced", base_quality=85):
    # Find (width, height, quality, nbytes) keeping the aspect ratio of
    # src_w x src_h, such that render(w, h) encoded as fmt fits target_bytes.
    # render(w, h) must return a PIL image of exactly w x h pixels.
    # Strategies: "resolution" (keep pixels, drop quality first),
    # "quality" (keep base_quality, shrink pixels first),
    # "balanced" (drop quality to a floor, then shrink, then polish quality).
    # Never upscales beyond the source size. Binary searches assume encoded
    # size grows monotonically with width/quality; a final step-down guard
    # handles the rare non-monotonic PNG/JPEG cases. Results are cached per
    # (width, quality) so each trial size is encoded at most once.
    fmt = (fmt or "jpg").lower().lstrip(".")
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in ("jpg", "webp", "png"):
        raise ValueError(f"Unsupported target format: {fmt}")
    target = max(1, int(target_bytes))
    aspect = src_h / src_w
    min_w = min(16, src_w)
    cache = {}

    def dims(w):
        return (w, max(1, int(round(w * aspect))))

    def size_at(w, q):
        key = (w, None if fmt == "png" else q)
        if key not in cache:
            ww, hh = dims(w)
            cache[key] = len(encode_image_bytes(render(ww, hh), fmt, q or 90))
        return cache[key]

    def search_quality(w, qlo, qhi):
        lo, hi, ans = qlo, qhi, None
        while lo <= hi:
            mid = (lo + hi) // 2
            if size_at(w, mid) <= target:
                ans = (mid, size_at(w, mid))
                lo = mid + 1
            else:
                hi = mid - 1
        return ans

    def search_width(q):
        lo, hi, ans = min_w, src_w, None
        while lo <= hi:
            mid = (lo + hi) // 2
            if size_at(mid, q) <= target:
                ans = (mid, size_at(mid, q))
                lo = mid + 1
            else:
                hi = mid - 1
        return ans

    if fmt == "png":
        n0 = size_at(src_w, None)
        if n0 <= target:
            ww, hh = dims(src_w)
            return (ww, hh, None, n0)
        found = search_width(None)
        w = found[0] if found else min_w
        guard = 0
        while size_at(w, None) > target and w > min_w and guard < 60:
            w = max(min_w, int(w * 0.97))
            guard += 1
        ww, hh = dims(w)
        return (ww, hh, None, size_at(w, None))

    q_base = clamp(int(base_quality), 50, 95)
    native_candidate = None
    if strategy in ("balanced", "resolution"):
        found_q = search_quality(src_w, 35, 97)
        if found_q and (strategy == "resolution" or found_q[0] >= 60):
            ww, hh = dims(src_w)
            return (ww, hh, found_q[0], found_q[1])
        native_candidate = found_q

    if size_at(src_w, q_base) <= target:
        w = src_w
    else:
        found_w = search_width(q_base)
        w = found_w[0] if found_w else min_w
    guard = 0
    while size_at(w, q_base) > target and w > min_w and guard < 80:
        w = max(min_w, int(w * 0.97))
        guard += 1

    if strategy == "quality":
        ww, hh = dims(w)
        return (ww, hh, q_base, size_at(w, q_base))

    found_q = search_quality(w, 35, 97)
    if found_q:
        ww, hh = dims(w)
        return (ww, hh, found_q[0], found_q[1])
    if native_candidate:
        ww, hh = dims(src_w)
        return (ww, hh, native_candidate[0], native_candidate[1])
    ww, hh = dims(w)
    return (ww, hh, 35, size_at(w, 35))


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
def _asset_path(relative):
    """Find a bundled asset both in dev (next to this file) and in the exe."""
    for root in (getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.abspath(__file__))):
        if root:
            path = os.path.join(root, relative)
            if os.path.exists(path):
                return path
    return None


# --------------------------------------------------------------------------
# Modern squircle-ish widgets (rendered as supersampled PIL images on Canvas)
# --------------------------------------------------------------------------
def _rounded_fill_image(w, h, radius, fill, outline=None):
    scale = 2
    img = Image.new("RGBA", (max(1, w * scale), max(1, h * scale)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = max(1, min(radius * scale, (min(w, h) * scale) // 2 - 1))
    kw = {"width": 2} if outline else {}
    d.rounded_rectangle([1, 1, w * scale - 2, h * scale - 2], radius=r,
                        fill=fill, outline=outline, **kw)
    return img.resize((max(1, w), max(1, h)), Image.LANCZOS)


def slider_value_from_frac(frac, lo, hi, integer=False):
    value = lo + clamp(float(frac), 0.0, 1.0) * (hi - lo)
    return int(round(value)) if integer else float(value)


def sanitize_prefix(value):
    # A filename prefix must never contain path separators or wildcards.
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(value or ""))
    return cleaned.strip()


def parse_drop_data(data, splitlist=None):
    # TkDnD delivers dropped paths as a Tcl list ("{C:/a b.png} C:/c.png").
    if splitlist is not None:
        try:
            return [str(p) for p in splitlist(data) if str(p)]
        except Exception:
            pass
    paths = []
    for brace, plain in re.findall(r"\{([^{}]+)\}|(\S+)", data or ""):
        paths.append((brace or plain).strip().strip('"'))
    return [p for p in paths if p]


class RoundedButton:
    """Flat button with iOS-squircle corners, drawn on a Canvas.

    API-compatible with the tk.Button subset this app uses:
    pack/pack_forget/configure(text/bg/fg/state/image)/cget(text/bg/image/state).
    """

    def __init__(self, parent, text, command, accent=False, width=None, padx=12,
                 icon_name=None, icon_photo=None, font=("Segoe UI", 10), height=34, hover_bg=None):
        self.command = command
        self.text = text
        self.accent = accent
        self.enabled = True
        self._hover = False
        self._pressed = False
        self._is_active = bool(accent)
        self._icon_name = icon_name
        self._photo_override = icon_photo
        self._hover_bg = hover_bg
        self._base_bg = C_ACCENT if accent else C_PANEL2
        self._fg = "#ffffff" if accent else C_TEXT
        self.font_obj = tkfont.Font(font=font)
        self._padx = padx
        self._h = int(height)
        self._w = self._measure()
        if width:
            try:
                self._w = max(self._w, int(width))
            except Exception:
                pass
        self.frame = tk.Frame(parent, bg=C_PANEL)
        self.canvas = tk.Canvas(self.frame, width=self._w, height=self._h, bg=C_PANEL,
                                highlightthickness=0, cursor="hand2" if command else "arrow")
        self.canvas.pack(fill="both", expand=True)
        self._photo = None
        self.canvas.bind("<Enter>", lambda e: self._set_hover(True))
        self.canvas.bind("<Leave>", lambda e: self._set_hover(False))
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.draw()

    def _measure(self):
        extra = 26 if self._icon_name else 0
        return int(self.font_obj.measure(self.text) + extra + self._padx * 2 + 8)

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self

    def pack_forget(self):
        self.frame.pack_forget()

    def configure(self, **kw):
        if "text" in kw:
            self.text = kw["text"]
            self._w = self._measure()
            try:
                self.canvas.configure(width=self._w)
            except Exception:
                pass
        if "bg" in kw:
            self._base_bg = kw["bg"]
        if "fg" in kw:
            self._fg = kw["fg"]
        if "image" in kw:
            self._photo_override = kw["image"]
        if "state" in kw:
            self.enabled = kw["state"] != "disabled"
            try:
                self.canvas.configure(cursor="hand2" if (self.enabled and self.command) else "arrow")
            except Exception:
                pass
        self.draw()

    def cget(self, key):
        if key == "text":
            return self.text
        if key == "bg":
            return self._fill_color()
        if key == "fg":
            return self._fg
        if key == "image":
            return str(self._photo_override) if self._photo_override is not None else ""
        if key == "state":
            return "normal" if self.enabled else "disabled"
        return ""

    def _fill_color(self):
        if not self.enabled:
            return C_TROUGH
        if self._hover or self._pressed:
            if self._hover_bg:
                return self._hover_bg
            return C_ACCENT_D if str(self._base_bg).lower() == C_ACCENT.lower() else C_HOVER
        return self._base_bg

    def _set_hover(self, on):
        if not self.enabled:
            return
        if self._hover != on or not on:
            self._hover = on
            if not on:
                self._pressed = False
            self.draw()

    def _press(self, event):
        if self.enabled:
            self._pressed = True
            self.draw()

    def _release(self, event):
        was = self._pressed
        self._pressed = False
        self.draw()
        if was and self.enabled and self.command:
            self.command()

    def draw(self):
        try:
            c = self.canvas
        except AttributeError:
            return
        c.delete("all")
        fill = self._fill_color()
        outline = None if str(fill).lower() == C_ACCENT.lower() or not self.enabled else C_LINE
        if not self.enabled:
            outline = C_LINE
        img = _rounded_fill_image(self._w, self._h, 7, hex_to_rgb(fill) or (200, 200, 200),
                                  outline=hex_to_rgb(outline) if outline else None)
        self._photo = ImageTk.PhotoImage(img)
        c.create_image(0, 0, anchor="nw", image=self._photo)
        off = 1 if self._pressed else 0
        text_x = self._w / 2 + off
        photo = self._photo_override
        if photo is not None:
            c.create_image(14 + off, self._h / 2 + off, image=photo)
            text_x += 12
        color = C_MUTED if not self.enabled else self._fg
        c.create_text(text_x, self._h / 2 + off, text=self.text, font=self.font_obj, fill=color)


class RoundedSlider:
    """Flat slider: rounded track, accent fill, circular white thumb."""

    def __init__(self, parent, var, lo, hi, command):
        self.var = var
        self.lo, self.hi = float(lo), float(hi)
        self.command = command
        self.is_int = isinstance(var, tk.IntVar)
        self.enabled = True
        self._drag = False
        self._photo = None
        self.canvas = tk.Canvas(parent, height=24, bg=C_PANEL, highlightthickness=0,
                                cursor="hand2", takefocus=1)
        self.canvas.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", False))
        self.canvas.bind("<Configure>", lambda e: self.draw())
        for key, sign in (("<Left>", -1), ("<Down>", -1), ("<Right>", 1), ("<Up>", 1)):
            self.canvas.bind(key, lambda e, s=sign: self._step(s))
        self.canvas.bind("<Home>", lambda e: self._set_user(self.lo))
        self.canvas.bind("<End>", lambda e: self._set_user(self.hi))
        var.trace_add("write", lambda *_: self.draw())
        self.draw()

    def configure(self, **kw):
        if "state" in kw:
            self.enabled = kw["state"] != "disabled"
            try:
                self.canvas.configure(cursor="hand2" if self.enabled else "arrow")
            except Exception:
                pass
        self.draw()

    def _frac(self):
        if self.hi == self.lo:
            return 0.0
        return clamp((float(self.var.get()) - self.lo) / (self.hi - self.lo), 0.0, 1.0)

    def _set_user(self, value):
        if not self.enabled:
            return
        if self.is_int:
            value = clamp(int(round(value)), int(self.lo), int(self.hi))
        else:
            value = clamp(float(value), self.lo, self.hi)
        self.var.set(value)
        if self.command:
            self.command()

    def _step(self, sign):
        step = 1 if self.is_int else (self.hi - self.lo) / 50.0
        self._set_user(float(self.var.get()) + sign * step)
        return "break"

    def _frac_from_x(self, x):
        w = self.canvas.winfo_width()
        x0, x1 = 10, max(11, w - 10)
        return clamp((x - x0) / (x1 - x0), 0.0, 1.0)

    def _press(self, event):
        if not self.enabled:
            return
        self.canvas.focus_set()
        self._drag = True
        self._set_user(slider_value_from_frac(self._frac_from_x(event.x), self.lo, self.hi, self.is_int))

    def _motion(self, event):
        if self._drag:
            self._set_user(slider_value_from_frac(self._frac_from_x(event.x), self.lo, self.hi, self.is_int))

    def draw(self):
        try:
            w = self.canvas.winfo_width()
            h = self.canvas.winfo_height()
        except Exception:
            return
        if w < 40 or h < 8:
            return
        c = self.canvas
        c.delete("all")
        s = 2
        img = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        x0, x1 = 10 * s, (w - 10) * s
        cy = (h * s) // 2
        track_fill = hex_to_rgb(C_TROUGH) or (220, 220, 220)
        accent = hex_to_rgb(C_ACCENT) if self.enabled else hex_to_rgb(C_MUTED)
        d.rounded_rectangle([x0, cy - 3 * s, x1, cy + 3 * s], radius=3 * s, fill=track_fill)
        frac = self._frac()
        fill_w = int((x1 - x0) * frac)
        if fill_w > 6 * s:
            d.rounded_rectangle([x0, cy - 3 * s, x0 + fill_w, cy + 3 * s], radius=3 * s, fill=accent)
        cx = x0 + fill_w
        r = 8 * s
        d.ellipse([cx - r + s, cy - r + s, cx + r + s, cy + r + s], fill=(0, 0, 0, 45))
        thumb_fill = hex_to_rgb(C_PANEL2) if self.enabled else track_fill
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=thumb_fill,
                  outline=hex_to_rgb(C_LINE) or (180, 180, 180), width=2 * s)
        img = img.resize((w, h), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(img)
        c.create_image(0, 0, anchor="nw", image=self._photo)


class RoundedDropdown:
    """Squircle dropdown: rounded field + chevron, themed popup menu."""

    def __init__(self, parent, var, values, command=None, font=("Segoe UI", 10),
                 height=34, min_width=0):
        self.var = var
        self.values = list(values)
        self.command = command
        self.enabled = True
        self._hover = False
        self.font_obj = tkfont.Font(font=font)
        self._h = int(height)
        texts = self.values + [str(var.get())]
        need = max((self.font_obj.measure(t) for t in texts), default=60)
        self._req_w = int(max(min_width, need + 48))
        self.frame = tk.Frame(parent, bg=C_PANEL)
        self.canvas = tk.Canvas(self.frame, width=self._req_w, height=self._h, bg=C_PANEL,
                                highlightthickness=0, cursor="hand2")
        self.canvas.pack(fill="both", expand=True)
        self._photo = None
        self.canvas.bind("<Enter>", lambda e: self._set_hover(True))
        self.canvas.bind("<Leave>", lambda e: self._set_hover(False))
        self.canvas.bind("<ButtonPress-1>", self._open)
        self.canvas.bind("<Configure>", lambda e: self.draw())
        var.trace_add("write", lambda *_: self.draw())
        self.draw()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self

    def pack_forget(self):
        self.frame.pack_forget()

    def configure(self, **kw):
        if "state" in kw:
            self.enabled = kw["state"] != "disabled"
            try:
                self.canvas.configure(cursor="hand2" if self.enabled else "arrow")
            except Exception:
                pass
        self.draw()

    def cget(self, key):
        return "normal" if (key == "state" and self.enabled) else ""

    def _set_hover(self, on):
        if self._hover != on:
            self._hover = on
            self.draw()

    def _close_popup(self):
        popup = getattr(self, "_popup", None)
        if popup is not None:
            self._popup = None
            try:
                if popup.winfo_exists():
                    popup.destroy()
            except Exception:
                pass

    def _open(self, event=None):
        if not self.enabled:
            return
        if getattr(self, "_popup", None) is not None:
            self._close_popup()
            return
        popup = tk.Toplevel(self.canvas)
        self._popup = popup
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=C_PANEL)
        row_h, pad = 32, 6
        longest = max((self.font_obj.measure(v) for v in self.values), default=80)
        w = int(max(self.canvas.winfo_width(), longest + 56))
        total_h = len(self.values) * row_h + pad * 2
        bg_canvas = tk.Canvas(popup, width=w, height=total_h, bg=C_PANEL, highlightthickness=0)
        bg_canvas.pack(fill="both", expand=True)
        img = _rounded_fill_image(w, total_h, 10, hex_to_rgb(C_PANEL) or (255, 255, 255),
                                  outline=hex_to_rgb(C_LINE) or (200, 200, 200))
        self._popup_photo = ImageTk.PhotoImage(img)
        bg_canvas.create_image(0, 0, anchor="nw", image=self._popup_photo)
        current = str(self.var.get())
        for i, value in enumerate(self.values):
            row = tk.Frame(popup, bg=C_PANEL)
            row.place(x=6, y=pad + i * row_h, width=w - 12, height=row_h - 3)
            selected = value == current
            lbl = tk.Label(row, text=("✓  " if selected else "    ") + value,
                           bg=C_PANEL, fg=C_ACCENT if selected else C_TEXT,
                           font=self.font_obj, anchor="w")
            lbl.pack(fill="both", expand=True, padx=8)

            def _choose(v=value):
                self.var.set(v)
                self._close_popup()
                if self.command:
                    self.command()

            def _enter(e, row=row, lbl=lbl):
                row.configure(bg=C_HOVER)
                lbl.configure(bg=C_HOVER)

            def _leave(e, row=row, lbl=lbl):
                row.configure(bg=C_PANEL)
                lbl.configure(bg=C_PANEL)

            for widget in (row, lbl):
                widget.bind("<Enter>", _enter)
                widget.bind("<Leave>", _leave)
                widget.bind("<ButtonPress-1>", lambda e, v=value: _choose(v))
        x = self.canvas.winfo_rootx()
        y = self.canvas.winfo_rooty() + self.canvas.winfo_height() + 4
        if y + total_h > self.canvas.winfo_screenheight() - 8:
            y = self.canvas.winfo_rooty() - total_h - 4
        popup.geometry(f"{w}x{total_h}+{x}+{y}")
        popup.bind("<FocusOut>", lambda e: self._close_popup())
        popup.bind("<Escape>", lambda e: self._close_popup())
        try:
            popup.focus_force()
        except Exception:
            pass

    def draw(self):
        try:
            w = self.canvas.winfo_width()
            h = self.canvas.winfo_height()
        except Exception:
            return
        if w < 40 or h < 8:
            w = max(w, self._req_w)
            h = self._h
        c = self.canvas
        c.delete("all")
        fill = C_TROUGH if not self.enabled else (C_HOVER if self._hover else C_INSET)
        outline = C_ACCENT if (self._hover and self.enabled) else C_LINE
        img = _rounded_fill_image(w, h, 7, hex_to_rgb(fill) or (240, 240, 240),
                                  outline=hex_to_rgb(outline) or (200, 200, 200))
        self._photo = ImageTk.PhotoImage(img)
        c.create_image(0, 0, anchor="nw", image=self._photo)
        color = C_MUTED if not self.enabled else C_TEXT
        c.create_text(12, h / 2, anchor="w", text=str(self.var.get()),
                      font=self.font_obj, fill=color)
        chev = C_MUTED
        c.create_line(w - 24, h / 2 - 3, w - 18, h / 2 + 3, w - 12, h / 2 - 3,
                      fill=chev, width=2, capstyle="round", joinstyle="round")


class RoundedEntry:
    """Text entry inside a squircle outline (accent border when focused)."""

    def __init__(self, parent, var, width=9, font=("Segoe UI", 11, "bold"), justify="center"):
        self.enabled = True
        self._focused = False
        self.frame = tk.Frame(parent, bg=C_PANEL)
        self.canvas = tk.Canvas(self.frame, width=10, height=34, bg=C_PANEL, highlightthickness=0)
        self.entry = tk.Entry(self.frame, textvariable=var, width=width, bg=C_INSET, fg=C_TEXT,
                              insertbackground=C_TEXT, relief="flat", bd=0,
                              font=font, justify=justify)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.entry.grid(row=0, column=0, sticky="nsew", padx=8, pady=5)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)
        self._photo = None
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.entry.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.entry.bind("<FocusOut>", lambda e: self._set_focus(False))
        self.draw()

    def _set_focus(self, on):
        if self._focused != on:
            self._focused = on
            self.draw()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self

    def pack_forget(self):
        self.frame.pack_forget()

    def bind(self, sequence, func, add=None):
        return self.entry.bind(sequence, func, add or "")

    def configure(self, **kw):
        applied = {}
        if "state" in kw:
            self.enabled = kw["state"] != "disabled"
            applied["state"] = kw["state"]
        if "justify" in kw:
            applied["justify"] = kw["justify"]
        if "width" in kw:
            applied["width"] = kw["width"]
        if applied:
            self.entry.configure(**applied)
        self.draw()

    def cget(self, key):
        try:
            return self.entry.cget(key)
        except Exception:
            return ""

    def draw(self):
        try:
            w = self.canvas.winfo_width()
            h = self.canvas.winfo_height()
        except Exception:
            return
        if w < 20 or h < 8:
            return
        fill = C_TROUGH if not self.enabled else C_INSET
        outline = C_ACCENT if self._focused else C_LINE
        img = _rounded_fill_image(w, h, 7, hex_to_rgb(fill) or (255, 255, 255),
                                  outline=hex_to_rgb(outline) or (200, 200, 200))
        self._photo = ImageTk.PhotoImage(img)
        # redraw only the background image (keep it below the entry widget)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        self.canvas.lower(self.canvas.find_withtag("all")[0]) if self.canvas.find_withtag("all") else None


class ColorPickerDialog:
    """iOS-style color picker sheet with a layered 'bloom' color wheel.

    Hue is the wheel angle, saturation the radius, and brightness is set by
    dragging the arc slider on the wheel's left edge (as in the reference).
    """

    PRESETS = ["#2563eb", "#16a34a", "#f59e0b", "#ef4444",
               "#8b5cf6", "#06b6d4", "#111827", "#ffffff"]
    CW, CH = 340, 300          # wheel canvas size
    CX, CY = 170, 150          # wheel center
    R = 128                    # wheel radius (saturation)
    ARC_R = 148                # brightness arc radius

    def __init__(self, parent, rgb, title):
        self.result = None
        r, g, b = (clamp(int(c), 0, 255) / 255 for c in rgb[:3])
        self._h, self._s, self._v = colorsys.rgb_to_hsv(r, g, b)
        self._hex_var = tk.StringVar(value=rgb_to_hex(rgb))
        self._bloom_photo = None
        self.top = tk.Toplevel(parent)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.configure(bg=C_PANEL)
        panel = tk.Frame(self.top, bg=C_PANEL, highlightthickness=1,
                         highlightbackground=C_LINE, highlightcolor=C_LINE)
        panel.pack(fill="both", expand=True)
        header = tk.Frame(panel, bg=C_PANEL)
        header.pack(fill="x", padx=16, pady=(12, 2))
        tk.Label(header, text=title, bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 14, "bold"), anchor="w").pack(side="left")
        RoundedButton(header, "✕", self._cancel, padx=6, height=30,
                      font=("Segoe UI", 11)).pack(side="right")
        self._wheel = tk.Canvas(panel, width=self.CW, height=self.CH, bg=C_PANEL,
                                highlightthickness=0, cursor="crosshair")
        self._wheel.pack(pady=(2, 0))
        self._wheel.bind("<ButtonPress-1>", self._wheel_press)
        self._wheel.bind("<B1-Motion>", self._wheel_press)
        self._presets = tk.Canvas(panel, height=30, bg=C_PANEL, highlightthickness=0)
        self._presets.pack(fill="x", padx=16, pady=(2, 0))
        self._presets.bind("<ButtonPress-1>", self._preset_press)
        bottom = tk.Frame(panel, bg=C_PANEL)
        bottom.pack(fill="x", padx=16, pady=(8, 14))
        self._preview = tk.Canvas(bottom, width=52, height=36, bg=C_PANEL, highlightthickness=0)
        self._preview.pack(side="left")
        hex_entry = RoundedEntry(bottom, self._hex_var, width=10,
                                 font=("Segoe UI", 12, "bold"), justify="center")
        hex_entry.pack(side="left", padx=10)
        hex_entry.bind("<Return>", lambda e: self._commit_hex())
        hex_entry.bind("<FocusOut>", lambda e: self._commit_hex())
        RoundedButton(bottom, "Cancel", self._cancel, padx=12).pack(side="right", padx=(6, 0))
        RoundedButton(bottom, "OK", self._ok, accent=True, padx=16).pack(side="right")
        self.top.bind("<Escape>", lambda e: self._cancel())
        self.top.update_idletasks()
        w, h = 400, 468
        x = max(0, (self.top.winfo_screenwidth() - w) // 2)
        y = max(0, (self.top.winfo_screenheight() - h) // 2)
        self.top.geometry(f"{w}x{h}+{x}+{y}")
        self._bloom_photo = ImageTk.PhotoImage(self._make_bloom())
        self.draw()
        try:
            self.top.grab_set()
        except Exception:
            pass

    # -- bloom wheel image (generated once) --
    def _make_bloom(self):
        img = Image.new("RGBA", (self.CW, self.CH), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        rings = [  # (center distance, petal radius, count, saturation, value, phase)
            (100, 34, 16, 0.92, 0.88, 0.0),
            (78, 28, 12, 0.62, 0.96, 0.13),
            (57, 22, 10, 0.38, 1.0, 0.29),
            (38, 17, 8, 0.20, 1.0, 0.42),
        ]
        for dist, pr, count, sat, val, phase in rings:
            for i in range(count):
                frac = (i + phase) / count
                ang = frac * 2 * math.pi - math.pi / 2
                cx = self.CX + dist * math.cos(ang)
                cy = self.CY + dist * math.sin(ang)
                col = tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb(frac % 1.0, sat, val))
                d.ellipse([cx - pr, cy - pr, cx + pr, cy + pr], fill=col)
        d.ellipse([self.CX - 24, self.CY - 24, self.CX + 24, self.CY + 24], fill=(255, 255, 255, 255))
        return img

    # -- color state --
    def _rgb255(self):
        r, g, b = colorsys.hsv_to_rgb(self._h, self._s, self._v)
        return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))

    def _set_hsv(self, h=None, s=None, v=None):
        if h is not None:
            self._h = clamp(float(h) % 1.0, 0.0, 1.0)
        if s is not None:
            self._s = clamp(float(s), 0.0, 1.0)
        if v is not None:
            self._v = clamp(float(v), 0.0, 1.0)
        self._hex_var.set(rgb_to_hex(self._rgb255()))
        self.draw()

    def _commit_hex(self):
        rgb = hex_to_rgb(self._hex_var.get())
        if rgb is None:
            self._hex_var.set(rgb_to_hex(self._rgb255()))
            return
        r, g, b = (c / 255 for c in rgb)
        self._h, self._s, self._v = colorsys.rgb_to_hsv(r, g, b)
        self._hex_var.set(rgb_to_hex(rgb))
        self.draw()

    def _cancel(self):
        self.result = None
        self.top.destroy()

    def _ok(self):
        self.result = rgb_to_hex(self._rgb255())
        self.top.destroy()

    # -- drawing --
    def draw(self):
        try:
            rgb = self._rgb255()
            rgb_hex = rgb_to_hex(rgb)
            c = self._wheel
            c.delete("all")
            pastel = tuple(int(ch * 0.25 + 255 * 0.75) for ch in rgb)
            c.create_oval(self.CX - 140, self.CY - 140, self.CX + 140, self.CY + 140,
                          outline=rgb_to_hex(pastel), width=14)
            c.create_image(0, 0, anchor="nw", image=self._bloom_photo)
            # brightness arc (left side, top = bright, like the reference)
            for adeg in range(230, 129, -3):
                vseg = clamp((adeg - 130) / 100.0, 0.05, 1.0)
                col = tuple(int(round(x * 255)) for x in
                            colorsys.hsv_to_rgb(self._h, max(self._s, 0.45), vseg))
                a1 = math.radians(adeg)
                a2 = math.radians(adeg - 3)
                c.create_line(self.CX + self.ARC_R * math.cos(a1), self.CY + self.ARC_R * math.sin(a1),
                              self.CX + self.ARC_R * math.cos(a2), self.CY + self.ARC_R * math.sin(a2),
                              fill=rgb_to_hex(col), width=9, capstyle="round")
            adeg = math.radians(130 + 100 * self._v)
            ax = self.CX + self.ARC_R * math.cos(adeg)
            ay = self.CY + self.ARC_R * math.sin(adeg)
            c.create_oval(ax - 8, ay - 7, ax + 10, ay + 11, fill="#000000", stipple="gray50", outline="")
            c.create_oval(ax - 9, ay - 9, ax + 9, ay + 9, fill="#ffffff", outline=C_LINE, width=1)
            # center disc = current color preview
            c.create_oval(self.CX - 24, self.CY - 24, self.CX + 24, self.CY + 24,
                          fill=rgb_hex, outline="#ffffff", width=3)
            # selection marker on the wheel
            ang = self._h * 2 * math.pi - math.pi / 2
            mx = self.CX + self._s * self.R * math.cos(ang)
            my = self.CY + self._s * self.R * math.sin(ang)
            if self._s * self.R > 26:
                c.create_oval(mx - 10, my - 10, mx + 10, my + 10, outline="#ffffff", width=2)
                c.create_oval(mx - 3, my - 3, mx + 3, my + 3, fill=rgb_hex, outline="")
            self._presets.delete("all")
            for i, hexcol in enumerate(self.PRESETS):
                cxp = 16 + i * 36
                self._presets.create_oval(cxp - 11, 4, cxp + 11, 26, fill=hexcol,
                                          outline=C_LINE, width=1)
            self._preview.delete("all")
            pimg = _rounded_fill_image(52, 36, 9, rgb, outline=hex_to_rgb(C_LINE))
            self._preview_photo = ImageTk.PhotoImage(pimg)
            self._preview.create_image(0, 0, anchor="nw", image=self._preview_photo)
        except Exception:
            pass

    # -- interaction --
    def _wheel_press(self, event):
        dx = event.x - self.CX
        dy = event.y - self.CY
        dist = math.hypot(dx, dy)
        if abs(dist - self.ARC_R) <= 16:
            ang = math.degrees(math.atan2(dy, dx)) % 360
            if 130 <= ang <= 230:
                self._set_hsv(v=clamp((ang - 130) / 100.0, 0.0, 1.0))
                return
        hue = (math.degrees(math.atan2(dx, -dy)) % 360) / 360.0
        self._set_hsv(h=hue, s=clamp(dist / self.R, 0.0, 1.0))

    def _preset_press(self, event):
        idx = int((event.x - 5) // 36)
        if 0 <= idx < len(self.PRESETS):
            rgb = hex_to_rgb(self.PRESETS[idx])
            if rgb:
                r, g, b = (c / 255 for c in rgb)
                h, s, v = colorsys.rgb_to_hsv(r, g, b)
                self._set_hsv(h=h, s=s, v=v)


def show_color_picker(parent, rgb, title):
    dialog = ColorPickerDialog(parent, rgb, title)
    parent.wait_window(dialog.top)
    return dialog.result


class SnapScaleApp:
    def __init__(self, root, initial_path=None):
        self.root = root
        self.root.title("SnapScale — Simple Image Tool")
        self.root.geometry("1180x760")
        self.root.minsize(980, 620)
        self.root.configure(bg=C_BG)
        try:
            self.root.overrideredirect(True)  # frameless: custom titlebar below
        except Exception:
            pass

        # image state
        self.original = None
        self.working = None
        self.source_path = None
        self.image_id = 0
        self._stage_key = None
        self._stage_cache = None

        # output size (source of truth)
        self.out_w = 0
        self.out_h = 0
        self.syncing = False

        # tool state
        self.rotate_cw = tk.IntVar(value=0)
        self.flip_h = tk.BooleanVar(value=False)
        self.flip_v = tk.BooleanVar(value=False)
        self.crop_frac = None
        self.crop_mode = False
        self.zoom = 1.0
        self.theme_name = "light"
        self._filters_expanded = False

        # control variables
        self.width_var = tk.StringVar()
        self.height_var = tk.StringVar()
        self.lock_var = tk.BooleanVar(value=True)
        self.mode_var = tk.StringVar(value="Stretch")
        self.scale_var = tk.DoubleVar(value=100)
        self.margin_var = tk.DoubleVar(value=0)
        self.bg_hex = tk.StringVar(value="#ffffff")
        self.quality_var = tk.IntVar(value=90)
        # target-file-size mode (headline feature)
        self.size_mode_var = tk.StringVar(value="dimensions")
        self.target_value_var = tk.StringVar(value="500")
        self.target_unit_var = tk.StringVar(value="KB")
        self.target_format_var = tk.StringVar(value="JPG")
        self.target_strategy_var = tk.StringVar(value="Balanced")
        self.target_info_var = tk.StringVar(value="Set a maximum file size — the aspect ratio is kept automatically.")
        self._target_cache = {}
        self._target_fit_result = None
        self._target_after = None
        self._size_controls = []
        self.export_folder_var = tk.StringVar(value="")
        self.prefix_var = tk.StringVar(value="")
        self.filter_var = tk.StringVar(value="none")
        self.threshold_var = tk.IntVar(value=128)
        self.brightness_var = tk.DoubleVar(value=100)
        self.contrast_var = tk.DoubleVar(value=100)
        self.text_var = tk.StringVar(value="")
        self.text_size_var = tk.DoubleVar(value=6)
        self.text_color_hex = tk.StringVar(value="#ffffff")
        self.text_pos_var = tk.StringVar(value="Bottom center")
        self.status_var = tk.StringVar(value="Ready")

        self._valid_hex = {}
        self._render_after = None
        self._canvas_after = None
        self.preview_img = None       # pipeline result at working resolution (RGB/RGBA)
        self.disp_box = None          # (x0, y0, x1, y1) of displayed image on canvas
        self._drag_start = None
        self._drag_rect_id = None
        self._pan_start = None
        self._center_next_draw = False
        self._sb_visible = True
        self._title_drag = None
        self._resize_drag = None
        self._prev_geometry = None
        self._restore_pill = None
        self._border_frames = []
        self.last_dir = os.path.expanduser("~\\Pictures") if os.name == "nt" else os.path.expanduser("~")

        self._setup_fonts()
        self._load_icons()
        self._load_settings()
        self._build_window_frame()
        self._build_topbar()
        self._build_main()
        self._build_statusbar()
        self._setup_drag_drop()
        self._bind_keys()
        self._try_window_icon()

        sample_path = _asset_path(os.path.join("assets", "Little bird color.png"))
        if not sample_path:
            _assets_dir = _asset_path("assets")
            if _assets_dir and os.path.isdir(_assets_dir):
                for _cand in sorted(os.listdir(_assets_dir)):
                    if _cand.lower().startswith("little bird color."):
                        sample_path = os.path.join(_assets_dir, _cand)
                        break
        if initial_path and os.path.isfile(initial_path):
            self.load_path(initial_path)
        elif sample_path:
            self.load_path(sample_path)
        else:
            self.load_image(make_demo_image(), "Built-in demo image — click Open to use your own")

    # ------------------------------------------------------------------ UI
    def _try_window_icon(self):
        candidates = []
        base = os.path.dirname(os.path.abspath(__file__))
        meipass = getattr(sys, "_MEIPASS", None)
        for root in (meipass, base):
            if root:
                candidates.append(os.path.join(root, "assets", "snapscale.ico"))
        for path in candidates:
            try:
                if os.path.exists(path):
                    self.root.iconbitmap(path)
                    return
            except Exception:
                pass

    def _setup_fonts(self):
        # Flat design: system UI font only, no bundled fonts needed.
        self.head_font_name = "Segoe UI"
        self.F = {
            "title": ("Segoe UI", 15, "bold"),
            "subtitle": ("Segoe UI", 9),
            "button": ("Segoe UI", 10),
            "button_accent": ("Segoe UI", 10, "bold"),
            "section": ("Segoe UI", 9, "bold"),
            "label": ("Segoe UI", 9),
            "entry": ("Segoe UI", 11, "bold"),
            "value": ("Segoe UI", 9),
            "check": ("Segoe UI", 10),
            "menu": ("Segoe UI", 10),
            "lock": ("Segoe UI", 10, "bold"),
            "info": ("Segoe UI", 10, "bold"),
            "hint": ("Segoe UI", 9),
            "status": ("Segoe UI", 9),
        }

    def _load_icons(self):
        # Lucide icons (ISC, see assets/icons/LICENSE-lucide.txt), rendered to
        # PNGs at build time by the maintainer; two variants per icon are made
        # on the fly: black strokes for light theme, white for dark/active.
        self._icon_sources = {}
        self._icon_cache = {}
        self._app_icon_photo = None
        _app_icon = _asset_path(os.path.join("assets", "snapscale.png"))
        if _app_icon:
            try:
                _img = Image.open(_app_icon).convert("RGBA").resize((24, 24), Image.LANCZOS)
                self._app_icon_photo = ImageTk.PhotoImage(_img)
            except Exception:
                self._app_icon_photo = None
        icons_dir = _asset_path(os.path.join("assets", "icons", "lucide"))
        if icons_dir and os.path.isdir(icons_dir):
            for fname in sorted(os.listdir(icons_dir)):
                if fname.lower().endswith(".png"):
                    try:
                        self._icon_sources[os.path.splitext(fname)[0]] = \
                            Image.open(os.path.join(icons_dir, fname)).convert("RGBA")
                    except Exception:
                        pass

    def _icon_photo(self, name, force_white=False):
        src = self._icon_sources.get(name)
        if src is None:
            return None
        variant = "white" if (force_white or self.theme_name == "dark") else "black"
        key = (name, variant)
        if key not in self._icon_cache:
            img = src.resize((16, 16), Image.LANCZOS)
            if variant == "white":
                white = Image.new("RGBA", img.size, (255, 255, 255, 0))
                white.putalpha(img.split()[3])
                img = white
            self._icon_cache[key] = ImageTk.PhotoImage(img)
        return self._icon_cache[key]

    def _set_button_icon(self, btn, name):
        btn._icon_name = name
        photo = self._icon_photo(name, force_white=bool(getattr(btn, "_is_active", False)))
        if photo is not None:
            btn.configure(image=photo, compound="left")

    def _flat_button(self, parent, text, command, accent=False, width=None, padx=12, icon=None, hover_bg=None):
        photo = self._icon_photo(icon, force_white=bool(accent)) if icon else None
        return RoundedButton(
            parent, text, command, accent=accent, width=width, padx=padx,
            icon_name=icon, icon_photo=photo, hover_bg=hover_bg,
            font=self.F["button_accent"] if accent else self.F["button"],
        )

    def _menu(self, parent, var, values, command=None, width=None):
        return RoundedDropdown(parent, var, values, command=command,
                               font=self.F["menu"],
                               min_width=int(width) * 9 if width else 0)

    def _set_button_active(self, btn, on):
        btn._is_active = bool(on)
        btn.configure(bg=C_ACCENT if on else C_PANEL2,
                      fg="#ffffff" if on else C_TEXT,
                      activebackground=C_ACCENT_D if on else C_HOVER,
                      activeforeground="#ffffff" if on else C_TEXT)
        icon = getattr(btn, "_icon_name", None)
        if icon:
            photo = self._icon_photo(icon, force_white=bool(on))
            if photo is not None:
                btn.configure(image=photo)

    # ---- frameless window chrome -------------------------------------------------
    def _build_window_frame(self):
        self._window_frame = tk.Frame(self.root, bg=C_BG)
        self._window_frame.pack(fill="both", expand=True)

        def make_border(side, size_kw, pack_kw, cursor):
            frame = tk.Frame(self._window_frame, bg=C_BG, cursor=cursor, **size_kw)
            frame.pack(**pack_kw)
            frame.pack_propagate(False)
            frame.bind("<ButtonPress-1>", lambda e, s=side: self._start_resize(s, e))
            frame.bind("<B1-Motion>", self._resize_motion)
            frame.bind("<ButtonRelease-1>", self._end_resize)
            self._border_frames.append((frame, side))
            return frame

        make_border("top", {"height": 6}, {"side": "top", "fill": "x"}, "top_side")
        make_border("bottom", {"height": 6}, {"side": "bottom", "fill": "x"}, "bottom_side")
        make_border("left", {"width": 6}, {"side": "left", "fill": "y"}, "left_side")
        make_border("right", {"width": 6}, {"side": "right", "fill": "y"}, "right_side")

    def _start_resize(self, side, event):
        try:
            event.widget.grab_set()
        except Exception:
            pass
        self._resize_drag = (side, event.x_root, event.y_root,
                             self.root.winfo_x(), self.root.winfo_y(),
                             self.root.winfo_width(), self.root.winfo_height())

    def _resize_motion(self, event):
        if not self._resize_drag:
            return
        side, sx, sy, gx, gy, gw, gh = self._resize_drag
        dx, dy = event.x_root - sx, event.y_root - sy
        x, y, w, h = gx, gy, gw, gh
        if side == "right":
            w = max(980, gw + dx)
        elif side == "left":
            w = max(980, gw - dx)
            x = gx + (gw - w)
        elif side == "bottom":
            h = max(620, gh + dy)
        elif side == "top":
            h = max(620, gh - dy)
            y = gy + (gh - h)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _end_resize(self, event):
        self._resize_drag = None
        try:
            event.widget.grab_release()
        except Exception:
            pass

    def _title_drag_start(self, event):
        try:
            event.widget.grab_set()
        except Exception:
            pass
        self._title_drag = (event.x_root - self.root.winfo_x(),
                            event.y_root - self.root.winfo_y())

    def _title_drag_motion(self, event):
        if self._title_drag:
            ox, oy = self._title_drag
            self.root.geometry(f"+{event.x_root - ox}+{event.y_root - oy}")

    def _title_drag_end(self, event):
        self._title_drag = None
        try:
            event.widget.grab_release()
        except Exception:
            pass

    def _toggle_maximize(self):
        # Manual maximize to the work area (Tk here has no -zoomed attribute).
        if self._prev_geometry:
            x, y, w, h = self._prev_geometry
            self._prev_geometry = None
            self.root.geometry(f"{w}x{h}+{x}+{y}")
            if hasattr(self, "_max_btn"):
                self._set_button_icon(self._max_btn, "fullscreen")
        else:
            self._prev_geometry = (self.root.winfo_x(), self.root.winfo_y(),
                                   self.root.winfo_width(), self.root.winfo_height())
            sw = self.root.winfo_screenwidth()
            sh = max(620, self.root.winfo_screenheight() - 48)
            self.root.geometry(f"{sw}x{sh}+0+0")
            if hasattr(self, "_max_btn"):
                self._set_button_icon(self._max_btn, "shrink")

    def _minimize_window(self):
        # iconify() is refused on override-redirect windows, so withdraw the
        # main window and leave a small restore pill instead.
        if self._restore_pill is not None:
            return
        pill = tk.Toplevel(self.root)
        pill.overrideredirect(True)
        pill.attributes("-topmost", True)
        frame = tk.Frame(pill, bg=C_PANEL, bd=1, relief="solid", highlightthickness=0)
        frame.pack(fill="both", expand=True)
        btn = self._flat_button(frame, "SnapScale — restore", self._restore_window, icon="open", padx=8)
        btn.pack(fill="both", expand=True, padx=6, pady=6)
        sw = pill.winfo_screenwidth()
        sh = pill.winfo_screenheight()
        pill.geometry(f"230x46+{max(0, sw - 246)}+{max(0, sh - 96)}")
        self._restore_pill = pill
        self.root.withdraw()

    def _restore_window(self):
        if self._restore_pill is not None:
            try:
                self._restore_pill.destroy()
            except Exception:
                pass
            self._restore_pill = None
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def toggle_theme(self):
        # Rebuild the window under the other palette. Widget state lives in
        # StringVars etc. on this object, so a rebuild loses nothing except
        # transient modes (crop drag, sidebar scroll position).
        new_name = "dark" if self.theme_name == "light" else "light"
        self.theme_name = new_name
        _apply_palette(new_name)
        self.root.configure(bg=C_BG)
        if hasattr(self, "_window_frame"):
            try:
                self._window_frame.configure(bg=C_BG)
                for frame, side in self._border_frames:
                    frame.configure(bg=C_PANEL if side in ("top", "bottom") else C_BG)
            except Exception:
                pass
        try:
            style = ttk.Style(self.root)
            style.theme_use("clam")
            style.configure("Flat.Vertical.TScrollbar", background=C_SCROLL_THUMB,
                            troughcolor=C_SCROLL_TROUGH, arrowcolor=C_MUTED,
                            bordercolor=C_LINE, width=12)
            style.configure("Flat.Horizontal.TScrollbar", background=C_SCROLL_THUMB,
                            troughcolor=C_SCROLL_TROUGH, arrowcolor=C_MUTED,
                            bordercolor=C_LINE, width=12)
        except Exception:
            pass
        self.crop_mode = False
        for frame in (getattr(self, "_topbar", None), getattr(self, "_main_frame", None),
                      getattr(self, "_status_bar", None)):
            if frame is not None:
                try:
                    if frame.winfo_exists():
                        frame.destroy()
                except Exception:
                    pass
        self._build_topbar()
        self._build_main()
        self._build_statusbar()
        self.render_preview()
        self._save_settings()
        self.set_status(f"{new_name.capitalize()} theme")

    def _build_topbar(self):
        bar = tk.Frame(self._window_frame, bg=C_PANEL, height=54)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        self._topbar = bar
        tk.Frame(bar, bg=C_LINE, height=1).pack(side="bottom", fill="x")
        title_kwargs = {}
        if getattr(self, "_app_icon_photo", None) is not None:
            title_kwargs = {"image": self._app_icon_photo, "compound": "left"}
        title_lbl = tk.Label(bar, text="SnapScale", bg=C_PANEL, fg=C_TEXT,
                             font=self.F["title"], **title_kwargs)
        title_lbl.pack(side="left", padx=16)
        for drag_widget in (bar, title_lbl):
            drag_widget.bind("<ButtonPress-1>", self._title_drag_start)
            drag_widget.bind("<B1-Motion>", self._title_drag_motion)
            drag_widget.bind("<ButtonRelease-1>", self._title_drag_end)
            drag_widget.bind("<Double-Button-1>", lambda e: self._toggle_maximize())
        self._flat_button(bar, "Open image…  (Ctrl+O)", self.open_dialog, icon="open").pack(side="left", padx=(18, 6), pady=8)
        self._flat_button(bar, "Paste", self.paste_clipboard, icon="paste").pack(side="left", padx=6, pady=8)
        self._flat_button(bar, "Reset edits", self.reset_edits, icon="reset").pack(side="left", padx=6, pady=8)
        # window controls (packed first so they sit at the far right edge)
        self._flat_button(bar, "", lambda: self.root.destroy(), icon="close",
                          hover_bg="#e81123", padx=6).pack(side="right", padx=(2, 10), pady=10)
        self._max_btn = self._flat_button(bar, "", self._toggle_maximize, icon="fullscreen", padx=6)
        self._max_btn.pack(side="right", padx=2, pady=10)
        self._flat_button(bar, "", self._minimize_window, icon="minus", padx=6).pack(side="right", padx=2, pady=10)
        self._flat_button(bar, "Export / Save As  (Ctrl+S)", self.export_dialog, accent=True, icon="export").pack(side="right", padx=(6, 10), pady=8)
        theme_label = "Dark mode" if self.theme_name == "light" else "Light mode"
        theme_icon = "moon" if self.theme_name == "light" else "sun"
        self._flat_button(bar, theme_label, self.toggle_theme, icon=theme_icon).pack(side="right", padx=6, pady=8)

    def _section(self, parent, title):
        lbl = tk.Label(parent, text=title.upper(), bg=C_PANEL, fg=C_MUTED,
                       font=self.F["section"], anchor="w")
        lbl.pack(fill="x", padx=14, pady=(18, 8))
        return lbl

    def _label(self, parent, text):
        return tk.Label(parent, text=text, bg=C_PANEL, fg=C_MUTED, font=self.F["label"], anchor="w")

    def _entry(self, parent, var, width=9):
        return RoundedEntry(parent, var, width=width, font=self.F["entry"], justify="center")

    def _scale(self, parent, var, lo, hi, command, fmt="{:.0f}"):
        row = tk.Frame(parent, bg=C_PANEL)
        row.pack(fill="x", padx=14, pady=1)
        val_label = tk.Label(row, text=fmt.format(var.get()), bg=C_PANEL, fg=C_TEXT,
                             font=self.F["value"], width=6, anchor="e")
        val_label.pack(side="right")

        def sync_label(*_args):
            try:
                val_label.configure(text=fmt.format(float(var.get())))
            except Exception:
                pass

        var.trace_add("write", sync_label)
        scale = RoundedSlider(row, var, lo, hi, command)
        return scale

    def _swatch(self, parent, hex_var):
        lbl = tk.Label(parent, bg=hex_var.get(), width=4, height=1, relief="solid", bd=1,
                       highlightthickness=0)
        lbl.config(highlightbackground=C_LINE)

        def update(*_args):
            rgb = hex_to_rgb(hex_var.get())
            if rgb is not None:  # ignore half-typed hex values instead of crashing Tk
                self._valid_hex[id(hex_var)] = rgb_to_hex(rgb)
                try:  # stale traces from before a theme rebuild point at dead widgets
                    if lbl.winfo_exists():
                        lbl.configure(bg=rgb_to_hex(rgb))
                except Exception:
                    pass

        if hex_to_rgb(hex_var.get()) is not None:
            self._valid_hex[id(hex_var)] = rgb_to_hex(hex_to_rgb(hex_var.get()))
        hex_var.trace_add("write", update)
        return lbl

    def _build_main(self):
        main = tk.Frame(self._window_frame, bg=C_BG)
        main.pack(side="top", fill="both", expand=True)
        self._main_frame = main

        # ---- scrollable sidebar -------------------------------------------------
        side_outer = tk.Frame(main, bg=C_PANEL, width=292)
        side_outer.pack(side="left", fill="y")
        side_outer.pack_propagate(False)
        try:
            _style = ttk.Style(self.root)
            _style.theme_use("clam")
            _style.configure("Flat.Vertical.TScrollbar", background=C_SCROLL_THUMB, troughcolor=C_SCROLL_TROUGH,
                             arrowcolor=C_MUTED, bordercolor=C_LINE, width=12)
            _style.configure("Flat.Horizontal.TScrollbar", background=C_SCROLL_THUMB, troughcolor=C_SCROLL_TROUGH,
                             arrowcolor=C_MUTED, bordercolor=C_LINE, width=12)
        except Exception:
            pass
        side_canvas = tk.Canvas(side_outer, bg=C_PANEL, highlightthickness=0, width=292)
        self.side_canvas = side_canvas
        side_scroll = ttk.Scrollbar(side_outer, orient="vertical", command=side_canvas.yview,
                                    style="Flat.Vertical.TScrollbar")
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_scroll.pack(side="right", fill="y")
        side_canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(side_canvas, bg=C_PANEL)
        inner_window = side_canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>", lambda e: side_canvas.itemconfigure(inner_window, width=e.width))

        def sidebar_wheel(event):
            steps = -1 if event.delta > 0 else 1
            if abs(event.delta) >= 40:
                steps *= max(1, abs(event.delta) // 120)
            side_canvas.yview_scroll(int(steps), "units")
            return "break"

        self._build_sidebar(inner)
        # wheel over any sidebar widget scrolls the sidebar (preview has its own binding)
        def bind_sidebar(widget):
            widget.bind("<MouseWheel>", sidebar_wheel, add="+")
            for child in widget.winfo_children():
                bind_sidebar(child)
        bind_sidebar(inner)

        # ---- preview -------------------------------------------------------------
        preview_area = tk.Frame(main, bg=C_BG)
        preview_area.pack(side="left", fill="both", expand=True)

        # info / hint bar gets its own full-width frame so labels are never clipped
        bottom_bar = tk.Frame(preview_area, bg=C_BG)
        bottom_bar.pack(side="bottom", fill="x")
        self.info_var = tk.StringVar(value="")
        tk.Label(bottom_bar, textvariable=self.info_var, bg=C_BG, fg=C_TEXT,
                 font=self.F["info"]).pack(fill="x", pady=(6, 0))
        tk.Label(bottom_bar, bg=C_BG, fg=C_MUTED, font=self.F["hint"],
                 text="Scroll: resize output   •   Shift+Scroll: zoom preview   •   Drag: pan when zoomed"
                 ).pack(fill="x", pady=(0, 4))

        canvas_frame = tk.Frame(preview_area, bg=C_LINE)
        canvas_frame.pack(side="top", fill="both", expand=True)
        canvas_border = tk.Frame(canvas_frame, bg=C_LINE)
        self.canvas = tk.Canvas(canvas_border, bg=C_PREVIEW_BG, highlightthickness=0)
        self.canvas_xscroll = ttk.Scrollbar(canvas_frame, orient="horizontal", command=self.canvas.xview,
                                            style="Flat.Horizontal.TScrollbar")
        self.canvas_yscroll = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.canvas.yview,
                                            style="Flat.Vertical.TScrollbar")
        self.canvas.configure(xscrollcommand=self.canvas_xscroll.set, yscrollcommand=self.canvas_yscroll.set)
        self.canvas_yscroll.pack(side="right", fill="y")
        self.canvas_xscroll.pack(side="bottom", fill="x")
        canvas_border.pack(side="left", fill="both", expand=True, padx=3, pady=3)
        self.canvas.pack(fill="both", expand=True)
        self._sb_visible = True  # fresh scrollbars start packed; first draw may hide them

        c = self.canvas
        c.bind("<MouseWheel>", self._on_preview_wheel)
        c.bind("<Shift-MouseWheel>", self._on_zoom_wheel)
        c.bind("<Control-MouseWheel>", self._on_zoom_wheel)
        c.bind("<Button-4>", lambda e: self._on_preview_wheel(e, delta=120))
        c.bind("<Button-5>", lambda e: self._on_preview_wheel(e, delta=-120))
        c.bind("<Shift-Button-4>", lambda e: self._on_zoom_wheel(e, delta=120))
        c.bind("<Shift-Button-5>", lambda e: self._on_zoom_wheel(e, delta=-120))
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Configure>", self._on_canvas_configure)

    def _build_sidebar(self, parent):
        # ---- Size & aspect ---------------------------------------------------
        self._section(parent, "Size & aspect")

        # ---- headline feature: fit to a maximum file size -------------------------
        mode_row = tk.Frame(parent, bg=C_PANEL)
        mode_row.pack(fill="x", padx=14, pady=(0, 8))
        self.mode_dims_btn = self._flat_button(mode_row, "Dimensions",
                                               lambda: self.set_size_mode("dimensions"), accent=True, icon="ruler")
        self.mode_dims_btn.pack(side="left", padx=(0, 6))
        self.mode_target_btn = self._flat_button(mode_row, "File size",
                                                 lambda: self.set_size_mode("target"), icon="file-down")
        self.mode_target_btn.pack(side="left")

        self.target_card = tk.Frame(parent, bg=C_CARD)
        self.target_card.pack(fill="x", padx=14, pady=(0, 10))
        tk.Label(self.target_card, text="FIT TO MAX FILE SIZE", bg=C_CARD, fg=C_ACCENT,
                 font=self.F["section"], anchor="w").pack(fill="x", padx=12, pady=(10, 2))
        tk.Label(self.target_card, text="Aspect ratio is kept — SnapScale scales and tunes quality to fit.",
                 bg=C_CARD, fg=C_MUTED, font=self.F["label"], anchor="w", wraplength=248, justify="left"
                 ).pack(fill="x", padx=12, pady=(0, 6))
        tsize_row = tk.Frame(self.target_card, bg=C_CARD)
        tsize_row.pack(fill="x", padx=12, pady=2)
        tk.Label(tsize_row, text="Max size", bg=C_CARD, fg=C_TEXT, font=self.F["label"]).pack(side="left")
        target_entry = self._entry(tsize_row, self.target_value_var, width=7)
        target_entry.pack(side="left", padx=(8, 6))
        target_entry.bind("<KeyRelease>", lambda e: self.schedule_target_estimate())
        target_entry.bind("<Return>", lambda e: self.schedule_target_estimate(50))
        target_entry.bind("<FocusOut>", lambda e: self.schedule_target_estimate(100))
        self._menu(tsize_row, self.target_unit_var, ("KB", "MB"),
                   command=lambda: self.schedule_target_estimate(50), width=3).pack(side="left")
        tfmt_row = tk.Frame(self.target_card, bg=C_CARD)
        tfmt_row.pack(fill="x", padx=12, pady=2)
        tk.Label(tfmt_row, text="Format", bg=C_CARD, fg=C_TEXT, font=self.F["label"]).pack(side="left")
        self._menu(tfmt_row, self.target_format_var, ("JPG", "WebP", "PNG"),
                   command=lambda: self.schedule_target_estimate(50), width=5).pack(side="left", padx=(8, 0))
        tstrat_row = tk.Frame(self.target_card, bg=C_CARD)
        tstrat_row.pack(fill="x", padx=12, pady=2)
        tk.Label(tstrat_row, text="Strategy", bg=C_CARD, fg=C_TEXT, font=self.F["label"]).pack(side="left")
        self._menu(tstrat_row, self.target_strategy_var,
                   ("Balanced", "Keep resolution", "Keep quality"),
                   command=lambda: self.schedule_target_estimate(50)).pack(side="left", padx=(8, 0))
        tk.Label(self.target_card, textvariable=self.target_info_var, bg=C_CARD, fg=C_MUTED,
                 font=self.F["label"], anchor="w", wraplength=248, justify="left"
                 ).pack(fill="x", padx=12, pady=(6, 10))

        row = tk.Frame(parent, bg=C_PANEL)
        row.pack(fill="x", padx=14, pady=2)
        self._width_row = row
        self._label(row, "Width").pack(side="left")
        self.width_entry = self._entry(row, self.width_var, width=6)
        self.width_entry.pack(side="left", padx=(6, 8))
        self._label(row, "Height").pack(side="left")
        self.height_entry = self._entry(row, self.height_var, width=6)
        self.height_entry.pack(side="left", padx=6)
        self._size_controls += [self.width_entry, self.height_entry]
        lock_row = tk.Frame(parent, bg=C_PANEL)
        lock_row.pack(fill="x", padx=14, pady=(4, 0))
        _locked = bool(self.lock_var.get())
        self.lock_btn = self._flat_button(lock_row, "Locked" if _locked else "Unlocked", self.toggle_lock,
                                          accent=_locked, padx=9,
                                          icon="lock" if _locked else "unlock")
        self.lock_btn.pack(side="left")
        self._size_controls.append(self.lock_btn)
        self._label(lock_row, "keeps ratio").pack(side="left", padx=8)
        for entry, which in ((self.width_entry, "w"), (self.height_entry, "h")):
            entry.bind("<Return>", lambda e, w=which: self.commit_size_entry(w))
            entry.bind("<FocusOut>", lambda e, w=which: self.commit_size_entry(w))

        self._label(parent, "Scale of original size (%)").pack(fill="x", padx=14, pady=(8, 0))
        self.scale_slider = self._scale(parent, self.scale_var, 10, 300, self._on_scale_slider, "{:.0f}%")
        self._size_controls.append(self.scale_slider)

        self._label(parent, "Preset widths (px)").pack(fill="x", padx=14, pady=(8, 4))
        presets = tk.Frame(parent, bg=C_PANEL)
        presets.pack(fill="x", padx=14, pady=(0, 2))
        for label, w in (("1920", 1920), ("1280", 1280), ("800", 800), ("400", 400)):
            preset_btn = self._flat_button(presets, label, lambda w=w: self.apply_preset_width(w), padx=9)
            preset_btn.pack(side="left", padx=(0, 6))
            self._size_controls.append(preset_btn)
        presets2 = tk.Frame(parent, bg=C_PANEL)
        presets2.pack(fill="x", padx=14, pady=(2, 2))
        square_btn = self._flat_button(presets2, "1080 x 1080 square", self.apply_preset_square, padx=9)
        square_btn.pack(side="left")
        self._size_controls.append(square_btn)

        self._label(parent, "Resize mode (if unlocked)").pack(fill="x", padx=14, pady=(8, 2))
        mode_menu = self._menu(parent, self.mode_var, RESIZE_MODES,
                               command=lambda: self.schedule_render())
        mode_menu.pack(fill="x", padx=14)
        self._size_controls.append(mode_menu)

        self._label(parent, "Margin / padding around image (%)").pack(fill="x", padx=14, pady=(8, 0))
        self._scale(parent, self.margin_var, 0, 50, self.schedule_render, "{:.0f}%")
        bg_row = tk.Frame(parent, bg=C_PANEL)
        bg_row.pack(fill="x", padx=14, pady=(4, 0))
        self._label(bg_row, "Pad color").pack(side="left")
        self._swatch(bg_row, self.bg_hex).pack(side="left", padx=8)
        self._flat_button(bg_row, "Pick…", lambda: self.choose_color(self.bg_hex, "Margin color"), icon="pipette").pack(side="right")

        self._label(parent, "Export quality (JPG / WebP)").pack(fill="x", padx=14, pady=(8, 0))
        self._scale(parent, self.quality_var, 40, 100, lambda: None, "{:.0f}%")

        # ---- Filters (collapsed by default) ------------------------------------
        filter_header = tk.Frame(parent, bg=C_PANEL)
        filter_header.pack(fill="x", padx=14, pady=(18, 8))
        tk.Label(filter_header, text="FILTERS", bg=C_PANEL, fg=C_MUTED,
                 font=self.F["section"], anchor="w").pack(side="left")
        self.filters_btn = self._flat_button(filter_header, "Expand", self.toggle_filters, padx=8, icon="chevron-down")
        self.filters_btn.pack(side="right")
        self.filters_frame = tk.Frame(parent, bg=C_PANEL)
        for value, label in FILTERS:
            tk.Radiobutton(self.filters_frame, text=label, value=value, variable=self.filter_var,
                           command=self.schedule_render, bg=C_PANEL, fg=C_TEXT,
                           activebackground=C_PANEL, activeforeground=C_TEXT,
                           selectcolor=C_PANEL, font=self.F["check"], anchor="w", cursor="hand2").pack(fill="x", padx=14, pady=1)
        self._label(self.filters_frame, "Threshold for Pure B&W (0–255)").pack(fill="x", padx=14, pady=(6, 0))
        self._scale(self.filters_frame, self.threshold_var, 0, 255, self.schedule_render)

        # ---- Adjust basics ---------------------------------------------------------
        self._adjust_anchor = self._section(parent, "Adjust basics")
        self._label(parent, "Brightness").pack(fill="x", padx=14)
        self._scale(parent, self.brightness_var, 50, 150, self.schedule_render, "{:.0f}%")
        self._label(parent, "Contrast").pack(fill="x", padx=14, pady=(6, 0))
        self._scale(parent, self.contrast_var, 50, 150, self.schedule_render, "{:.0f}%")
        self._label(parent, "Rotate 90 degrees / flip").pack(fill="x", padx=14, pady=(8, 0))
        btn_row = tk.Frame(parent, bg=C_PANEL)
        btn_row.pack(fill="x", padx=14, pady=(8, 0))
        self._flat_button(btn_row, "Left", lambda: self.rotate_by(-90), padx=9).pack(side="left", padx=(0, 6))
        self._flat_button(btn_row, "Right", lambda: self.rotate_by(90), padx=9).pack(side="left")
        btn_row2 = tk.Frame(parent, bg=C_PANEL)
        btn_row2.pack(fill="x", padx=14, pady=(6, 0))
        self._flat_button(btn_row2, "Flip H", lambda: self.toggle_flip("h"), padx=9).pack(side="left", padx=(0, 6))
        self._flat_button(btn_row2, "Flip V", lambda: self.toggle_flip("v"), padx=9).pack(side="left")

        # ---- Crop & text ------------------------------------------------------------
        self._section(parent, "Crop & text")
        crop_row = tk.Frame(parent, bg=C_PANEL)
        crop_row.pack(fill="x", padx=14)
        self.crop_btn = self._flat_button(crop_row, "Crop: drag on image", self.toggle_crop_mode, icon="crop")
        self.crop_btn.pack(side="left")
        crop_row2 = tk.Frame(parent, bg=C_PANEL)
        crop_row2.pack(fill="x", padx=14, pady=(6, 0))
        self._flat_button(crop_row2, "Clear crop", self.clear_crop, icon="close").pack(side="left")
        self._label(parent, "Text overlay").pack(fill="x", padx=14, pady=(10, 2))
        text_entry = self._entry(parent, self.text_var, width=20)
        text_entry.configure(justify="left")
        text_entry.pack(fill="x", padx=14)
        text_entry.bind("<KeyRelease>", lambda e: self.schedule_render(180))
        self._label(parent, "Text size (% of width)").pack(fill="x", padx=14, pady=(8, 0))
        self._scale(parent, self.text_size_var, 2, 15, self.schedule_render, "{:.0f}%")
        tpos_row = tk.Frame(parent, bg=C_PANEL)
        tpos_row.pack(fill="x", padx=14, pady=2)
        pos_menu = self._menu(tpos_row, self.text_pos_var, TEXT_POSITIONS,
                              command=lambda: self.schedule_render())
        pos_menu.pack(side="left", fill="x", expand=True)
        trow2 = tk.Frame(parent, bg=C_PANEL)
        trow2.pack(fill="x", padx=14, pady=(4, 14))
        self._swatch(trow2, self.text_color_hex).pack(side="left")
        self._flat_button(trow2, "Text color…", lambda: self.choose_color(self.text_color_hex, "Text color")).pack(side="left", padx=8)
        # ---- Export settings ------------------------------------------------------
        self._section(parent, "Export")
        self._label(parent, "Default export folder").pack(fill="x", padx=14, pady=(0, 2))
        folder_row = tk.Frame(parent, bg=C_PANEL)
        folder_row.pack(fill="x", padx=14, pady=2)
        self.export_folder_label = tk.Label(folder_row, text="Same folder as original",
                                            bg=C_PANEL, fg=C_MUTED, font=self.F["label"],
                                            anchor="w", wraplength=150, justify="left")
        self.export_folder_label.pack(side="left", fill="x", expand=True)
        self._flat_button(folder_row, "Choose…", self._choose_export_folder, icon="open", padx=8).pack(side="right", padx=(6, 0))
        self._flat_button(folder_row, "Clear", self._clear_export_folder, icon="close", padx=8).pack(side="right")
        self._label(parent, "File name prefix").pack(fill="x", padx=14, pady=(8, 0))
        prefix_entry = self._entry(parent, self.prefix_var, width=20)
        prefix_entry.configure(justify="left")
        prefix_entry.pack(fill="x", padx=14, pady=2)
        prefix_entry.bind("<Return>", lambda e: self._save_settings())
        prefix_entry.bind("<FocusOut>", lambda e: self._save_settings())
        self._label(parent, "Added to every exported file name (e.g. small-).").pack(
            fill="x", padx=14, pady=(0, 6))
        self._update_export_folder_label()

        if self._filters_expanded:
            self.filters_frame.pack(before=self._adjust_anchor, fill="x")
            self.filters_btn.configure(text="Collapse")
            self._set_button_icon(self.filters_btn, "chevron-up")
        self.set_size_mode(self.size_mode_var.get() or "dimensions")

    def _build_statusbar(self):
        bar = tk.Frame(self._window_frame, bg=C_PANEL, height=28)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        self._status_bar = bar
        tk.Frame(bar, bg=C_LINE, height=1).pack(side="top", fill="x")
        tk.Label(bar, textvariable=self.status_var, bg=C_PANEL, fg=C_MUTED,
                 font=self.F["status"], anchor="w").pack(side="left", padx=12, fill="x", expand=True)

    def _bind_keys(self):
        self.root.bind("<Control-o>", lambda e: self.open_dialog())
        self.root.bind("<Control-s>", lambda e: self.export_dialog())
        self.root.bind("<Control-v>", lambda e: self.paste_clipboard())
        self.root.bind("<Escape>", lambda e: self._cancel_modes())

    def set_status(self, msg):
        self.status_var.set(msg)

    # ------------------------------------------------------------------ color
    def choose_color(self, hex_var, title):
        rgb = hex_to_rgb(hex_var.get()) or (255, 255, 255)
        chosen = show_color_picker(self.root, rgb, title)
        if chosen:
            hex_var.set(chosen.lower())
            self.schedule_render(30)

    def _commit_hex(self, hex_var):
        rgb = hex_to_rgb(hex_var.get())
        if rgb is None:
            hex_var.set(self._valid_hex.get(id(hex_var), "#ff0000"))
        else:
            hex_var.set(rgb_to_hex(rgb))
        self.schedule_render(30)

    # ------------------------------------------------------------------ image load
    def load_path(self, path):
        try:
            with Image.open(path) as im:
                loaded = _normalize_loaded(im)
        except Exception as exc:
            messagebox.showerror("SnapScale", f"Could not open that image:\n{exc}")
            return
        self.last_dir = os.path.dirname(os.path.abspath(path))
        self.load_image(loaded, path, source_path=path)

    def load_image(self, img, label, source_path=None):
        self.source_path = source_path
        self.original = img.copy()
        self.working = img.copy()
        self.working.thumbnail((MAX_WORKING_DIM, MAX_WORKING_DIM), Image.LANCZOS)
        self.image_id += 1
        self._stage_key = None
        self._stage_cache = None
        self.reset_edit_params()
        ow, oh = self.original.size
        self.set_output(ow, oh, update_scale=True)
        self.root.title(f"SnapScale — {os.path.basename(label) if source_path else label}")
        self.set_status(f"Loaded {label}  •  {ow}×{oh}px  •  preview uses a fast {MAX_WORKING_DIM}px working copy; export is full-res")
        self.render_preview()

    def open_dialog(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Open an image",
            initialdir=self.last_dir,
            filetypes=[
                ("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.load_path(path)

    def paste_clipboard(self):
        try:
            img = ImageGrab.getclipboard_image()
        except Exception:
            img = None
        if img is not None:
            try:
                loaded = _normalize_loaded(img)
            except Exception:
                loaded = img.convert("RGB")
            self.load_image(loaded, "image from clipboard")
            return
        try:
            text = self.root.clipboard_get()
        except Exception:
            text = ""
        if text and os.path.isfile(text.strip()):
            self.load_path(text.strip())
            return
        self.set_status("No image on the clipboard (copy an image first, then Ctrl+V)")

    # ------------------------------------------------------------------ params
    def stage_dims(self, base_size):
        w, h = base_size
        if int(self.rotate_cw.get()) % 180 != 0:
            w, h = h, w
        if self.crop_frac:
            x0, y0, x1, y1 = self.crop_frac
            w = max(1, int(round(w * (x1 - x0))))
            h = max(1, int(round(h * (y1 - y0))))
        return w, h

    def current_aspect(self):
        if self.original is None:
            return 1.0
        w, h = self.stage_dims(self.original.size)
        return (h / w) if w else 1.0

    def stage_params(self):
        return dict(
            rotate_cw=int(self.rotate_cw.get()),
            flip_h=bool(self.flip_h.get()),
            flip_v=bool(self.flip_v.get()),
            crop_frac=self.crop_frac,
            brightness=float(self.brightness_var.get()),
            contrast=float(self.contrast_var.get()),
            filter_name=self.filter_var.get(),
            threshold=int(self.threshold_var.get()),
        )

    def get_stage(self, base):
        params = self.stage_params()
        key = (id(base), base.size, base.mode, self.image_id,
               tuple(sorted(params.items())))
        if self._stage_cache is not None and self._stage_key == key:
            return self._stage_cache
        result = render_stage(base, **params)
        # single-entry cache: resizing reuses it instead of re-filtering
        self._stage_cache = result
        self._stage_key = key
        return result

    # ------------------------------------------------------------------ size controls
    def set_output(self, w, h, update_scale=False):
        w = clamp(int(round(w)), 1, 20000)
        h = clamp(int(round(h)), 1, 20000)
        self.out_w, self.out_h = w, h
        self.syncing = True
        try:
            self.width_var.set(str(w))
            self.height_var.set(str(h))
            if update_scale and self.original is not None:
                sw, _ = self.stage_dims(self.original.size)
                if sw:
                    self.scale_var.set(clamp(w * 100.0 / sw, 10, 300))
        finally:
            self.syncing = False
        self._update_info()
        self.schedule_render(60)

    def commit_size_entry(self, which):
        if self.syncing or self.original is None:
            return
        try:
            value = int(float(self.width_var.get() if which == "w" else self.height_var.get()))
        except (TypeError, ValueError):
            self.width_var.set(str(self.out_w))
            self.height_var.set(str(self.out_h))
            return
        value = clamp(value, 1, 20000)
        aspect = self.current_aspect()
        if which == "w":
            new_h = locked_height(value, aspect) if self.lock_var.get() else self.out_h
            self.set_output(value, new_h, update_scale=True)
        else:
            new_w = locked_width(value, aspect) if self.lock_var.get() else self.out_w
            self.set_output(new_w, value, update_scale=True)

    def _on_scale_slider(self):
        if self.syncing or self.original is None:
            return
        pct = float(self.scale_var.get())
        sw, sh = self.stage_dims(self.original.size)
        new_w = max(1, int(round(sw * pct / 100.0)))
        if self.lock_var.get():
            new_h = locked_height(new_w, sh / sw if sw else 1.0)
        else:
            new_h = max(1, int(round(sh * pct / 100.0)))
        self.syncing = True
        try:
            self.width_var.set(str(new_w))
            self.height_var.set(str(new_h))
        finally:
            self.syncing = False
        self.out_w, self.out_h = new_w, new_h
        self._update_info()
        self.schedule_render(60)

    def toggle_lock(self):
        locked = not self.lock_var.get()
        self.lock_var.set(locked)
        self.lock_btn.configure(text="Locked" if locked else "Unlocked")
        self._set_button_icon(self.lock_btn, "lock" if locked else "unlock")
        self._set_button_active(self.lock_btn, locked)
        if locked and self.original is not None:
            self.set_output(self.out_w, locked_height(self.out_w, self.current_aspect()), update_scale=True)
        self.set_status("Aspect ratio locked — changing width updates height (and vice versa)"
                        if locked else "Aspect unlocked — width and height are independent (try Fit/Fill modes)")

    # ---- target file size mode ---------------------------------------------
    def _target_settings(self):
        try:
            value = float(self.target_value_var.get())
            if value <= 0:
                value = 500.0
        except (TypeError, ValueError):
            value = 500.0
        multiplier = 1000 if self.target_unit_var.get() == "KB" else 1000 * 1000
        fmt = {"JPG": "jpg", "WebP": "webp", "PNG": "png"}.get(self.target_format_var.get(), "jpg")
        strategy = {"Balanced": "balanced", "Keep resolution": "resolution",
                    "Keep quality": "quality"}.get(self.target_strategy_var.get(), "balanced")
        return int(value * multiplier), fmt, strategy

    def _compute_target_fit(self, base, fmt, resample):
        # Returns ((w, h, quality, nbytes), stage_rgb, stage_alpha, finish)
        # for the given base image (working copy for estimates, original for export).
        stage_rgb, stage_alpha = self.get_stage(base)
        src_w, src_h = stage_rgb.size
        finish = self._finish_params(src_w, src_h)
        finish["mode"] = "Stretch"  # aspect is already preserved by the fitted dims

        def render(w, h):
            return render_finish(stage_rgb, stage_alpha, w, h, resample=resample, **finish)

        target, _fmt, strategy = self._target_settings()
        fit = fit_to_target_bytes(render, src_w, src_h, fmt, target, strategy,
                                  base_quality=int(self.quality_var.get()))
        return fit, stage_rgb, stage_alpha, finish

    def schedule_target_estimate(self, delay=500):
        if self._target_after is not None:
            try:
                self.root.after_cancel(self._target_after)
            except Exception:
                pass
        self._target_after = self.root.after(int(delay), self._update_target_estimate)

    def _update_target_estimate(self):
        self._target_after = None
        if self.original is None or self.size_mode_var.get() != "target":
            return
        target, fmt, strategy = self._target_settings()
        try:
            finish_key = repr(sorted((k, repr(v)) for k, v in self._finish_params(0, 0).items()
                                     if k != "mode"))
            stage_key = repr(sorted((k, repr(v)) for k, v in self.stage_params().items()))
            cache_key = (self.image_id, fmt, target, strategy, int(self.quality_var.get()),
                         stage_key, finish_key)
            cached = self._target_cache.get(cache_key)
            if cached is not None:
                est_w, est_h, fit_q, fit_n = cached
            else:
                (fit_w, fit_h, fit_q, fit_n), s_rgb, _s_a, _fin = self._compute_target_fit(
                    self.working, fmt, Image.BICUBIC)
                full_w, _full_h = self.stage_dims(self.original.size)
                factor = full_w / max(1, s_rgb.size[0])
                est_w = max(1, int(round(fit_w * factor)))
                est_h = max(1, int(round(fit_h * factor)))
                self._target_cache[cache_key] = (est_w, est_h, fit_q, fit_n)
        except Exception as exc:
            self.target_info_var.set(f"Could not estimate yet: {exc}")
            return
        self._target_fit_result = (est_w, est_h, fit_q, fit_n)
        fmt_label = fmt.upper()
        q_txt = f" q{fit_q}" if fit_q else ""
        self.target_info_var.set(
            f"Estimated {est_w}x{est_h}px • {fmt_label}{q_txt} • fits {target / 1000:g} KB (exact fit on export)")
        self.set_output(est_w, est_h, update_scale=True)

    def _set_size_controls_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for widget in self._size_controls:
            try:
                widget.configure(state=state)
            except Exception:
                pass

    def set_size_mode(self, mode):
        self.size_mode_var.set(mode)
        target = mode == "target"
        if hasattr(self, "mode_dims_btn"):
            self._set_button_active(self.mode_dims_btn, not target)
            self._set_button_active(self.mode_target_btn, target)
        if target:
            self.target_card.pack(before=self._width_row, fill="x", padx=14, pady=(0, 10))
            self._set_size_controls_enabled(False)
            self._target_cache.clear()
            self.schedule_target_estimate(150)
            self.set_status("File-size mode: set a maximum size — aspect ratio is kept automatically")
        else:
            self.target_card.pack_forget()
            self._set_size_controls_enabled(True)
            self._target_fit_result = None

    def apply_preset_width(self, w):
        if not self.lock_var.get():
            self.toggle_lock()
        self.set_output(w, locked_height(w, self.current_aspect()), update_scale=True)

    def apply_preset_square(self):
        if self.lock_var.get():
            self.toggle_lock()
        self.mode_var.set("Fit (pad)")
        self.set_output(1080, 1080, update_scale=True)

    def _update_info(self):
        if self.original is None:
            self.info_var.set("")
            return
        ow, oh = self.original.size
        fw, fh = final_size(self.out_w, self.out_h, float(self.margin_var.get()))
        margin_txt = f"  →  export {fw}x{fh}" if (fw, fh) != (self.out_w, self.out_h) else ""
        target_txt = ""
        if self.size_mode_var.get() == "target":
            target_bytes, _fmt, _strat = self._target_settings()
            target_txt = f"   •   max {target_bytes / 1000:g} KB"
        self.info_var.set(f"{ow}x{oh}  →  {self.out_w}x{self.out_h}px{margin_txt}{target_txt}   •   zoom {self.zoom:.0%}")

    # ------------------------------------------------------------------ edits
    def rotate_by(self, deg):
        self.rotate_cw.set((int(self.rotate_cw.get()) + deg) % 360)
        self.crop_frac = None
        self._stage_cache = None
        self.set_output(self.out_w, self.out_h, update_scale=True)
        self.schedule_render(30)
        self.set_status(f"Rotated {'right' if deg > 0 else 'left'} ({self.rotate_cw.get()}°). Crop cleared because orientation changed.")

    def toggle_flip(self, which):
        var = self.flip_h if which == "h" else self.flip_v
        var.set(not var.get())
        self.crop_frac = None
        self._stage_cache = None
        self.schedule_render(30)
        self.set_status("Flipped horizontally. Crop cleared." if which == "h" else "Flipped vertically. Crop cleared.")

    def toggle_crop_mode(self):
        self.crop_mode = not self.crop_mode
        self._set_button_active(self.crop_btn, self.crop_mode)
        self.canvas.configure(cursor="crosshair" if self.crop_mode else "")
        self.set_status("Crop mode: drag a rectangle over the image" if self.crop_mode else "Crop mode off")

    def toggle_filters(self):
        if self._filters_expanded:
            self.filters_frame.pack_forget()
            self._filters_expanded = False
            self.filters_btn.configure(text="Expand")
            self._set_button_icon(self.filters_btn, "chevron-down")
        else:
            self.filters_frame.pack(before=self._adjust_anchor, fill="x")
            self._filters_expanded = True
            self.filters_btn.configure(text="Collapse")
            self._set_button_icon(self.filters_btn, "chevron-up")

    def clear_crop(self):
        if self.crop_frac is not None:
            self.crop_frac = None
            self._stage_cache = None
            self.schedule_render(30)
            self.set_status("Crop cleared")

    def _cancel_modes(self):
        self.crop_mode = False
        if hasattr(self, "crop_btn"):
            self._set_button_active(self.crop_btn, False)
        self.canvas.configure(cursor="")
        self.schedule_render(30)

    def reset_edit_params(self):
        self.syncing = True
        try:
            self.rotate_cw.set(0)
            self.flip_h.set(False)
            self.flip_v.set(False)
            self.crop_frac = None
            self.crop_mode = False
            self.zoom = 1.0
            self.filter_var.set("none")
            self.threshold_var.set(128)
            self.brightness_var.set(100)
            self.contrast_var.set(100)
            self.text_var.set("")
            self.text_size_var.set(6)
            self.text_color_hex.set("#ffffff")
            self.text_pos_var.set("Bottom center")
            self.margin_var.set(0)
            self.lock_var.set(True)
            self.mode_var.set("Stretch")
            if hasattr(self, "lock_btn"):
                self.lock_btn.configure(text="Locked")
                self._set_button_icon(self.lock_btn, "lock")
                self._set_button_active(self.lock_btn, True)
            if hasattr(self, "crop_btn"):
                self._set_button_active(self.crop_btn, False)
            if hasattr(self, "mode_dims_btn"):
                self._target_cache.clear()
                self.set_size_mode("dimensions")
        finally:
            self.syncing = False
        self._stage_key = None
        self._stage_cache = None

    def reset_edits(self):
        if self.original is None:
            return
        self.reset_edit_params()
        ow, oh = self.original.size
        self.set_output(ow, oh, update_scale=True)
        self.render_preview()
        self.set_status("All edits reset")

    # ------------------------------------------------------------------ rendering
    def schedule_render(self, delay=120):
        if self._render_after is not None:
            try:
                self.root.after_cancel(self._render_after)
            except Exception:
                pass
        self._render_after = self.root.after(int(delay), self._do_scheduled_render)

    def _do_scheduled_render(self):
        self._render_after = None
        self.render_preview()

    def _finish_params(self, out_w, out_h):
        return dict(
            mode=self.mode_var.get(),
            bg=hex_to_rgb(self.bg_hex.get()) or (255, 255, 255),
            margin_pct=float(self.margin_var.get()),
            text=self.text_var.get(),
            text_size_pct=float(self.text_size_var.get()),
            text_color=hex_to_rgb(self.text_color_hex.get()) or (255, 255, 255),
            text_position=self.text_pos_var.get(),
        )

    def render_preview(self):
        if self.original is None:
            return
        rgb, alpha = self.get_stage(self.working)
        fw, fh = final_size(self.out_w, self.out_h, float(self.margin_var.get()))
        scale = min(1.0, MAX_WORKING_DIM / max(fw, fh, 1))
        pw, ph = max(1, int(round(self.out_w * scale))), max(1, int(round(self.out_h * scale)))
        self.preview_img = render_finish(rgb, alpha, pw, ph,
                                         resample=Image.BICUBIC, **self._finish_params(pw, ph))
        self._update_info()
        self._draw_preview()

    def _draw_preview(self):
        c = self.canvas
        c.delete("all")
        self._drag_rect_id = None
        if self.preview_img is None:
            return
        cw = max(c.winfo_width(), 200)
        ch = max(c.winfo_height(), 200)
        iw, ih = self.preview_img.size
        fit_scale = min((cw - 32) / iw, (ch - 32) / ih)
        disp_w = max(1, int(round(iw * fit_scale * self.zoom)))
        disp_h = max(1, int(round(ih * fit_scale * self.zoom)))

        # display copy: flatten alpha onto the preview background (export keeps alpha)
        if self.preview_img.mode == "RGBA":
            disp_src = Image.new("RGB", self.preview_img.size, (20, 18, 32))
            disp_src.paste(self.preview_img, (0, 0), self.preview_img.split()[3])
        else:
            disp_src = self.preview_img.convert("RGB")
        shown = disp_src.resize((disp_w, disp_h), Image.LANCZOS if disp_w < iw else Image.BICUBIC)
        photo = ImageTk.PhotoImage(shown)
        # keep a reference so Tk doesn't garbage-collect it
        self._photo_ref = photo

        region_w = max(cw, disp_w + 32)
        region_h = max(ch, disp_h + 32)
        ox = (region_w - disp_w) // 2
        oy = (region_h - disp_h) // 2
        self.disp_box = (ox, oy, ox + disp_w, oy + disp_h)
        # preview scrollbars only exist when zoomed in beyond the viewport
        need_sb = region_w > cw + 4 or region_h > ch + 4
        if need_sb != self._sb_visible:
            self._sb_visible = need_sb
            if need_sb:
                self.canvas_yscroll.pack(side="right", fill="y")
                self.canvas_xscroll.pack(side="bottom", fill="x")
                self.canvas.pack(side="left", fill="both", expand=True)
            else:
                self.canvas_yscroll.pack_forget()
                self.canvas_xscroll.pack_forget()
        c.configure(scrollregion=(0, 0, region_w, region_h))
        if self._center_next_draw:
            self._center_next_draw = False
            c.xview_moveto(clamp((1 - cw / max(region_w, 1)) / 2, 0.0, 1.0))
            c.yview_moveto(clamp((1 - ch / max(region_h, 1)) / 2, 0.0, 1.0))
        c.create_image(ox + disp_w / 2, oy + disp_h / 2, image=photo, anchor="center")
        c.create_rectangle(ox - 1, oy - 1, ox + disp_w + 1, oy + disp_h + 1, outline="#9aa5b5", width=1)
        if self.crop_frac is not None:
            c.create_text(ox + 6, max(oy - 12, 10), anchor="w", fill=C_ACCENT,
                          font=self.F["hint"], text="cropped — Clear crop in the sidebar to undo")

    # ------------------------------------------------------------------ canvas interaction
    def _canvas_xy(self, event):
        return self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)

    def _relative_pos(self, event):
        if self.disp_box is None:
            return None
        x, y = self._canvas_xy(event)
        x0, y0, x1, y1 = self.disp_box
        rx = clamp((x - x0) / max(1, (x1 - x0)), 0.0, 1.0)
        ry = clamp((y - y0) / max(1, (y1 - y0)), 0.0, 1.0)
        return rx, ry

    def _on_press(self, event):
        if self.preview_img is None:
            return
        if self.crop_mode:
            self._drag_start = (self._canvas_xy(event), self._relative_pos(event))
            return
        # pan when zoomed in
        region = self.canvas.configure("scrollregion")[-1]
        try:
            parts = [float(v) for v in str(region).split()]
            rw, rh = parts[2] - parts[0], parts[3] - parts[1]
        except Exception:
            rw = rh = 1.0
        self._pan_start = (self._canvas_xy(event), self.canvas.xview()[0], self.canvas.yview()[0], rw, rh)
        self.canvas.configure(cursor="fleur")

    def _on_drag(self, event):
        if self._drag_start is not None and self.crop_mode:
            (sx, sy), _ = self._drag_start
            ex, ey = self._canvas_xy(event)
            if self._drag_rect_id is not None:
                self.canvas.delete(self._drag_rect_id)
            self._drag_rect_id = self.canvas.create_rectangle(sx, sy, ex, ey, outline=C_ACCENT, width=2)
            return
        if self._pan_start is not None:
            (sx, sy), fx, fy, rw, rh = self._pan_start
            ex, ey = self._canvas_xy(event)
            if rw > 0:
                self.canvas.xview_moveto(clamp(fx - (ex - sx) / rw, 0.0, 1.0))
            if rh > 0:
                self.canvas.yview_moveto(clamp(fy - (ey - sy) / rh, 0.0, 1.0))

    def _on_release(self, event):
        self.canvas.configure(cursor="crosshair" if self.crop_mode else "")
        if self._pan_start is not None:
            self._pan_start = None
        if self._drag_start is not None and self.crop_mode:
            _, start_rel = self._drag_start
            end_rel = self._relative_pos(event)
            self._drag_start = None
            if start_rel is not None and end_rel is not None:
                rel = (min(start_rel[0], end_rel[0]), min(start_rel[1], end_rel[1]),
                       max(start_rel[0], end_rel[0]), max(start_rel[1], end_rel[1]))
                if (rel[2] - rel[0]) > 0.01 and (rel[3] - rel[1]) > 0.01:
                    self.crop_frac = compose_crop(self.crop_frac, rel)
                    self._stage_cache = None
                    self.crop_mode = False
                    self._set_button_active(self.crop_btn, False)
                    self.canvas.configure(cursor="")
                    # keep typed size sensible: refit scale slider to new stage size
                    self.set_output(self.out_w, self.out_h, update_scale=True)
                    self.set_status("Cropped. Clear crop in the sidebar to undo.")
                else:
                    self.schedule_render(30)

    def _on_preview_wheel(self, event, delta=None):
        """Plain scroll over the preview RESIZES the output (SnapScale's signature move)."""
        if self.original is None:
            return "break"
        d = event.delta if delta is None else delta
        new_w, new_h = wheel_resize_size(self.out_w, self.out_h, d, self.lock_var.get(), self.current_aspect())
        self.set_output(new_w, new_h, update_scale=True)
        return "break"

    def _on_zoom_wheel(self, event, delta=None):
        """Shift/Ctrl+scroll zooms the preview only; export size is untouched."""
        d = event.delta if delta is None else delta
        factor = 1.2 if d > 0 else (1 / 1.2)
        self.zoom = clamp(self.zoom * factor, 0.2, 10.0)
        self._center_next_draw = True
        self._update_info()
        self.schedule_render(30)
        return "break"

    def _on_canvas_configure(self, event):
        if event.widget is not self.canvas or self.preview_img is None:
            return
        if self._canvas_after is not None:
            try:
                self.root.after_cancel(self._canvas_after)
            except Exception:
                pass
        self._canvas_after = self.root.after(120, self._do_canvas_render)

    def _do_canvas_render(self):
        self._canvas_after = None
        self._draw_preview()

    # ------------------------------------------------------------------ export
    # ---- settings (export folder / filename prefix / theme) ------------------
    def _settings_path(self):
        if getattr(sys, "frozen", False):
            base = os.path.dirname(os.path.abspath(sys.executable))
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base, "snapscale_settings.json")

    def _load_settings(self):
        try:
            with open(self._settings_path(), encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        folder = data.get("export_folder") or ""
        if isinstance(folder, str):
            self.export_folder_var.set(folder)
        prefix = data.get("prefix") or ""
        if isinstance(prefix, str):
            self.prefix_var.set(prefix)
        theme = data.get("theme")
        if theme in THEMES:
            self.theme_name = theme
            _apply_palette(theme)
            self.root.configure(bg=C_BG)

    def _save_settings(self):
        data = {
            "export_folder": self.export_folder_var.get(),
            "prefix": self.prefix_var.get(),
            "theme": self.theme_name,
        }
        try:
            with open(self._settings_path(), "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except Exception:
            pass

    def _update_export_folder_label(self):
        folder = self.export_folder_var.get().strip()
        if hasattr(self, "export_folder_label"):
            self.export_folder_label.configure(
                text=folder or "Same folder as original",
                fg=C_TEXT if folder else C_MUTED)

    def _choose_export_folder(self):
        current = self.export_folder_var.get().strip()
        start = current if current and os.path.isdir(current) else self.last_dir
        chosen = filedialog.askdirectory(parent=self.root, title="Default export folder",
                                         initialdir=start if os.path.isdir(start) else None)
        if chosen:
            self.export_folder_var.set(chosen)
            self._update_export_folder_label()
            self._save_settings()
            self.set_status(f"Exports will go to {chosen} by default")

    def _clear_export_folder(self):
        self.export_folder_var.set("")
        self._update_export_folder_label()
        self._save_settings()
        self.set_status("Exports will use the original image's folder")

    def _default_export_name(self, ext):
        prefix = sanitize_prefix(self.prefix_var.get())
        if self.source_path:
            stem = os.path.splitext(os.path.basename(self.source_path))[0]
            return f"{prefix}{stem}-snapscale{ext}"
        return f"{prefix}snapscale-output{ext}"

    # ---- drag and drop ---------------------------------------------------------
    def _setup_drag_drop(self):
        if TkinterDnD is None or not hasattr(self.root, "drop_target_register"):
            return
        for widget in (self.root, self.canvas):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _on_drop(self, event):
        data = getattr(event, "data", "") or ""
        splitlist = None
        try:
            splitlist = self.root.tk.splitlist
        except Exception:
            splitlist = None
        paths = parse_drop_data(data, splitlist)
        if not any(os.path.isfile(p) for p in paths):
            # Tcl list parsing mangles plain (non-list-encoded) Windows paths;
            # fall back to parsing the raw string.
            fallback = parse_drop_data(data, None)
            if fallback:
                paths = fallback
        for path in paths:
            if os.path.isfile(path) and path.lower().endswith(IMAGE_EXTENSIONS):
                self.load_path(path)
                return
        if paths:
            self.set_status("That doesn't look like a supported image (PNG/JPG/WebP/BMP/GIF/TIFF)")

    def export_dialog(self):
        if self.original is None:
            return
        default_ext = ".png"
        if self.size_mode_var.get() == "target":
            _tb, fmt, _st = self._target_settings()
            default_ext = {"jpg": ".jpg", "webp": ".webp", "png": ".png"}.get(fmt, ".png")
        default_name = self._default_export_name(default_ext)
        chosen_folder = self.export_folder_var.get().strip()
        initial_dir = chosen_folder if chosen_folder and os.path.isdir(chosen_folder) else self.last_dir
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export image",
            initialdir=initial_dir, initialfile=default_name,
            defaultextension=default_ext,
            filetypes=[
                ("PNG", "*.png"), ("JPEG", "*.jpg *.jpeg"),
                ("WebP", "*.webp"), ("BMP", "*.bmp"), ("TIFF", "*.tif *.tiff"),
            ],
        )
        if not path:
            return
        self.save_to(path)

    def save_to(self, path):
        ext = os.path.splitext(path)[1].lower()
        img = None
        target_note = ""
        try:
            target_fmt = {".jpg": "jpg", ".jpeg": "jpg", ".webp": "webp",
                          ".png": "png"}.get(ext)
            if self.size_mode_var.get() == "target" and target_fmt:
                # Exact fit at full resolution for the chosen format.
                self.root.configure(cursor="watch")
                self.root.update_idletasks()
                try:
                    (fit_w, fit_h, fit_q, _fit_n), s_rgb, s_alpha, finish = \
                        self._compute_target_fit(self.original, target_fmt, Image.LANCZOS)
                finally:
                    self.root.configure(cursor="")
                img = render_finish(s_rgb, s_alpha, fit_w, fit_h,
                                    resample=Image.LANCZOS, **finish)
                data = encode_image_bytes(img, target_fmt, fit_q or 90)
                with open(path, "wb") as fh:
                    fh.write(data)
                target_bytes, _f, _s = self._target_settings()
                if len(data) <= target_bytes:
                    target_note = f"  •  fitted to ≤{target_bytes / 1000:g} KB"
                else:
                    target_note = f"  •  smallest possible is still over {target_bytes / 1000:g} KB"
            else:
                rgb, alpha = self.get_stage(self.original)
                img = render_finish(rgb, alpha, self.out_w, self.out_h,
                                    resample=Image.LANCZOS, **self._finish_params(self.out_w, self.out_h))
                quality = int(self.quality_var.get())
                if ext in (".jpg", ".jpeg", ".bmp"):
                    if img.mode == "RGBA":
                        bg = Image.new("RGB", img.size, hex_to_rgb(self.bg_hex.get()) or (255, 255, 255))
                        bg.paste(img, (0, 0), img.split()[3])
                        img = bg
                    elif img.mode != "RGB":
                        img = img.convert("RGB")
                    if ext == ".bmp":
                        img.save(path, format="BMP")
                    else:
                        img.save(path, format="JPEG", quality=quality, optimize=True, progressive=True)
                elif ext == ".webp":
                    img.save(path, format="WEBP", quality=quality, method=4)
                elif ext in (".tif", ".tiff"):
                    img.save(path, format="TIFF")
                else:
                    img.save(path, format="PNG", optimize=True)
        except Exception as exc:
            messagebox.showerror("SnapScale", f"Could not save:\n{exc}")
            return False
        self.last_dir = os.path.dirname(os.path.abspath(path))
        try:
            size_kb = os.path.getsize(path) / 1000.0
            size_txt = f" ({size_kb:.0f} KB)" if size_kb >= 10 else f" ({size_kb:.1f} KB)"
        except OSError:
            size_txt = ""
        self.set_status(f"Saved {path}{size_txt}  •  {img.size[0]}×{img.size[1]}px{target_note}")
        return True


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    app = SnapScaleApp(root, initial_path=(argv[0] if argv else None))
    root.mainloop()
    return app


if __name__ == "__main__":
    main()
