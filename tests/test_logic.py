from datetime import date, timedelta

import pytest

import logic as L

START = date(2026, 1, 1)


def d(n):  # day n of the cycle
    return START + timedelta(days=n)


def fc(readings, limit=200, length=30, start=1000, window=5):
    return L.compute_forecast(limit, START, length, start, readings, window)


# ---- acceptance criteria (section 6) ------------------------------------------
def test_ac1_allowance_example():
    r = fc([(d(10), 1060)])
    assert (r["used"], r["days_left"], r["allowance"]) == (60, 20, 7.0)


def test_ac2_lower_reading_rejected():
    v = L.validate_reading([(d(5), 1050)], d(6), 1040, START, 1000, 30)
    assert v == {"ok": False, "code": L.LOWER_THAN_PREVIOUS, "confirm": False}


def test_ac3_over_limit_has_no_allowance():
    r = fc([(d(10), 1100), (d(20), 1250)])
    assert r["status"] == L.OVER and r["units_over"] == 50
    assert r["allowance"] is None


def test_ac4_fewer_than_two_readings_no_forecast():
    r = fc([(d(10), 1060)])
    assert r["forecast"] is None and r["status"] is None
    assert r["need_more_readings"] and r["allowance"] == 7.0


def test_ac7_changing_limit_recalculates():
    rd = [(d(5), 1030), (d(10), 1060)]
    assert fc(rd, limit=200)["allowance"] == 7.0
    assert fc(rd, limit=300)["allowance"] == 12.0


# ---- helpers -----------------------------------------------------------------
def test_floor_never_rounds_up():
    assert L.floor_1dp(7.99) == 7.9
    assert L.floor_1dp(7.0) == 7.0
    assert L.floor_1dp(0.7) == 0.7
    assert L.floor_1dp(6.9999999999) == 7.0   # float noise only
    assert L.floor_1dp(139 / 20) == 6.9


# ---- normal cycle, first and last day ------------------------------------------
def test_normal_cycle_forecast_and_status():
    # 5 units/day for 10 days -> forecast 1000+... used 50, 20 left, rate 5 -> 150
    r = fc([(d(5), 1025), (d(10), 1050)])
    assert r["recent_rate"] == 5.0
    assert r["forecast"] == 150.0
    assert r["status"] == L.SAFE


def test_first_day_counts_as_one_day_elapsed():
    r = fc([(d(0), 1007)])
    assert r["days_elapsed"] == 1 and r["days_left"] == 29


def test_empty_state():
    r = fc([])
    assert r["readings_count"] == 0 and r["used"] == 0
    assert r["days_left"] == 30 and r["allowance"] == 6.6


def test_last_day_shows_final_result():
    r = fc([(d(20), 1100), (d(30), 1180)])
    assert r["days_left"] == 0 and r["allowance"] is None and r["final"]
    assert r["forecast"] == 180.0 and r["status"] == L.SAFE
    assert L.CYCLE_ENDED in r["warnings"]


# ---- missed days (BR-2) ------------------------------------------------------------
def test_missed_days_do_not_distort_total():
    r = fc([(d(2), 1010), (d(20), 1100)])        # nothing logged between
    assert r["used"] == 100


def test_recent_rate_uses_window():
    pts = [(START, 1000), (d(10), 1010), (d(15), 1040)]     # slow, then fast
    assert L.recent_rate(pts, 5) == 6.0                      # 30 units / 5 days
    assert L.recent_rate(pts, 30) == pytest.approx(40 / 15)  # shorter data -> cycle average


def test_rate_handles_gap_in_readings():
    pts = [(START, 1000), (d(2), 1010), (d(9), 1060)]        # no reading 4 days back
    assert L.recent_rate(pts, 5) == pytest.approx(50 / 7)


# ---- equal / lower / zero rate ---------------------------------------------------------
def test_reading_equal_to_previous_is_accepted():
    v = L.validate_reading([(d(5), 1050)], d(6), 1050, START, 1000, 30)
    assert v["ok"] and v["code"] is None


def test_reading_lower_than_start_rejected():
    v = L.validate_reading([], d(3), 990, START, 1000, 30)
    assert v["code"] == L.LOWER_THAN_PREVIOUS and not v["ok"]


def test_reading_higher_than_a_later_one_rejected():
    v = L.validate_reading([(d(5), 1050), (d(9), 1090)], d(7), 1100, START, 1000, 30)
    assert v["code"] == L.HIGHER_THAN_NEXT and not v["ok"]


def test_zero_rate_has_no_cross_date():
    r = fc([(d(5), 1000), (d(10), 1000)])
    assert r["recent_rate"] == 0 and r["cross_date"] is None
    assert r["forecast"] == 0 and r["status"] == L.SAFE


# ---- over the limit --------------------------------------------------------------------------
def test_used_equal_to_limit_is_not_over():
    r = fc([(d(5), 1100), (d(10), 1200)])
    assert r["status"] != L.OVER and r["allowance"] == 0.0


def test_status_thresholds_boundaries():
    assert L.status_for(10, 180, 200) == L.SAFE        # exactly 90 %
    assert L.status_for(10, 180.1, 200) == L.WARNING
    assert L.status_for(10, 200, 200) == L.WARNING     # exactly 100 %
    assert L.status_for(10, 200.1, 200) == L.DANGER
    assert L.status_for(201, 0, 200) == L.OVER


def test_danger_and_cross_date():
    r = fc([(d(5), 1050), (d(10), 1100)])              # 10/day, 20 days left
    assert r["forecast"] == 300.0 and r["status"] == L.DANGER
    assert r["cross_date"] == d(20) and r["crosses_in_cycle"]


def test_cross_date_after_cycle_end_is_flagged():
    r = fc([(d(10), 1010), (d(20), 1020)])             # 1 unit/day
    assert r["status"] == L.SAFE and not r["crosses_in_cycle"]


# ---- validation extras ---------------------------------------------------------------------------
def test_reading_before_cycle_start_rejected():
    v = L.validate_reading([], START - timedelta(days=1), 1000, START, 1000, 30)
    assert v["code"] == L.BEFORE_CYCLE_START and not v["ok"]


def test_reading_after_cycle_end_offers_new_cycle():
    v = L.validate_reading([], d(30), 1150, START, 1000, 30)
    assert v == {"ok": True, "code": L.AFTER_CYCLE_END, "confirm": True}


def test_duplicate_date_needs_confirmation():
    v = L.validate_reading([(d(5), 1050)], d(5), 1055, START, 1000, 30)
    assert v == {"ok": True, "code": L.DUPLICATE_DATE, "confirm": True}


def test_large_jump_warns():
    rd = [(d(2), 1010), (d(4), 1020), (d(6), 1030)]    # 5/day
    v = L.validate_reading(rd, d(7), 1100, START, 1000, 30)  # 70 in one day
    assert v["ok"] and v["code"] == L.LARGE_JUMP and v["confirm"]
    ok = L.validate_reading(rd, d(7), 1036, START, 1000, 30)
    assert ok["code"] is None


def test_no_jump_warning_without_history():
    v = L.validate_reading([], d(1), 1150, START, 1000, 30)
    assert v["code"] is None


# ---- rollover ------------------------------------------------------------------------------------------
def test_rollover_closes_cycle_and_starts_new():
    r = fc([(d(15), 1090), (d(31), 1210)])
    ro = r["rollover"]
    assert ro["closed_cycle"] == {
        "start": START, "end": d(30), "total_units": 210.0, "under_limit": False}
    assert ro["new_cycle_start"] == d(31) and ro["new_start_reading"] == 1210


def test_unsorted_and_duplicate_input_is_normalised():
    r = fc([(d(10), 1060), (d(5), 1030), (d(5), 1032)])
    assert r["used"] == 60 and r["readings_count"] == 2
    assert L.normalise([(d(5), 1), (d(5), 2)]) == [(d(5), 2.0)]


def test_dict_readings_supported():
    r = fc([{"date": d(10), "reading": 1060}])
    assert r["used"] == 60


def test_non_monotonic_data_warns():
    r = fc([(d(5), 1050), (d(8), 1040)])
    assert L.NON_MONOTONIC in r["warnings"]
