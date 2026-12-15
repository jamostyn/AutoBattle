"""Generate the app icons (no third-party libraries needed).

Writes the app icon (the one drawn in code by autobattle/gui/app_identity.py, no game art) as:
    assets/app.ico   Windows (exe, shortcuts, window icon)
    assets/app.png   window icon on macOS / Linux
    assets/app.icns  macOS .app bundle
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def render_png(size: int) -> bytes:
    """The app's icon at one size: the same drawing the windows use (autobattle/gui/app_identity.py)."""
    from autobattle.gui.app_identity import icon_png
    return icon_png(size)


def write_ico(folder: Path) -> Path:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [render_png(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s, img in zip(sizes, images):
        dim = 0 if s == 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    out = folder / "app.ico"
    out.write_bytes(header + entries + b"".join(images))
    return out


def write_icns(folder: Path) -> Path:
    """macOS icon: an 'icns' container holding PNGs at the standard sizes."""
    kinds = [(b"ic11", 32), (b"ic12", 64), (b"ic07", 128), (b"ic13", 256),
             (b"ic08", 256), (b"ic14", 512), (b"ic09", 512)]
    cache: dict[int, bytes] = {}
    body = b""
    for tag, size in kinds:
        png = cache.setdefault(size, render_png(size))
        body += tag + struct.pack(">I", len(png) + 8) + png
    out = folder / "app.icns"
    out.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)
    return out


def main() -> None:
    folder = Path(__file__).resolve().parent.parent / "assets"
    folder.mkdir(exist_ok=True)
    print(f"Wrote {write_ico(folder)}")               # Windows
    png = folder / "app.png"                          # window icon on macOS/Linux
    png.write_bytes(render_png(256))
    print(f"Wrote {png}")
    print(f"Wrote {write_icns(folder)}")              # macOS app bundle


if __name__ == "__main__":
    main()
