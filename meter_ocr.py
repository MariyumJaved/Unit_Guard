from __future__ import annotations

import base64
import io
import json
import os
import re

import requests
from PIL import Image, ImageOps

MODEL = os.getenv("METER_OCR_MODEL", "gemini-2.5-flash")
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_BYTES = 8 * 1024 * 1024
MAX_SIDE = 1600

PROMPT = """This is a photo of an electricity meter (digital LCD or analog dials).
Read the TOTAL cumulative energy in kWh (units), the number that only goes up.
Rules:
- Digital meters cycle through screens: meter serial number, Total kWh, previous/current month MDI, instantaneous kW. Decide which screen is showing.
- If the display shows a serial number (it often matches the Sr. No. printed on the label), an MDI or a kW value, set screen to "serial_or_other" and reading to null.
- If a final digit is on a red/different background, it is the decimal part: include it after a point.
- For analog dials, read each dial left to right; if a pointer sits between two digits, take the lower digit.
- Never guess. If digits are blurry or cut off, set reading to null.
Reply with ONLY JSON, no other text:
{"is_meter": true|false, "screen": "total_kwh"|"serial_or_other"|"analog",
 "reading": number|null, "confidence": "high"|"medium"|"low",
 "meter_type": "digital"|"analog"|"unknown"}"""


def _prepare(raw: bytes) -> bytes:
    """Fix phone rotation, shrink, re-encode as JPEG (also drops EXIF/GPS)."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue()


def read_meter(raw: bytes) -> dict:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return {"reading": None, "code": "OCR_UNAVAILABLE"}
    try:
        jpeg = _prepare(raw)
    except Exception:
        return {"reading": None, "code": "BAD_IMAGE"}

    body = {
        "contents": [{"parts": [
            {"text": PROMPT},
            {"inline_data": {"mime_type": "image/jpeg",
                             "data": base64.b64encode(jpeg).decode()}},
        ]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    try:
        resp = requests.post(API_URL.format(model=MODEL), json=body, timeout=30,
                             headers={"x-goog-api-key": key})
        resp.raise_for_status()                      # a 429 (rate limit) lands in except
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
        print("GEMINI RAW:", text, flush=True)
    except Exception:
        return {"reading": None, "code": "OCR_UNAVAILABLE"}

    if not data.get("is_meter"):
        return {"reading": None, "code": "NOT_A_METER"}
    if data.get("screen") == "serial_or_other":
        return {"reading": None, "code": "WRONG_SCREEN"}
    value = data.get("reading")
    if not isinstance(value, (int, float)) or not (0 <= value <= 10_000_000):
        return {"reading": None, "code": "UNREADABLE"}
    return {
        "reading": round(float(value), 1),
        "confidence": data.get("confidence", "low"),
        "meter_type": data.get("meter_type", "unknown"),
        "code": "LOW_CONFIDENCE" if data.get("confidence") == "low" else None,
    }