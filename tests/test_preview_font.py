"""Preview labels must render in the browser, which has no system fonts."""
from pathlib import Path

from geocraft.processing import _preview_font


def test_bundled_preview_font_contains_german_glyphs():
    font = _preview_font(24)
    assert Path(font.path).name == "DejaVuSans-Latin.ttf"
    missing = bytes(font.getmask("\ufffd"))
    for character in "ÄÖÜäöüßẞ":
        glyph = bytes(font.getmask(character))
        assert glyph and glyph != missing, f"Missing German glyph: {character}"
