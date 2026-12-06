"""Draw the HitSeer AI icon and the share picture, and write every file the web app needs into web/public.

    .venv/bin/python scripts/make_icons.py            # SVGs, PNGs, favicon.ico, og.png
    .venv/bin/python scripts/make_icons.py --sheet F  # also a contact sheet (PNG) with every size on light and dark

The mark: an eye that sees hits coming. Its eyelashes are four rising chart bars, its pupil is a spark. The design was
chosen from ChatGPT concept sheets (2026-12-06) and redrawn here as exact geometry, so it stays sharp at every size:
the lids are two equal circular arcs, the bars have one width and one gap, their feet follow the upper lid, and the
spark is four circular arcs.

Two drawings: LARGE (icon.svg, soft gradients) from about 40 px up, SMALL (favicon.svg, flat, bolder, bars on whole
pixels at 16 and 32 px) for browser tabs and the page header, where thin gaps would blur.

The share picture (og.png: link previews, top of the README) is a rising chart built from game tiles with one amber hit
on top. Its pictograms are web/art/pictograms.png, a ChatGPT sheet of 24 generic symbols. Its text uses Avenir Next,
which comes with macOS, so run this on a Mac.
"""
from __future__ import annotations

import argparse
import base64
import math
import struct
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "web" / "public"
PICTOGRAMS = ROOT / "web" / "art" / "pictograms.png"


@dataclass(frozen=True)
class Mark:
    """All lengths in units of `size` (the side of the square tile)."""
    size: float
    half_w: float        # eye: centre to corner
    half_h: float        # eye: centre to lid
    eye_y: float         # height of the eye's centre line
    iris: float
    spark: float         # spark: centre to tip
    waist: float         # spark: its sides are circular arcs through (waist, waist) x spark; 0.5 = a diamond
    bar_w: float
    bar_gap: float
    bar_r: float         # corner radius of the bars' tops
    lid_gap: float       # gap between the upper lid and the bars' feet
    tops: tuple[float, float, float, float]
    bars_x: float        # centre of the bars; SMALL shifts it half a pixel so that bars sit on whole pixels at 16 px
    radius: float        # corner radius of the tile


LARGE = Mark(size=1024, half_w=378, half_h=216, eye_y=655, iris=172, spark=136, waist=0.355, bar_w=126, bar_gap=28,
             bar_r=33, lid_gap=30, tops=(300, 249, 194, 135), bars_x=512, radius=230)
SMALL = Mark(size=32, half_w=14, half_h=7.5, eye_y=21, iris=5.4, spark=4.8, waist=0.42, bar_w=4, bar_gap=2,
             bar_r=1, lid_gap=1.4, tops=(10, 8, 5, 2), bars_x=15, radius=7)

NAVY_TOP, NAVY_BOTTOM, NAVY_IRIS = "#112d7d", "#040c3b", "#030d30"
BLUE_TOP, BLUE_BOTTOM = "#4fadff", "#0f76f3"
AMBER_TOP, AMBER_BOTTOM = "#ffd23c", "#ff860a"
ICE = "#f2f7ff"


def n(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def spark_path(cx: float, cy: float, length: float, waist: float) -> str:
    sag = (0.5 - waist) * math.sqrt(2)                         # how far each side curves in from the line tip to tip
    arc = n((0.5 + sag ** 2) / (2 * sag) * length)
    return f"M{n(cx)} {n(cy - length)}" + "".join(
        f"A{arc} {arc} 0 0 0 {n(cx + x * length)} {n(cy + y * length)}" for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1))) + "Z"


def shapes(m: Mark) -> dict[str, str]:
    """SVG path data of the eye, the spark and the four bars."""
    cx = m.size / 2
    r = (m.half_w ** 2 + m.half_h ** 2) / (2 * m.half_h)       # circle through both corners and the top of the lid
    lid_cy = m.eye_y - m.half_h + r                            # centre of the upper lid's circle
    foot_r = r + m.lid_gap
    eye = (f"M{n(cx - m.half_w)} {n(m.eye_y)}A{n(r)} {n(r)} 0 0 1 {n(cx + m.half_w)} {n(m.eye_y)}"
           f"A{n(r)} {n(r)} 0 0 1 {n(cx - m.half_w)} {n(m.eye_y)}Z")

    def foot(x: float) -> float:
        return lid_cy - math.sqrt(foot_r ** 2 - (x - cx) ** 2)

    bars, c = [], m.bar_r
    left = m.bars_x - (4 * m.bar_w + 3 * m.bar_gap) / 2
    for i, top in enumerate(m.tops):
        x0 = left + i * (m.bar_w + m.bar_gap)
        x1 = x0 + m.bar_w
        bars.append(f"M{n(x0)} {n(foot(x0))}V{n(top + c)}A{n(c)} {n(c)} 0 0 1 {n(x0 + c)} {n(top)}H{n(x1 - c)}"
                    f"A{n(c)} {n(c)} 0 0 1 {n(x1)} {n(top + c)}V{n(foot(x1))}A{n(foot_r)} {n(foot_r)} 0 0 0 {n(x0)} {n(foot(x0))}Z")
    return {"eye": eye, "spark": spark_path(cx, m.eye_y, m.spark, m.waist), "bars": "".join(bars)}


def svg(m: Mark, *, tile: str = "round", scale: float = 1.0, flat: bool = False) -> str:
    """tile: "round" (rounded corners) or "full" (square, for systems that cut the corners themselves)."""
    p, s, c = shapes(m), m.size, m.size / 2
    if flat:
        defs, bg, bar, spark = "", "#11297a", "#4ba2ff", "#ffb31f"
    else:
        def grad(key: str, y0: float, y1: float, top: str, bottom: str) -> str:
            return (f'<linearGradient id="{key}" x1="0" y1="{n(y0)}" x2="0" y2="{n(y1)}" gradientUnits="userSpaceOnUse">'
                    f'<stop stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient>')
        defs = ("<defs>" + grad("t", 0, s, NAVY_TOP, NAVY_BOTTOM)
                + grad("b", m.tops[3], m.eye_y - m.half_h + m.bar_w / 2, BLUE_TOP, BLUE_BOTTOM)
                + grad("s", m.eye_y - m.spark, m.eye_y + m.spark, AMBER_TOP, AMBER_BOTTOM) + "</defs>")
        bg, bar, spark = "url(#t)", "url(#b)", "url(#s)"
    corner = f' rx="{n(m.radius)}"' if tile == "round" else ""
    zoom = "" if scale == 1 else f' transform="translate({n(c)} {n(c)}) scale({n(scale)}) translate({n(-c)} {n(-c)})"'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n(s)} {n(s)}">{defs}'
            f'<rect width="{n(s)}" height="{n(s)}"{corner} fill="{bg}"/><g{zoom}>'
            f'<path fill="{bar}" d="{p["bars"]}"/><path fill="{ICE}" d="{p["eye"]}"/>'
            f'<circle cx="{n(c)}" cy="{n(m.eye_y)}" r="{n(m.iris)}" fill="{NAVY_IRIS}"/>'
            f'<path fill="{spark}" stroke="{spark}" stroke-width="{n(s * 0.006)}" stroke-linejoin="round" d="{p["spark"]}"/>'
            f'</g></svg>\n')


# ------------------------------------------------------------------------------------------- share picture
# Symbol: its box on the sheet (left, top, right, bottom).
SYMBOLS = {
    "gem": (87, 115, 256, 249), "sword": (335, 101, 488, 257), "shield": (575, 98, 727, 261), "car": (796, 129, 987, 229),
    "football": (1054, 103, 1213, 260), "castle": (1311, 104, 1448, 252), "heart": (91, 345, 253, 480),
    "rocket": (341, 330, 490, 492), "crown": (563, 339, 742, 483), "card": (819, 325, 962, 495), "dice": (1057, 323, 1210, 492),
    "puzzle": (1309, 324, 1471, 486), "key": (101, 557, 249, 713), "bolt": (354, 549, 473, 717), "potion": (585, 552, 715, 722),
    "chest": (801, 572, 980, 709), "coin": (1052, 555, 1216, 721), "cupcake": (1301, 558, 1456, 718), "paw": (84, 794, 255, 941),
    "trophy": (326, 790, 496, 939), "target": (569, 784, 731, 948), "balloon": (829, 779, 948, 948), "fish": (1036, 814, 1225, 918),
    "controller": (1278, 805, 1479, 937),
}
# Columns of the chart, each from the bottom up; the amber tile comes on top of the last one.
COLUMNS = [["paw"], ["football", "gem"], ["cupcake", "sword", "key"], ["car", "puzzle", "shield", "heart"],
           ["fish", "dice", "bolt", "castle", "potion"], ["balloon", "chest", "card", "crown", "rocket", "trophy"]]


def mix(a: str, b: str, t: float) -> str:
    pa, pb = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb))


def share_page() -> str:
    """A 1200 x 630 page: name and one line on the left, the chart of game tiles on the right."""
    tile, gap, right, bottom = 68, 9, 64, 52
    unit = tile * 0.60 / 165                                   # one scale for all symbols: the sheet is optically even
    data = base64.b64encode(PICTOGRAMS.read_bytes()).decode()
    cells = []
    for c, column in enumerate(COLUMNS):
        x = 1200 - right - (len(COLUMNS) - c) * tile - (len(COLUMNS) - 1 - c) * gap
        for r, name in enumerate(column):
            y = 630 - bottom - (r + 1) * tile - r * gap
            t = min(1.0, 0.10 * c + 0.085 * r)                 # brighter towards the top right, where the hit is
            x0, y0, x1, y1 = SYMBOLS[name]
            w, h = (x1 - x0) * unit, (y1 - y0) * unit
            cells.append(
                f'<b style="left:{x}px;top:{y}px;background:linear-gradient({mix("#17398f", BLUE_TOP, t)},{mix("#122e7a", BLUE_BOTTOM, t)})">'
                f'<i style="left:{n((tile - w) / 2)}px;top:{n((tile - h) / 2)}px;width:{n(w)}px;height:{n(h)}px;opacity:{n(0.55 + 0.45 * t)};'
                f'-webkit-mask-position:{n(-x0 * unit)}px {n(-y0 * unit)}px"></i></b>')
    top = 630 - bottom - (len(COLUMNS[-1]) + 1) * tile - len(COLUMNS[-1]) * gap
    cells.append(f'<b style="left:{1200 - right - tile}px;top:{top}px;background:linear-gradient({AMBER_TOP},{AMBER_BOTTOM})">'
                 f'<svg viewBox="0 0 100 100"><path fill="{NAVY_IRIS}" d="{spark_path(50, 50, 35, 0.355)}"/></svg></b>')
    return f"""<!doctype html><meta charset="utf-8"><style>
*{{margin:0;box-sizing:border-box}}
body{{width:1200px;height:630px;overflow:hidden;position:relative;background:linear-gradient({NAVY_TOP},{NAVY_BOTTOM});
 font-family:"Avenir Next";color:{ICE}}}
b{{position:absolute;width:{tile}px;height:{tile}px;border-radius:{tile * 0.25:.0f}px}}
b svg{{display:block;width:100%;height:100%}}
i{{position:absolute;background:{ICE};-webkit-mask-image:url(data:image/png;base64,{data});mask-mode:luminance;
 -webkit-mask-size:{n(1536 * unit)}px {n(1024 * unit)}px;-webkit-mask-repeat:no-repeat}}
main{{position:absolute;left:64px;top:0;height:630px;width:600px;display:flex;flex-direction:column;justify-content:center}}
main>svg{{width:116px;height:116px;border-radius:26px;box-shadow:0 0 0 1.5px rgba(255,255,255,.14)}}
h1{{font-size:88px;line-height:1;font-weight:700;letter-spacing:-.005em;margin-top:34px}}
p{{font-size:37px;line-height:1.25;font-weight:600;color:#cfe0ff;margin-top:20px}}
small{{display:block;font-size:23px;line-height:1.4;font-weight:500;color:#8fb2f2;margin-top:18px}}
</style><body>{"".join(cells)}<main>{svg(LARGE)}<h1>Hi<span style="letter-spacing:.025em">t</span>Seer AI</h1><p>See the next hit game coming.</p>
<small>Market data from the App Store, Google Play and Steam</small></main>"""


# ---------------------------------------------------------------------------------------------------- files
def ico(pngs: dict[int, bytes]) -> bytes:
    """A .ico file with PNG entries (for browsers without SVG icons)."""
    head, body, offset = struct.pack("<HHH", 0, 1, len(pngs)), b"", 6 + 16 * len(pngs)
    for px, data in sorted(pngs.items()):
        head += struct.pack("<BBBBHHII", px % 256, px % 256, 0, 0, 1, 32, len(data), offset + len(body))
        body += data
    return head + body


# Draw eight times too large and halve three times: smoother edges than drawing at the final size.
RASTER = """async ([source, px]) => {
  const img = new Image(); img.src = 'data:image/svg+xml;base64,' + btoa(source); await img.decode();
  let canvas = null;
  for (let s = px * 8; s >= px; s /= 2) {
    const next = new OffscreenCanvas(s, s), g = next.getContext('2d');
    g.imageSmoothingQuality = 'high'; g.drawImage(canvas || img, 0, 0, s, s); canvas = next;
  }
  const bytes = new Uint8Array(await (await canvas.convertToBlob({type: 'image/png'})).arrayBuffer());
  let text = ''; for (const b of bytes) text += String.fromCharCode(b);
  return btoa(text);
}"""


def main() -> None:
    from playwright.sync_api import sync_playwright

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sheet", help="also write a contact sheet to this PNG file")
    args = ap.parse_args()
    PUBLIC.mkdir(parents=True, exist_ok=True)
    large, small = svg(LARGE), svg(SMALL, flat=True)
    (PUBLIC / "icon.svg").write_text(large)
    (PUBLIC / "favicon.svg").write_text(small)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        canvas = browser.new_page()

        def png(source: str, px: int) -> bytes:
            sized = source.replace("<svg ", f'<svg width="{px * 8}" height="{px * 8}" ', 1)
            return base64.b64decode(canvas.evaluate(RASTER, [sized, px]))

        (PUBLIC / "favicon.ico").write_bytes(ico({px: png(small, px) for px in (16, 32, 48)}))
        # iOS and Android cut the corners themselves. Android may keep only a circle of 80% of the width ("maskable").
        (PUBLIC / "apple-touch-icon.png").write_bytes(png(svg(LARGE, tile="full"), 180))
        (PUBLIC / "icon-192.png").write_bytes(png(large, 192))
        (PUBLIC / "icon-512.png").write_bytes(png(large, 512))
        (PUBLIC / "icon-maskable-512.png").write_bytes(png(svg(LARGE, tile="full", scale=0.86), 512))
        page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=2)
        page.set_content(share_page())
        page.screenshot(path=PUBLIC / "og.png")
        if args.sheet:
            def img(source: str, px: int) -> str:
                return f'<img width={px} height={px} src="data:image/svg+xml;base64,{base64.b64encode(source.encode()).decode()}">'
            rows = "".join(
                f'<div style="background:{bg};padding:24px;display:flex;gap:24px;align-items:center">'
                + "".join(img(small, px) for px in (16, 20, 24, 28, 32)) + "".join(img(large, px) for px in (48, 64, 96, 180, 320))
                + "</div>" for bg in ("#ffffff", "#191919", "#dfe3ea"))
            page = browser.new_page(viewport={"width": 1120, "height": 1104}, device_scale_factor=2)
            page.set_content(f"<style>*{{margin:0}}</style>{rows}")
            page.screenshot(path=args.sheet)
        browser.close()
    for f in sorted(PUBLIC.iterdir()):
        print(f"{f.relative_to(ROOT)!s:36} {f.stat().st_size:>8,} bytes")


if __name__ == "__main__":
    main()
