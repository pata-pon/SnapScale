# Credits & asset licenses

SnapScale's code is MIT-licensed (see `LICENSE`). The current flat-design UI
uses system fonts and flat Tk widgets, plus the Lucide icon set below. The
C++ edition vendors the stb single-header libraries (also below).

## Bundled third-party code

### tkinterdnd2 (Python GUI drag-and-drop)
- **Project:** https://github.com/Eliav2/tkinterdnd2 (v0.7.0, TkDnD extension
  bindings) — see the license shipped with the package. Bundled into the exe
  via `--collect-all tkinterdnd2`; optional at runtime for `python snapscale.py`.

### Lucide icons (Python GUI, `assets/icons/lucide/`)
- **Author:** Lucide Icons and Contributors — https://lucide.dev
- **License:** ISC (see `assets/icons/LICENSE-lucide.txt`). 19 icons used:
  folder-open, clipboard-paste, rotate-ccw, download, moon, sun, lock,
  lock-open, crop, x, check, chevron-down/up, ruler, file-down, pipette,
  minus, fullscreen (expand), shrink — rendered at 16px, in black for the light
  theme and white for dark/active states.

### stb libraries (C++ edition, `cpp/third_party/`)
- `stb_image.h`, `stb_image_write.h`, `stb_image_resize2.h` — by Sean Barrett
  and contributors (resize2 by Jeff Roberts & Jorge L. Rodriguez), released
  into the **public domain** (alternatively MIT). See the license notices at
  the top of each header. Sources: https://github.com/nothings/stb and
  https://github.com/nothings/stb_image_resize

Everything else (GUI, image pipeline, target-size engine in all three
languages, demo image generator, app icon) is original work in this repo.

---

## Optional pixel-art packs (evaluated, NOT used in the current UI)

SnapScale briefly had a pixel-art theme, then moved to flat design. The packs
below were downloaded from itch.io on 15 Dec 2026 via itch's own free
"No thanks, just take me to the downloads" flow and license-checked against
each pack's stated license. All are **CC0**, so you may copy, modify and
redistribute them in a free GitHub release with no credit required — credit
lines are included anyway for whoever restyles the app with them.

| Pack | Price | License | Contents |
|---|---|---|---|
| [Pixemith Free Pixel UI Pack](https://arslaneren-dev.itch.io/free-pixel-ui-pack) by ArslanEren-Dev | Free (NYOP) | CC0 1.0 | 869 elements, 8 themes (dark/wood/stone/parchment/royal/ice/forest/crimson): panels, buttons, sliders, tabs, inputs, dropdowns, 216 icons, cursors, bitmap fonts |
| [Hearthmark: Pixel RPG UI + 96 Item Icons](https://colefoster.itch.io/hearthmark-rpg-ui) by Cole Foster | Free (NYOP) | CC0 1.0 | Wood/stone/parchment 9-slice panels, 24 buttons, bars, slots, cursors, plus an original 5×7 pixel **TTF** font. No AI used. |
| [Generic Dark Pixel UI](https://flatus.itch.io/generic-dark-pixel-ui) by Flatus | Free (NYOP) | CC0 1.0 | Dark GUI + icon sheets, Godot theme, `.aseprite` sources, TinyPixie2 font (CC0) |
| [Ninja Adventure](https://pixel-boy.itch.io/ninja-adventure-asset-pack) by pixel-boy & AAA | Free (NYOP) | CC0 1.0 | 90 MB: characters, monsters, tilesets, items, UI elements, 2 CC0 fonts. License verified on page. |
| [Medieval Pixel UI](https://top-bit-studios.itch.io/free-medieval-pixel-ui) by Top Bit Studios | Free (NYOP) | CC0 1.0 | Sliceable containers, banners, sign, arrows, +/-/× icons. Author asks (optionally): "Credit me as: Top Bit Studios" |
| [Pixel UI Icons](https://verzatiledev.itch.io/pixel-ui-icons) by VerzatileDev | Free (NYOP) | CC0 1.0 | Icon sheets at 16/32/48/64px |

Suggested credit lines if you use them, e.g.:
> Pixel UI sprites: "Pixemith Free Pixel UI Pack" by ArslanEren-Dev, CC0 — https://arslaneren-dev.itch.io/free-pixel-ui-pack

### Checked but NOT plain-CC0-free (avoid bundling without care)

| Pack | Reason |
|---|---|
| *Badge & Bar* by arcadeuiforge (itch.io) | Free download, but custom license: "don't resell or re-upload the pack itself." Embedding derived sprites is probably fine; committing the pack files to GitHub would look like re-uploading it. |
| *Pixel UI Collection* by Mulato (itch.io) | Kits are CC0, but full packs cost $2.99 each; only a Lite sample is free. CC0 ≠ free to obtain. |
| *Mobile UI Kit: 1-Bit Four Tone Pixel GUI* by Francesco Correnti | CC0 but minimum price €1.99. |
