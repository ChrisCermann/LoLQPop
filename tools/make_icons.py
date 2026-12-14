"""Render the app icons: a gold Q on deep blue. Writes icon.svg, the PNGs and icon.ico.

Usage: python tools/make_icons.py

The shapes are defined once here (512 x 512 units) and used for the SVG and the
PNGs. index.html repeats the SVG paths for the start animation; after a change,
copy Q_BOWL and Q_TAIL from icon.svg.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "lolqpop" / "web" / "static" / "icons"
SS = 4  # supersampling factor for anti-aliasing

BG_DARK, BG_BLUE = (1, 10, 19), (9, 66, 92)
GOLD_TOP, GOLD_BOTTOM = (240, 230, 210), (158, 118, 48)
TEAL = (10, 200, 185)

# Bowl of the Q: outer and inner ellipse (cx, cy, rx, ry); the narrow inner one gives thick sides
OUTER = (256, 240, 158, 158)
INNER = (256, 240, 98, 126)
# Tail: a blade that starts inside the bowl and leaves it at the lower right
TAIL = [(236, 286), (308, 296), (424, 438), (376, 424), (330, 440)]
TAIL_GAP = 16  # dark gap between bowl and tail
RING = (256, 256, 222)  # thin teal circle around the letter
RING_WIDTH = 5


def ellipse_path(cx: int, cy: int, rx: int, ry: int) -> str:
    return f"M{cx - rx} {cy}a{rx} {ry} 0 1 0 {2 * rx} 0a{rx} {ry} 0 1 0 {-2 * rx} 0Z"


def svg() -> str:
    def rgb(c: tuple[int, int, int]) -> str:
        return "#%02x%02x%02x" % c

    tail = "M" + "L".join(f"{x} {y}" for x, y in TAIL) + "Z"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <radialGradient id="bg" cx="50%" cy="42%" r="62%"><stop offset="0" stop-color="{rgb(BG_BLUE)}"/><stop offset="1" stop-color="{rgb(BG_DARK)}"/></radialGradient>
    <linearGradient id="gold" gradientUnits="userSpaceOnUse" x1="0" y1="82" x2="0" y2="440"><stop offset="0" stop-color="{rgb(GOLD_TOP)}"/><stop offset="1" stop-color="{rgb(GOLD_BOTTOM)}"/></linearGradient>
    <mask id="gap"><rect width="512" height="512" fill="#fff"/><path d="{tail}" fill="#000" stroke="#000" stroke-width="{2 * TAIL_GAP}" stroke-linejoin="miter"/></mask>
  </defs>
  <rect width="512" height="512" rx="96" fill="url(#bg)"/>
  <circle cx="{RING[0]}" cy="{RING[1]}" r="{RING[2]}" fill="none" stroke="{rgb(TEAL)}" stroke-opacity=".55" stroke-width="{RING_WIDTH}"/>
  <path fill="url(#gold)" fill-rule="evenodd" mask="url(#gap)" d="{ellipse_path(*OUTER)}{ellipse_path(*INNER)}"/>
  <path fill="url(#gold)" d="{tail}"/>
</svg>
"""


def vertical_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int], y0: float, y1: float) -> Image.Image:
    column = Image.new("RGB", (1, size))
    for y in range(size):
        t = min(max((y - y0) / (y1 - y0), 0), 1)
        column.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return column.resize((size, size))


def render(size: int, rounded: bool = True, zoom: float = 1.0) -> Image.Image:
    """rounded=False: full square for systems that cut the shape themselves (iOS, maskable)."""
    n = size * SS
    k = n / 512

    def pt(x: float, y: float) -> tuple[float, float]:
        return (256 + (x - 256) * zoom) * k, (256 + (y - 256) * zoom) * k

    def oval(cx: float, cy: float, rx: float, ry: float) -> tuple[float, float, float, float]:
        return (*pt(cx - rx, cy - ry), *pt(cx + rx, cy + ry))

    glow = Image.radial_gradient("L").resize((int(n * 1.24), int(n * 1.24)))  # 0 in the middle, 255 at the edge
    left, top = (glow.width - n) // 2, int(glow.height / 2 - n * 0.42)
    glow = glow.crop((left, top, left + n, top + n)).point(lambda v: min(255, int(v * 1.42)))
    img = Image.composite(Image.new("RGB", (n, n), BG_DARK), Image.new("RGB", (n, n), BG_BLUE), glow)

    if size >= 48:  # invisible at tray size, only blurs the letter
        ring = Image.new("L", (n, n), 0)
        cx, cy, r = RING
        ImageDraw.Draw(ring).ellipse(oval(cx, cy, r, r), outline=140, width=max(1, round(RING_WIDTH * k * zoom)))
        img.paste(TEAL, mask=ring)

    tail_pts = [pt(x, y) for x, y in TAIL]
    tail = Image.new("L", (n, n), 0)
    ImageDraw.Draw(tail).polygon(tail_pts, fill=255)
    gap = Image.new("L", (n, n), 0)
    draw = ImageDraw.Draw(gap)
    draw.polygon(tail_pts, fill=255)
    draw.line([*tail_pts, tail_pts[0], tail_pts[1]], fill=255, width=round(2 * TAIL_GAP * k * zoom), joint="curve")

    bowl = Image.new("L", (n, n), 0)
    draw = ImageDraw.Draw(bowl)
    draw.ellipse(oval(*OUTER), fill=255)
    draw.ellipse(oval(*INNER), fill=0)
    letter = ImageChops.lighter(ImageChops.subtract(bowl, gap), tail)

    shadow = letter.filter(ImageFilter.GaussianBlur(10 * k)).point(lambda v: int(v * 0.55))
    img.paste(BG_DARK, mask=shadow)
    gold = vertical_gradient(n, GOLD_TOP, GOLD_BOTTOM, pt(0, 82)[1], pt(0, 440)[1])
    img.paste(gold, mask=letter)

    img = img.convert("RGBA")
    if rounded:
        shape = Image.new("L", (n, n), 0)
        ImageDraw.Draw(shape).rounded_rectangle((0, 0, n - 1, n - 1), radius=96 * k, fill=255)
        img.putalpha(shape)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "icon.svg").write_text(svg(), encoding="utf-8", newline="\n")
    render(180, rounded=False).convert("RGB").save(OUT / "icon-180.png")  # iOS home screen
    render(192).save(OUT / "icon-192.png")
    render(512).save(OUT / "icon-512.png")
    render(512, rounded=False, zoom=0.82).convert("RGB").save(OUT / "icon-maskable-512.png")  # Android
    sizes = (16, 32, 48, 256)
    images = [render(s, zoom=1.14 if s < 48 else 1.0) for s in sizes]
    images[-1].save(OUT / "icon.ico", sizes=[(s, s) for s in sizes], append_images=images[:-1])
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
