"""Generate the SnapScale app icon (Windows 11 / Fluent style).

Design: a gradient squircle tile (Fluent blue -> teal) with a bold white
photo card in the center (sun + mountains) framed by four resize corner
brackets pointing inward. Drawn at 2x and downscaled for smooth edges.
Outputs assets/snapscale.ico (16-256px) and assets/snapscale.png (256px).
"""
import os

from PIL import Image, ImageDraw

S = 512          # supersample canvas (final 256)
F = 2            # scale factor for all coordinates below (design space 256)


def pt(*vals):
    return [v * F for v in vals]


def gradient_tile(size=256):
    """Diagonal Fluent-style gradient, tile-sized (before squircle mask)."""
    top_left = (15, 108, 189)     # #0F6CBD
    mid = (43, 136, 216)          # #2B88D8
    bottom_right = (0, 183, 196)  # #00B7C3
    small = Image.new("RGB", (size, size))
    px = []
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size)
            if t < 0.5:
                a, b, u = top_left, mid, t * 2
            else:
                a, b, u = mid, bottom_right, (t - 0.5) * 2
            px.append(tuple(int(a[i] + (b[i] - a[i]) * u) for i in range(3)))
    small.putdata(px)
    return small.resize((S, S), Image.BICUBIC)


def build_icon():
    img = gradient_tile()
    # squircle mask (22% corner radius, small transparent margin)
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle(pt(12, 12, 244, 244), radius=54 * F, fill=255)
    img.putalpha(mask)

    overlay = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    # resize corner brackets (white, pointing inward) around the photo card
    white = (255, 255, 255, 255)
    lw = 9 * F
    arm, inset = 26 * F, 52 * F
    corners = [
        (inset, inset, 1, 1), (S - inset, inset, -1, 1),
        (inset, S - inset, 1, -1), (S - inset, S - inset, -1, -1),
    ]
    for cx, cy, sx, sy in corners:
        d.line([pt(cx // F, cy // F), pt(cx // F + sx * arm // F, cy // F)], fill=white, width=lw)
        d.line([pt(cx // F, cy // F), pt(cx // F, cy // F + sy * arm // F)], fill=white, width=lw)

    # photo card
    card = [72 * F, 84 * F, 184 * F, 172 * F]
    d.rounded_rectangle(card, radius=10 * F, fill=white)
    # sun
    d.ellipse(pt(146, 96, 166, 116), fill=(255, 185, 0, 255))
    # mountains (two overlapping triangles clipped to the card)
    card_mask = Image.new("L", (S, S), 0)
    cm = ImageDraw.Draw(card_mask)
    cm.rounded_rectangle(card, radius=10 * F, fill=255)
    scene = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scene)
    sd.polygon(pt(72, 172, 112, 126, 184, 172), fill=(15, 108, 189, 255))
    sd.polygon(pt(108, 172, 148, 138, 184, 172), fill=(17, 75, 138, 255))
    overlay.alpha_composite(Image.composite(scene, Image.new("RGBA", (S, S), (0, 0, 0, 0)), card_mask))

    # subtle top highlight on the tile
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    hd.rounded_rectangle(pt(14, 14, 242, 242), radius=52 * F, outline=(255, 255, 255, 70), width=2 * F)
    overlay.alpha_composite(hl)

    img.alpha_composite(overlay)
    return img.resize((256, 256), Image.LANCZOS)


def main():
    os.makedirs("assets", exist_ok=True)
    icon = build_icon()
    icon.save(os.path.join("assets", "snapscale.png"))
    icon.save(os.path.join("assets", "snapscale.ico"), format="ICO",
              sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (20, 20), (16, 16)])
    print("wrote assets/snapscale.ico and assets/snapscale.png")


if __name__ == "__main__":
    main()
