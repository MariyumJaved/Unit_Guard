"""Routes and request validation (design doc, sections 8 and 11).

All maths lives in logic.py, all wording in i18n.py. This file only checks
input, calls them, and returns the result. No personal data is stored: each
request is processed and discarded.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal, Optional
from dotenv import load_dotenv
load_dotenv()
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from fastapi import FastAPI, File, Request, UploadFile
import meter_ocr 
import card
import i18n
import logic

import utils.transport
import utils.session
BASE = Path(__file__).parent
app = FastAPI(title="Meter Reading Tracker", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE / "templates"))

Lang = Literal["en", "ur", "roman_ur"]
Status = Literal["safe", "warning", "danger", "over"]


# ---- request models (all inputs validated and size-limited) -------------------
class Settings(BaseModel):
    limit: float = Field(200, gt=0, le=5000)
    cycle_start: date
    cycle_length: int = Field(30, ge=1, le=366)
    start_reading: float = Field(ge=0, le=10_000_000)
    rate_window_days: int = Field(5, ge=1, le=31)


class ReadingIn(BaseModel):
    date: date
    reading: float = Field(ge=0, le=10_000_000)


class ForecastRequest(BaseModel):
    settings: Settings
    readings: list[ReadingIn] = Field(default_factory=list, max_length=400)


class ValidateRequest(ForecastRequest):
    new: ReadingIn


class CardRequest(BaseModel):
    language: Lang = "en"
    date: date
    limit: float = Field(gt=0, le=5000)
    used: float = Field(ge=0, le=1_000_000)
    allowance: Optional[float] = Field(None, ge=0, le=5000)
    forecast: Optional[float] = Field(None, ge=0, le=1_000_000)
    units_over: Optional[float] = Field(None, ge=0, le=1_000_000)
    status: Optional[Status] = None


# ---- errors: short codes, the browser maps them to translated text ---------
@app.exception_handler(RequestValidationError)
async def invalid_input(_: Request, __: RequestValidationError):
    return JSONResponse({"error": "INVALID_INPUT"}, status_code=422)


# ---- routes ----------------------------------------------------------------
@app.get("/")
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"title": i18n.STRINGS["en"]["app.title"]})


@app.get("/sw.js", include_in_schema=False)
def service_worker():  # served from the root so it can control the whole app
    return FileResponse(BASE / "static" / "sw.js", media_type="application/javascript")


@app.get("/api/i18n")
def dictionaries():
    return {"strings": i18n.STRINGS, "rtl": i18n.RTL}


def _args(s: Settings):
    return dict(limit=s.limit, cycle_start=s.cycle_start, cycle_length=s.cycle_length,
                start_reading=s.start_reading, rate_window_days=s.rate_window_days)

@app.post("/api/read-meter")
def read_meter(file: UploadFile = File(...)):
    """Photo in, suggested reading out. The image is processed in memory and
    discarded; nothing is stored. The browser must still let the user confirm."""
    raw = file.file.read(meter_ocr.MAX_BYTES + 1)
    if len(raw) > meter_ocr.MAX_BYTES:
        return JSONResponse({"error": "INVALID_INPUT"}, status_code=413)
    return meter_ocr.read_meter(raw)

@app.post("/api/forecast")
def forecast(req: ForecastRequest):
    result = logic.compute_forecast(readings=[(r.date, r.reading) for r in req.readings],
                                    **_args(req.settings))
    return jsonable_encoder(result)


@app.post("/api/validate")
def validate(req: ValidateRequest):
    """Checks a new reading BEFORE the browser stores it (FR-7, 8, 9, 19)."""
    s = req.settings
    rd = [(r.date, r.reading) for r in req.readings]
    res = logic.validate_reading(rd, req.new.date, req.new.reading, s.cycle_start,
                                 s.start_reading, s.cycle_length, s.rate_window_days)
    prev, nxt, _ = logic.neighbours(rd, req.new.date, s.cycle_start, s.start_reading)
    res["prev"] = prev[1]
    res["next"] = nxt[1] if nxt else None
    return res


@app.post("/api/card")
def make_card(req: CardRequest):
    png = card.render_card(
        {**req.model_dump(), "date": req.date.isoformat()}, req.language)
    return Response(png, media_type="image/png",
                    headers={"Cache-Control": "no-store"})
