"""Share card renderer (design doc, section 13). Portrait PNG for WhatsApp.

Receives already-computed figures and a language, and chooses the wording
from i18n. Urdu is shaped with arabic-reshaper and ordered with python-bidi.
Put a Nastaliq font at static/fonts/NotoNastaliqUrdu-Regular.ttf and a Latin
font at static/fonts/Latin-Regular.ttf / Latin-Bold.ttf (see README); system
fonts are used as a fallback.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from i18n import t

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except ImportError:  # card still works for en / roman_ur
    arabic_reshaper = None
    get_display = None

FONT_DIR = Path(__file__).parent / "static" / "fonts"
W, H = 1080, 1350

PALETTE = {
    "bg": "#F4F6F3", "ink": "#16212B", "muted": "#5B6770", "panel": "#14191F",
    "panel_text": "#F4F6F3",
}
STATUS = {  # band colour, text colour on the band
    "safe": ("#1E8E5A", "#FFFFFF"),
    "warning": ("#F2B705", "#16212B"),
    "danger": ("#C73A2F", "#FFFFFF"),
    "over": ("#6E1B2A", "#FFFFFF"),
    None: ("#5B6770", "#FFFFFF"),
}

_LATIN = {
    "regular": [FONT_DIR / "Latin-Regular.ttf", "DejaVuSans.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"],
    "bold": [FONT_DIR / "Latin-Bold.ttf", "DejaVuSans-Bold.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"],
}
_URDU = [FONT_DIR / "NotoNastaliqUrdu-Regular.ttf",
         "/usr/share/fonts/truetype/noto/NotoNastaliqUrdu-Regular.ttf",
         "DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def _font(lang: str, weight: str, size: int) -> ImageFont.FreeTypeFont:
    candidates = _URDU if lang == "ur" else _LATIN[weight]
    for c in candidates:
        try:
            return ImageFont.truetype(str(c), size)
        except OSError:
            continue
    return ImageFont.load_default()


from PIL import features as _features

RAQM = _features.check("raqm")


def _shape(lang: str, text: str) -> str:
    """With Raqm, Pillow shapes Urdu itself (needed for Nastaliq joining and
    bidi), so the text is passed through untouched. Without Raqm we fall back
    to arabic-reshaper + python-bidi (design doc, section 7)."""
    if lang == "ur" and not RAQM and arabic_reshaper and get_display:
        return get_display(arabic_reshaper.reshape(text))
    return text


def _kw(lang: str) -> dict:
    return {"language": "ur"} if (lang == "ur" and RAQM) else {}


def _center(draw, y, text, font, fill, max_w=W - 160, lang="en"):
    """Draw centred text, shrinking the font a little if it is too wide."""
    kw = _kw(lang)
    box = draw.textbbox((0, 0), text, font=font, **kw)
    w = box[2] - box[0]
    if w > max_w and hasattr(font, "path"):
        size = max(int(font.size * max_w / w), 18)
        font = ImageFont.truetype(font.path, size)
        box = draw.textbbox((0, 0), text, font=font, **kw)
        w = box[2] - box[0]
    draw.text(((W - w) / 2 - box[0], y - box[1]), text, font=font, fill=fill, **kw)
    return box[3] - box[1]


def _icon(draw, kind, cx, cy, r, colour):
    """Status icon, so status never relies on colour alone (NFR-3)."""
    if kind == "safe":      # check mark
        draw.line([(cx - r, cy), (cx - r * .3, cy + r * .7), (cx + r, cy - r * .7)],
                  fill=colour, width=max(r // 3, 6), joint="curve")
    elif kind == "over":    # cross
        draw.line([(cx - r, cy - r), (cx + r, cy + r)], fill=colour, width=max(r // 3, 6))
        draw.line([(cx - r, cy + r), (cx + r, cy - r)], fill=colour, width=max(r // 3, 6))
    else:                   # warning / danger: triangle with a mark
        draw.polygon([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)], outline=colour,
                     width=max(r // 4, 5))
        draw.line([(cx, cy - r * .35), (cx, cy + r * .3)], fill=colour, width=max(r // 4, 5))
        draw.ellipse([cx - 4, cy + r * .55, cx + 4, cy + r * .55 + 8], fill=colour)


def render_card(data: dict, lang: str = "en") -> bytes:
    """data keys: date (str), limit, used, forecast, allowance, units_over,
    final, status. Returns PNG bytes."""
    img = Image.new("RGB", (W, H), PALETTE["bg"])
    d = ImageDraw.Draw(img)
    status = data.get("status")
    band, band_text = STATUS.get(status, STATUS[None])

    def T(key, **kw):
        return _shape(lang, t(lang, key, **kw))

    # title and date
    _center(d, 90, T("share.title"), _font(lang, "bold", 60), PALETTE["ink"], lang=lang)
    _center(d, 225, str(data.get("date", "")), _font("en", "regular", 40), PALETTE["muted"])

    # hero panel: the figure that matters most, odometer style
    d.rounded_rectangle([80, 300, W - 80, 740], radius=28, fill=PALETTE["panel"])
    if data.get("allowance") is not None:
        big, cap = f"{data['allowance']:.1f}", T("main.allowance")
    elif data.get("units_over") is not None:
        big, cap = f"{data['units_over']:g}", T("share.units_over")
    else:
        big, cap = f"{data.get('used', 0):g}", T("share.units_used")
    _center(d, 350, big, _font("en", "bold", 260), PALETTE["panel_text"], max_w=W - 260)
    _center(d, 650, cap, _font(lang, "regular", 48), PALETTE["panel_text"], lang=lang)

    # three supporting figures
    cols = [("share.used", f"{data.get('used', 0):g}"),
            ("share.limit", f"{data.get('limit', 0):g}"),
            ("share.forecast", "-" if data.get("forecast") is None else f"{data['forecast']:g}")]
    col_w = (W - 160) // 3
    for i, (key, val) in enumerate(cols):
        cx = 80 + col_w * i + col_w // 2
        for txt, font, y, fill, kw in (
            (T(key), _font(lang, "regular", 38), 800, PALETTE["muted"], _kw(lang)),
            (val, _font("en", "bold", 84), 870, PALETTE["ink"], {}),
        ):
            box = d.textbbox((0, 0), txt, font=font, **kw)
            d.text((cx - (box[2] - box[0]) / 2 - box[0], y - box[1]), txt, font=font,
                   fill=fill, **kw)

    # status band: colour + icon + text label
    d.rectangle([0, 1040, W, 1190], fill=band)
    if status:
        label = T(f"status.{status}")
        font = _font(lang, "bold", 72)
        box = d.textbbox((0, 0), label, font=font, **_kw(lang))
        lw = box[2] - box[0]
        total = lw + 110
        x0 = (W - total) / 2
        _icon(d, status, x0 + 35, 1115, 35, band_text)
        d.text((x0 + 110 - box[0], 1115 - (box[3] - box[1]) / 2 - box[1]), label,
               font=font, fill=band_text, **_kw(lang))

    # footer
    _center(d, 1240, T("disclaimer"), _font(lang, "regular", 36), PALETTE["muted"], lang=lang)

    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
