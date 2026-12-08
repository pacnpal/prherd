#!/usr/bin/env python3
"""Developer tool: render the logo SVGs in assets/ to transparent PNGs.

  python3 scripts/render-logo.py [path/to/chrome]

Uses headless Chrome or Chromium (found on PATH, or $CHROME): it draws the SVGs' gradients
and shadows exactly, which simpler converters don't.

  assets/prherd.png           1024², the app icon: macOS grid, padding and soft shadow
  assets/prherd-mark.png      1024², the tile alone, edge to edge: Windows .ico, avatars, README
  assets/social-preview.png   1280x640, the mark centered: GitHub's social preview
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
PAGE = ("<!doctype html><style>html,body{{margin:0;background:transparent}}"
        "body{{width:{w}px;height:{h}px;display:grid;place-items:center}}</style>"
        '<img src="{svg}" width="{size}" height="{size}">')
SHOTS = (("prherd.svg", "prherd.png", 1024, 1024, 1024),
         ("prherd-mark.svg", "prherd-mark.png", 1024, 1024, 1024),
         ("prherd-mark.svg", "social-preview.png", 1280, 640, 400))


def chrome():
    found = sys.argv[1:2] or [os.environ.get("CHROME")] + [shutil.which(name) for name in (
        "chromium", "chromium-browser", "google-chrome", "google-chrome-stable")]
    path = next((p for p in found if p), None)
    if not path:
        sys.exit("no Chrome or Chromium found: pass its path, or set $CHROME")
    return path


def main():
    browser = chrome()
    with tempfile.TemporaryDirectory() as work:
        for svg, png, w, h, size in SHOTS:
            page = pathlib.Path(work, "page.html")
            page.write_text(PAGE.format(w=w, h=h, size=size, svg=(ASSETS / svg).as_uri()))
            subprocess.run([browser, "--headless", "--no-sandbox", "--hide-scrollbars",
                            "--default-background-color=00000000", f"--window-size={w},{h}",
                            f"--user-data-dir={work}/profile", f"--screenshot={ASSETS / png}", page.as_uri()],
                           check=True, capture_output=True)
            print(f"wrote assets/{png} ({w}x{h})")


if __name__ == "__main__":
    main()
