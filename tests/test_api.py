from fastapi.testclient import TestClient

import main

client = TestClient(main.app)
SETTINGS = {"limit": 200, "cycle_start": "2026-01-01", "cycle_length": 30,
            "start_reading": 1000, "rate_window_days": 5}


def body(readings):
    return {"settings": SETTINGS, "readings": readings}


def test_forecast_acceptance_example():
    r = client.post("/api/forecast", json=body([{"date": "2026-01-11", "reading": 1060}]))
    j = r.json()
    assert r.status_code == 200
    assert (j["used"], j["days_left"], j["allowance"]) == (60, 20, 7.0)


def test_forecast_two_readings_has_status_and_dates_as_iso():
    r = client.post("/api/forecast", json=body([
        {"date": "2026-01-06", "reading": 1050}, {"date": "2026-01-11", "reading": 1100}]))
    j = r.json()
    assert j["status"] == "danger" and j["cross_date"] == "2026-01-21"
    assert j["cycle_end"] == "2026-01-31"


def test_validate_rejects_lower_reading_with_neighbours():
    r = client.post("/api/validate", json={**body([{"date": "2026-01-06", "reading": 1050}]),
                                           "new": {"date": "2026-01-07", "reading": 1040}})
    assert r.json()["code"] == "LOWER_THAN_PREVIOUS" and r.json()["prev"] == 1050


def test_malformed_input_returns_short_code():
    for bad in ({}, {"settings": {}, "readings": []},
                body([{"date": "not-a-date", "reading": 1}]),
                {"settings": {**SETTINGS, "cycle_length": 0}, "readings": []},
                {"settings": {**SETTINGS, "limit": -5}, "readings": []},
                body([{"date": "2026-01-02", "reading": -1}])):
        r = client.post("/api/forecast", json=bad)
        assert r.status_code == 422 and r.json() == {"error": "INVALID_INPUT"}


def test_readings_list_is_size_limited():
    many = [{"date": "2026-01-02", "reading": 1001}] * 401
    assert client.post("/api/forecast", json=body(many)).status_code == 422


def test_card_png_in_each_language():
    for lang in ("en", "ur", "roman_ur"):
        r = client.post("/api/card", json={
            "language": lang, "date": "2026-01-11", "limit": 200, "used": 60,
            "allowance": 7.0, "forecast": 120, "status": "safe"})
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_card_over_state_and_bad_language():
    ok = client.post("/api/card", json={"language": "en", "date": "2026-01-25", "limit": 200,
                                        "used": 250, "units_over": 50, "status": "over"})
    assert ok.status_code == 200
    bad = client.post("/api/card", json={"language": "fr", "date": "2026-01-25", "limit": 200, "used": 1})
    assert bad.status_code == 422


def test_pages_and_dictionaries():
    assert client.get("/").status_code == 200
    assert client.get("/sw.js").status_code == 200
    d = client.get("/api/i18n").json()
    assert set(d["strings"]) == {"en", "ur", "roman_ur"} and d["rtl"]["ur"] is True
