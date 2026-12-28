"""Combine the popup screenshots of a headless run into one image for review.

Uses the system Python (needs GdkPixbuf from python3-gi):
    /usr/bin/python3 tests/gnome/contact_sheet.py OUT_DIR
Writes OUT_DIR/styles-sheet.png.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

out = Path(sys.argv[1])
crops = []
for block in (out / "layouts.txt").read_text().split("== ")[1:]:
    lines = block.splitlines()
    name = lines[0]
    x, y, w, h = map(int, re.search(r"alloc=(-?\d+),(-?\d+) (\d+)x(\d+)", lines[1]).groups())
    src = GdkPixbuf.Pixbuf.new_from_file(str(out / f"{name}.png"))
    pad = 24
    x0, y0 = max(0, x - pad), max(0, y - pad)
    w0 = min(src.get_width() - x0, w + 2 * pad)
    h0 = min(src.get_height() - y0, h + 2 * pad)
    crops.append(src.new_subpixbuf(x0, y0, w0, h0))

rows = [crops[i:i + 2] for i in range(0, len(crops), 2)]
width = max(c.get_width() for c in crops) * 2 + 30
height = sum(max(c.get_height() for c in r) for r in rows) + 10 * len(rows)
sheet = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, width, height)
sheet.fill(0x2B2B30FF)
top = 0
for r in rows:
    left = 0
    for c in r:
        c.copy_area(0, 0, c.get_width(), c.get_height(), sheet, left, top)
        left += c.get_width() + 30
    top += max(c.get_height() for c in r) + 10
sheet.savev(str(out / "styles-sheet.png"), "png", [], [])
print(out / "styles-sheet.png")
