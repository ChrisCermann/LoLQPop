"""Render the PWA icons (same design as icon.svg) without extra dependencies.

Usage: python tools/make_icons.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "lolqpop" / "web" / "static" / "icons"
BG = (11, 15, 23)
RING = (200, 155, 60)
PLAY = (240, 198, 97)
SS = 4  # supersampling factor for anti-aliasing


def inside_triangle(x: float, y: float) -> bool:
    # triangle (206,170) (350,256) (206,342) in 512 units
    if x < 206:
        return False
    half = 86 * (350 - x) / 144
    return abs(y - 256) <= half


def color_at(x: float, y: float) -> tuple[int, int, int, int]:
    # rounded square background, radius 96
    r = 96
    cx = min(max(x, r), 512 - r)
    cy = min(max(y, r), 512 - r)
    if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
        return (0, 0, 0, 0)
    dist = ((x - 256) ** 2 + (y - 256) ** 2) ** 0.5
    if abs(dist - 170) <= 18:
        return (*RING, 255)
    if inside_triangle(x, y):
        return (*PLAY, 255)
    return (*BG, 255)


def render(size: int) -> bytes:
    rows = []
    scale = 512 / (size * SS)
    for py in range(size):
        row = bytearray([0])  # filter type 0
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(SS):
                for sx in range(SS):
                    c = color_at((px * SS + sx + 0.5) * scale, (py * SS + sy + 0.5) * scale)
                    a = c[3]
                    acc[0] += c[0] * a
                    acc[1] += c[1] * a
                    acc[2] += c[2] * a
                    acc[3] += a
            alpha = acc[3]
            if alpha:
                row += bytes((acc[0] // alpha, acc[1] // alpha, acc[2] // alpha, alpha // (SS * SS)))
            else:
                row += b"\0\0\0\0"
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def make_ico(images: dict[int, bytes]) -> bytes:
    """Windows .ico with embedded PNG images (supported since Vista)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    entries, data = b"", b""
    offset = 6 + 16 * len(images)
    for size, png in sorted(images.items()):
        dim = 0 if size >= 256 else size  # 0 means 256
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):
        (OUT / f"icon-{size}.png").write_bytes(render(size))
        print(f"icon-{size}.png")
    (OUT / "icon.ico").write_bytes(make_ico({s: render(s) for s in (16, 32, 48, 256)}))
    print("icon.ico")


if __name__ == "__main__":
    main()
