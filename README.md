# Meter Reading Tracker

Type today's meter reading and see how many units you can use per day for the rest of
the billing cycle, so you stay under the 200-unit protected limit.
English, Urdu (right-to-left) and Roman Urdu. Shareable WhatsApp status card.

> **Estimate only, not an official bill.** The utility's bill is always the authority.
> The limit, cycle length and penalty months are settings because the rules can change.
> Check them against an official source.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload      # http://localhost:8000
pytest -q                      # tests
```

## Layout

| File | Job |
|---|---|
| `logic.py` | Pure calculations. Returns data and codes, never wording. |
| `main.py` | FastAPI routes and input validation. |
| `i18n.py` | `en`, `ur`, `roman_ur` dictionaries. All user-facing text lives here. |
| `card.py` | Draws the share card PNG with Pillow. |
| `templates/index.html`, `static/` | Single page, CSS, JS, PWA manifest, service worker. |
| `tests/` | Logic, API and dictionary tests. |

## API

| Endpoint | Purpose |
|---|---|
| `GET /` | The app |
| `GET /api/i18n` | The three dictionaries and RTL flags |
| `POST /api/forecast` | settings + readings -> used, days left, allowance, forecast, status, cross date, warnings, rollover |
| `POST /api/validate` | settings + readings + new reading -> ok / reject / confirm code |
| `POST /api/card` | figures + language -> PNG |

Errors are short codes (`{"error": "INVALID_INPUT"}`) that the browser maps to translated text.

## Fonts

`static/fonts/NotoNastaliqUrdu-Regular.ttf` (Noto Nastaliq Urdu, OFL licence) is used for Urdu
on the page and the card. Pillow needs libraqm for Nastaliq shaping (the Pillow wheels include it).
Without Raqm, `card.py` falls back to arabic-reshaper + python-bidi.
Latin text uses system fonts; add `Latin-Regular.ttf` / `Latin-Bold.ttf` to `static/fonts/` for a fixed look on the card.

## Deploy (Render / Railway)

Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT` (see `Procfile`).
Free hosts sleep, so open the URL a few minutes before a demo.

## Decisions made in the code

* "Fewer than two readings" counts logged readings in the cycle. The cycle start reading is the baseline, not a reading.
* Rollover: a reading on or after the cycle end closes the cycle (total = that reading minus the start reading) and starts a new cycle on that date with that reading as its start reading.
* The recent rate divides by the real span to the baseline reading. It equals N when a reading exists N days back, so missed days do not distort it.
* `cross_date` is rounded down. `crosses_in_cycle` says whether it falls before the cycle end, so the screen shows only a crossing date that matters.
* `POST /api/validate` is an extra endpoint so all validation rules stay in `logic.py`.
* Not built yet: FR-20 closed-cycle history screen, FR-21 streak, FR-28 to FR-31.
