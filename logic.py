"""Pure calculation logic for the Meter Reading Tracker.

Rules of this module (design doc, section 8):
  * pure and deterministic: no I/O, no clock, no randomness
  * returns data and status codes, NEVER user-facing wording
  * every rule (limit, cycle length, window) comes in as an argument

Dates are datetime.date. A "reading" is a (date, value) tuple or a dict
with the keys "date" and "reading".
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Iterable, Optional

# ---- status codes (BR-5) --------------------------------------------------
SAFE, WARNING, DANGER, OVER = "safe", "warning", "danger", "over"

# ---- validation / warning codes (mapped to text by the screen) ------------
LOWER_THAN_PREVIOUS = "LOWER_THAN_PREVIOUS"
HIGHER_THAN_NEXT = "HIGHER_THAN_NEXT"
BEFORE_CYCLE_START = "BEFORE_CYCLE_START"
AFTER_CYCLE_END = "AFTER_CYCLE_END"      # offer to start a new cycle
DUPLICATE_DATE = "DUPLICATE_DATE"        # confirm replace
LARGE_JUMP = "LARGE_JUMP"                # confirm
CYCLE_ENDED = "CYCLE_ENDED"
NON_MONOTONIC = "NON_MONOTONIC"
NEED_MORE_READINGS = "NEED_MORE_READINGS"

JUMP_FACTOR = 5          # FR-9: single-day jump vs recent average
SAFE_RATIO = 0.90        # BR-5


# ---- small helpers ---------------------------------------------------------
def floor_1dp(value: float) -> float:
    """Round DOWN to one decimal (BR-3). The epsilon absorbs float noise,
    e.g. 0.7 * 10 == 7.000000000000001 or 6.999999999999999."""
    return math.floor(value * 10 + 1e-9) / 10


def round_1dp(value: float) -> float:
    return round(value + 0.0, 1)


def _pair(r) -> tuple[date, float]:
    if isinstance(r, dict):
        return r["date"], float(r["reading"])
    return r[0], float(r[1])


def normalise(readings: Iterable) -> list[tuple[date, float]]:
    """Sorted by date. If a date appears twice the LAST one given wins."""
    by_date: dict[date, float] = {}
    for r in readings:
        d, v = _pair(r)
        by_date[d] = v
    return sorted(by_date.items())


def cycle_end(cycle_start: date, cycle_length: int) -> date:
    return cycle_start + timedelta(days=cycle_length)


# ---- core calculations (algorithm steps 2-3) ---------------------------------
def units_used(start_reading: float, latest_reading: float) -> float:
    """FR-12 / BR-2: always from readings, never a sum of daily estimates."""
    return latest_reading - start_reading


def days_elapsed(cycle_start: date, latest_date: date) -> int:
    """FR-13: latest date minus cycle start, minimum 1."""
    return max((latest_date - cycle_start).days, 1)


def days_left(cycle_length: int, elapsed: int) -> int:
    """FR-13: cycle length minus days elapsed, minimum 0."""
    return max(cycle_length - elapsed, 0)


def daily_allowance(limit: float, used: float, left: int) -> Optional[float]:
    """FR-14 / BR-3 / BR-4. None when no allowance can be given
    (limit already exceeded, or no days left: show the final result)."""
    if used > limit or left <= 0:
        return None
    return floor_1dp((limit - used) / left)


def recent_rate(points: list[tuple[date, float]], window_days: int) -> Optional[float]:
    """Units per day over the last `window_days` days (algorithm step 5).

    `points` is the sorted cycle series INCLUDING the start reading as its
    first point. The baseline is the latest point on or before
    (latest date - window). When the data is shorter than the window we use
    the whole-cycle average. Dividing by the actual span of the baseline
    (equal to N when a reading exists exactly N days back) keeps missed
    days from distorting the rate (BR-2).
    """
    if len(points) < 2:
        return None
    last_date, last_val = points[-1]
    target = last_date - timedelta(days=window_days)
    baseline = None
    for d, v in points[:-1]:
        if d <= target:
            baseline = (d, v)
    if baseline is None:
        baseline = points[0]          # whole-cycle average
    span = (last_date - baseline[0]).days
    if span <= 0:
        return None
    return max(last_val - baseline[1], 0.0) / span


def forecast_total(used: float, rate: float, left: int) -> float:
    """Algorithm step 6."""
    return used + rate * left


def status_for(used: float, forecast: float, limit: float) -> str:
    """BR-5. Safe <= 90 %, Warning 90-100 %, Danger > 100 %, Over if used > limit."""
    if used > limit:
        return OVER
    if forecast <= SAFE_RATIO * limit:
        return SAFE
    if forecast <= limit:
        return WARNING
    return DANGER


def cross_date(latest: date, units_left: float, rate: Optional[float]) -> Optional[date]:
    """FR-17 / step 8. Only when the rate is above zero. Rounded down so the
    user is never told a later date than the true one."""
    if rate is None or rate <= 0 or units_left < 0:
        return None
    return latest + timedelta(days=math.floor(units_left / rate))



def neighbours(readings: Iterable, new_date: date, cycle_start: date,
               start_reading: float):
    """(previous, next) points around new_date inside the cycle. The previous
    point falls back to the cycle start reading; next may be None."""
    others = [(d, v) for d, v in normalise(readings)
              if d >= cycle_start and d != new_date]
    prev = (cycle_start, float(start_reading))
    for d, v in others:
        if d < new_date:
            prev = (d, v)
    nxt = next(((d, v) for d, v in others if d > new_date), None)
    return prev, nxt, others

# ---- validation (FR-7, 8, 9; algorithm step 1) ----------------------------
def validate_reading(
    readings: Iterable,
    new_date: date,
    new_value: float,
    cycle_start: date,
    start_reading: float,
    cycle_length: int,
    rate_window_days: int = 5,
) -> dict:
    """Returns {"ok": bool, "code": str|None, "confirm": bool}.

    ok=False           -> reject, store nothing (code says why)
    ok=True, confirm   -> store only after the user confirms (code says why)
    ok=True, !confirm  -> store.
    """
    def result(ok, code=None, confirm=False):
        return {"ok": ok, "code": code, "confirm": confirm}

    if new_date < cycle_start:
        return result(False, BEFORE_CYCLE_START)

    series = [(d, v) for d, v in normalise(readings) if d >= cycle_start]
    prev, nxt, others = neighbours(readings, new_date, cycle_start, start_reading)

    if new_value < prev[1]:
        return result(False, LOWER_THAN_PREVIOUS)
    if nxt is not None and new_value > nxt[1]:
        return result(False, HIGHER_THAN_NEXT)

    if new_date >= cycle_end(cycle_start, cycle_length):
        return result(True, AFTER_CYCLE_END, confirm=True)

    if any(d == new_date for d, _ in series):
        return result(True, DUPLICATE_DATE, confirm=True)

    # Unusually large jump compared with the recent average (FR-9)
    history = [(cycle_start, float(start_reading))] + others
    history = [p for p in history if p[0] < new_date]
    avg = recent_rate(history, rate_window_days)
    gap = max((new_date - prev[0]).days, 1)
    jump_rate = (new_value - prev[1]) / gap
    if avg and avg > 0 and jump_rate >= JUMP_FACTOR * avg:
        return result(True, LARGE_JUMP, confirm=True)

    return result(True)


# ---- cycle management (FR-19, FR-20) -----------------------------------------
def close_cycle(cycle_start: date, start_reading: float, cycle_length: int,
                closing_reading: float, limit: float) -> dict:
    total = closing_reading - start_reading
    return {
        "start": cycle_start,
        "end": cycle_end(cycle_start, cycle_length),
        "total_units": round_1dp(total),
        "under_limit": total <= limit,
    }


def rollover(cycle_start: date, start_reading: float, cycle_length: int,
             closing_date: date, closing_reading: float, limit: float) -> dict:
    """Algorithm step 9. The reading that falls on or after the cycle end is
    the closing meter value: it is saved in the closed cycle, and it becomes
    the start reading of the new cycle that begins on its date."""
    return {
        "closed_cycle": close_cycle(cycle_start, start_reading, cycle_length,
                                    closing_reading, limit),
        "new_cycle_start": closing_date,
        "new_start_reading": closing_reading,
    }


# ---- the one entry point the API calls -----------------------------------------
def compute_forecast(
    limit: float,
    cycle_start: date,
    cycle_length: int,
    start_reading: float,
    readings: Iterable,
    rate_window_days: int = 5,
) -> dict:
    """Everything the main screen and the share card need. No wording."""
    end = cycle_end(cycle_start, cycle_length)
    series = [(d, v) for d, v in normalise(readings) if d >= cycle_start]
    warnings: list[str] = []
    count = len(series)

    base = {
        "limit": limit,
        "cycle_start": cycle_start,
        "cycle_end": end,
        "readings_count": count,
        "need_more_readings": count < 2,
        "final": False,
        "units_over": None,
        "forecast": None,
        "recent_rate": None,
        "status": None,
        "cross_date": None,
        "crosses_in_cycle": False,
        "rollover": None,
        "warnings": warnings,
    }

    # no readings yet: the plan for a fresh cycle (empty state, FR-11)
    if count == 0:
        base.update(
            latest_date=cycle_start, latest_reading=start_reading,
            used=0.0, days_elapsed=0, days_left=cycle_length,
            allowance=daily_allowance(limit, 0.0, cycle_length),
        )
        warnings.append(NEED_MORE_READINGS)
        return base

    latest_date, latest_val = series[-1]
    used = units_used(start_reading, latest_val)
    elapsed = days_elapsed(cycle_start, latest_date)
    left = days_left(cycle_length, elapsed)
    allowance = daily_allowance(limit, used, left)

    # any reading lower than the one before it means bad data
    prev_v = start_reading
    for _, v in series:
        if v < prev_v:
            warnings.append(NON_MONOTONIC)
            break
        prev_v = v

    base.update(
        latest_date=latest_date, latest_reading=latest_val,
        used=round_1dp(used), days_elapsed=elapsed, days_left=left,
        allowance=allowance,
    )

    if used > limit:                                  # BR-4
        base["units_over"] = round_1dp(used - limit)
        base["status"] = OVER

    if latest_date >= end:
        warnings.append(CYCLE_ENDED)
        base["final"] = True
        base["rollover"] = rollover(cycle_start, start_reading, cycle_length,
                                    latest_date, latest_val, limit)

    if count < 2:                                     # FR-18
        warnings.append(NEED_MORE_READINGS)
        return base

    points = [(cycle_start, float(start_reading))] + series
    rate = recent_rate(points, rate_window_days)
    if rate is None:
        rate = 0.0
    total = forecast_total(used, rate, left)
    base["recent_rate"] = round(rate, 2)
    base["forecast"] = round_1dp(total)
    if base["status"] != OVER:
        base["status"] = status_for(used, total, limit)
    if used <= limit:
        cd = cross_date(latest_date, limit - used, rate)
        base["cross_date"] = cd
        base["crosses_in_cycle"] = cd is not None and cd < end
    return base
