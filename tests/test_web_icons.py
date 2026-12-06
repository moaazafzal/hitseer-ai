"""web/index.html and the app manifest name only icon files that exist, in the sizes they state (scripts/make_icons.py)."""
import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
PUBLIC = WEB / "public"


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path.name
    return struct.unpack(">II", data[16:24])


def test_page_head_names_existing_files():
    html = (WEB / "index.html").read_text()
    links = re.findall(r'<link rel="(icon|apple-touch-icon|manifest)" href="/([^"]+)"', html)
    assert {rel for rel, _ in links} == {"icon", "apple-touch-icon", "manifest"}
    for _, name in links:
        assert (PUBLIC / name).is_file(), name
    og = dict(re.findall(r'<meta property="og:image(:width|:height|)" content="([^"]+)"', html))
    assert og[""].startswith("https://")  # link previews need an absolute address
    assert png_size(PUBLIC / og[""].rsplit("/", 1)[1]) == (int(og[":width"]), int(og[":height"]))
    assert (PUBLIC / "og.png").stat().st_size < 300_000  # some messengers skip bigger pictures


def test_manifest_icons_have_the_stated_size():
    icons = json.loads((PUBLIC / "site.webmanifest").read_text())["icons"]
    assert {i.get("purpose", "any") for i in icons} == {"any", "maskable"}
    for i in icons:
        w, h = png_size(PUBLIC / i["src"].lstrip("/"))
        assert i["sizes"] == f"{w}x{h}", i["src"]


def test_svg_and_ico():
    for name in ("icon.svg", "favicon.svg"):
        assert ET.parse(PUBLIC / name).getroot().tag == "{http://www.w3.org/2000/svg}svg"
    ico = (PUBLIC / "favicon.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", ico[:6])
    assert (reserved, kind, count) == (0, 1, 3)
    sizes = []
    for n in range(count):
        size, offset = ico[6 + 16 * n], struct.unpack("<I", ico[6 + 16 * n + 12:6 + 16 * n + 16])[0]
        assert struct.unpack(">II", ico[offset + 16:offset + 24]) == (size, size)
        sizes.append(size)
    assert sizes == [16, 32, 48]
