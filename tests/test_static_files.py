import re

from lolqpop.web import app as web_app

STATIC = web_app.STATIC_DIR


def test_every_referenced_static_file_exists():
    sources = [STATIC / "index.html", STATIC / "app.js", STATIC / "sw.js", STATIC.parent / "app.py"]
    refs = {ref for path in sources for ref in re.findall(r'"/static/([\w./-]+\.\w+)"', path.read_text(encoding="utf-8"))}
    assert {"fx.js", "icons/icon-180.png", "icons/icon-maskable-512.png"} <= refs
    assert [ref for ref in sorted(refs) if not (STATIC / ref).is_file()] == []


def test_start_animation_uses_the_icon_shapes():
    """index.html repeats the paths of icon.svg (see tools/make_icons.py)."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for path in re.findall(r' d="([^"]+)"', (STATIC / "icons" / "icon.svg").read_text(encoding="utf-8")):
        assert f'd="{path}"' in html
