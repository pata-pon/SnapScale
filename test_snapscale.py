"""Stdlib unittest suite for SnapScale's pure image pipeline (no GUI needed).

Run:  python -m unittest -v test_snapscale
"""
import os
import tempfile
import unittest

from PIL import Image

import snapscale as ss


def pixels(img):
    get = getattr(img, "get_flattened_data", None) or img.getdata
    return list(get())


def sample_image():
    img = Image.new("RGB", (120, 80))
    # left half red, right half blue, a white square in the middle
    for y in range(80):
        for x in range(120):
            if 50 <= x < 70 and 30 <= y < 50:
                img.putpixel((x, y), (255, 255, 255))
            elif x < 60:
                img.putpixel((x, y), (220, 30, 30))
            else:
                img.putpixel((x, y), (30, 30, 220))
    return img


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.img = sample_image()

    def test_grayscale_is_gray_and_rgb(self):
        out = ss.apply_filter(self.img, "grayscale")
        self.assertEqual(out.mode, "RGB")
        self.assertEqual(out.size, self.img.size)
        r, g, b = out.getpixel((10, 10))
        self.assertEqual((r, g, b), (r, r, r))

    def test_threshold_only_black_and_white(self):
        out = ss.apply_filter(self.img, "threshold", threshold=128)
        values = set(pixels(out))
        self.assertTrue(values <= {(0, 0, 0), (255, 255, 255)}, values)

    def test_highcontrast(self):
        out = ss.apply_filter(self.img, "highcontrast")
        r, g, b = out.getpixel((10, 10))
        self.assertEqual((r, g, b), (r, r, r))
        self.assertLess(r, 80)  # dark red becomes quite dark

    def test_sepia_is_warm(self):
        out = ss.apply_filter(self.img, "sepia")
        r, g, b = out.getpixel((10, 10))
        self.assertGreater(r, b + 20)

    def test_sketch_mostly_light_with_dark_lines(self):
        out = ss.apply_filter(self.img, "sketch")
        px = pixels(out)
        light = sum(1 for p in px if p[0] > 200)
        dark = sum(1 for p in px if p[0] < 80)
        self.assertGreater(light, len(px) * 0.5)
        self.assertGreater(dark, 0)

    def test_invert_exact(self):
        out = ss.apply_filter(self.img, "invert")
        self.assertEqual(out.getpixel((10, 10)), (35, 225, 225))

    def test_warm_and_cool_shift(self):
        warm = ss.apply_filter(self.img, "warm")
        cool = ss.apply_filter(self.img, "cool")
        self.assertGreater(warm.getpixel((10, 10))[0], self.img.getpixel((10, 10))[0])
        self.assertLess(cool.getpixel((10, 10))[2], 255)
        self.assertGreater(cool.getpixel((110, 10))[2], self.img.getpixel((110, 10))[2] - 5)


class ColourSwapTests(unittest.TestCase):
    def test_exact_replace(self):
        img = sample_image()
        out = ss.replace_color(img, (220, 30, 30), (0, 200, 255), tolerance=0)
        self.assertEqual(out.getpixel((10, 10)), (0, 200, 255))
        self.assertEqual(out.getpixel((110, 10)), (30, 30, 220))  # untouched

    def test_tolerance_replace(self):
        img = Image.new("RGB", (4, 4), (225, 35, 32))
        out = ss.replace_color(img, (220, 30, 30), (0, 0, 0), tolerance=10)
        self.assertEqual(out.getpixel((0, 0)), (0, 0, 0))
        out2 = ss.replace_color(img, (220, 30, 30), (0, 0, 0), tolerance=2)
        self.assertEqual(out2.getpixel((0, 0)), (225, 35, 32))


class ResizeTests(unittest.TestCase):
    def setUp(self):
        self.img = sample_image()  # 120x80, aspect h/w = 2/3

    def test_stretch(self):
        out = ss.full_pipeline(self.img, 60, 60, mode="Stretch")
        self.assertEqual(out.size, (60, 60))

    def test_fit_pads_to_exact_size(self):
        out = ss.full_pipeline(self.img, 100, 100, mode="Fit (pad)", bg=(255, 255, 255))
        self.assertEqual(out.size, (100, 100))
        # top letterbox band is the pad colour (fitted height = 67, offset ~16)
        self.assertEqual(out.getpixel((50, 2)), (255, 255, 255))

    def test_fill_crops_to_exact_size(self):
        out = ss.full_pipeline(self.img, 100, 100, mode="Fill (crop)")
        self.assertEqual(out.size, (100, 100))

    def test_locked_helpers(self):
        self.assertEqual(ss.locked_height(240, 80 / 120), 160)
        self.assertEqual(ss.locked_width(160, 80 / 120), 240)

    def test_wheel_resize_locked(self):
        w, h = ss.wheel_resize_size(800, 533, 120, True, 2 / 3)
        self.assertGreater(w, 800)
        self.assertAlmostEqual(h / w, 2 / 3, delta=0.01)
        w2, h2 = ss.wheel_resize_size(800, 533, -120, True, 2 / 3)
        self.assertLess(w2, 800)

    def test_wheel_resize_unlocked_scales_both(self):
        w, h = ss.wheel_resize_size(800, 400, 120, False, 0.5)
        self.assertEqual((w, h), (840, 420))

    def test_margin_adds_to_final_size(self):
        out = ss.full_pipeline(self.img, 200, 100, mode="Stretch", margin_pct=10, bg=(0, 0, 0))
        self.assertEqual(out.size, (240, 140))
        self.assertEqual(out.getpixel((2, 2)), (0, 0, 0))
        self.assertEqual(ss.final_size(200, 100, 10), (240, 140))

    def test_rotate_swaps_dimensions(self):
        out = ss.full_pipeline(self.img, 80, 120, mode="Stretch", rotate_cw=90)
        self.assertEqual(out.size, (80, 120))
        rgb, _ = ss.render_stage(self.img, rotate_cw=90)
        self.assertEqual(rgb.size, (80, 120))

    def test_crop_then_resize(self):
        out = ss.full_pipeline(self.img, 50, 50, mode="Stretch",
                               crop_frac=(0.25, 0.25, 0.75, 0.75))
        self.assertEqual(out.size, (50, 50))

    def test_compose_crop(self):
        composed = ss.compose_crop((0.5, 0.0, 1.0, 1.0), (0.0, 0.5, 1.0, 1.0))
        self.assertEqual(composed, (0.5, 0.5, 1.0, 1.0))

    def test_text_overlay_runs_and_preserves_size(self):
        out = ss.full_pipeline(self.img, 240, 160, mode="Stretch",
                               text="Hello", text_size_pct=10, text_color=(255, 255, 255),
                               text_position="Bottom center")
        self.assertEqual(out.size, (240, 160))
        self.assertNotEqual(out.getpixel((120, 145)), self.img.getpixel((60, 72)))

    def test_alpha_preserved_through_filter(self):
        img = Image.new("RGBA", (40, 40), (200, 50, 50, 128))
        out = ss.full_pipeline(img, 20, 20, mode="Stretch", filter_name="grayscale")
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.getpixel((5, 5))[3], 128)


class MiscTests(unittest.TestCase):
    def test_hex_helpers(self):
        self.assertEqual(ss.hex_to_rgb("#f5a623"), (245, 166, 35))
        self.assertEqual(ss.hex_to_rgb("f5a623"), (245, 166, 35))
        self.assertIsNone(ss.hex_to_rgb("nope"))
        self.assertEqual(ss.rgb_to_hex((245, 166, 35)), "#f5a623")

    def test_demo_image(self):
        img = ss.make_demo_image()
        self.assertEqual(img.size, (960, 640))
        self.assertEqual(img.mode, "RGB")

    def test_export_roundtrip_via_pipeline_save(self):
        img = sample_image()
        out = ss.full_pipeline(img, 60, 40, mode="Stretch", filter_name="threshold")
        with tempfile.TemporaryDirectory() as td:
            for name, fmt in (("a.png", "PNG"), ("b.jpg", "JPEG"), ("c.webp", "WEBP")):
                path = os.path.join(td, name)
                if fmt == "JPEG":
                    out.save(path, format=fmt, quality=90)
                else:
                    out.save(path, format=fmt)
                with Image.open(path) as reopened:
                    self.assertEqual(reopened.size, (60, 40))


class TargetSizeTests(unittest.TestCase):
    """The headline feature: fit aspect-locked output under a max byte size."""

    @classmethod
    def setUpClass(cls):
        # Deterministic noise photo: hard to compress, so size fitting is real work.
        import random
        rng = random.Random(42)
        cls.photo = Image.new("RGB", (320, 240))
        px = cls.photo.load()
        for y in range(240):
            for x in range(320):
                px[x, y] = (rng.randrange(256), rng.randrange(256), rng.randrange(256))

    def render(self, w, h):
        return self.photo.resize((w, h), Image.BILINEAR)

    def test_jpg_balanced_fits_and_keeps_aspect(self):
        target = 25_000
        w, h, q, n = ss.fit_to_target_bytes(self.render, 320, 240, "jpg", target, "balanced")
        self.assertLessEqual(n, target)
        self.assertAlmostEqual(h / w, 240 / 320, delta=0.01)
        self.assertLessEqual(w, 320)  # never upscales
        self.assertGreaterEqual(q, 35)
        # the reported byte count is honest: re-encoding the result matches
        actual = len(ss.encode_image_bytes(self.render(w, h), "jpg", q))
        self.assertEqual(actual, n)

    def test_png_fits_by_scaling_only(self):
        target = 60_000
        w, h, q, n = ss.fit_to_target_bytes(self.render, 320, 240, "png", target, "balanced")
        self.assertLessEqual(n, target)
        self.assertIsNone(q)
        self.assertLess(w, 320)

    def test_resolution_strategy_keeps_full_dims_when_quality_can_fit(self):
        target = 120_000
        w, h, q, n = ss.fit_to_target_bytes(self.render, 320, 240, "jpg", target, "resolution")
        self.assertEqual((w, h), (320, 240))
        self.assertLessEqual(n, target)

    def test_quality_strategy_keeps_base_quality(self):
        target = 20_000
        w, h, q, n = ss.fit_to_target_bytes(self.render, 320, 240, "jpg", target,
                                            "quality", base_quality=80)
        self.assertEqual(q, 80)
        self.assertLessEqual(n, target)
        self.assertLess(w, 320)

    def test_huge_target_keeps_original_size(self):
        w, h, q, n = ss.fit_to_target_bytes(self.render, 320, 240, "jpg", 10_000_000, "balanced")
        self.assertEqual((w, h), (320, 240))

    def test_encode_jpeg_flattens_alpha(self):
        img = Image.new("RGBA", (10, 10), (255, 0, 0, 128))
        data = ss.encode_image_bytes(img, "jpg", 90)
        self.assertTrue(data[:2] == b"\xff\xd8")  # JPEG magic


class ModernWidgetHelperTests(unittest.TestCase):
    def test_slider_value_from_frac(self):
        self.assertEqual(ss.slider_value_from_frac(0.5, 0, 255, integer=True), 128)
        self.assertEqual(ss.slider_value_from_frac(-1, 40, 100), 40.0)
        self.assertEqual(ss.slider_value_from_frac(2, 40, 100), 100.0)

    def test_sanitize_prefix_strips_separators(self):
        self.assertEqual(ss.sanitize_prefix("../evil/name"), "..-evil-name")
        self.assertEqual(ss.sanitize_prefix("small-"), "small-")
        self.assertEqual(ss.sanitize_prefix("a/b"), "a-b")
        self.assertEqual(ss.sanitize_prefix(""), "")

    def test_parse_drop_data(self):
        self.assertEqual(ss.parse_drop_data("{C:/My Photos/a.jpg} C:/b.png"),
                         ["C:/My Photos/a.jpg", "C:/b.png"])
        self.assertEqual(ss.parse_drop_data("C:/one.png"), ["C:/one.png"])
        self.assertEqual(ss.parse_drop_data(""), [])

    def test_rounded_fill_corners_transparent_center_opaque(self):
        img = ss._rounded_fill_image(40, 30, 10, (255, 0, 0, 255))
        self.assertEqual(img.size, (40, 30))
        self.assertLess(img.getpixel((0, 0))[3], 128)
        self.assertEqual(img.getpixel((20, 15))[3], 255)


if __name__ == "__main__":
    unittest.main(verbosity=2)
