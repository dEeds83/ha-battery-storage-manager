"""Vorausschau und Ladeziel im echten Coordinator (Home Assistant gestubbt)."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path

import pytest

_PKG_DIR = Path(__file__).resolve().parent.parent / (
    "custom_components/battery_storage_manager"
)
NOW = datetime(2026, 12, 26, 16, 0)


@pytest.fixture
def mod(monkeypatch):
    uc = sys.modules["homeassistant.helpers.update_coordinator"]
    uc.DataUpdateCoordinator = type("DataUpdateCoordinator", (), {})
    pkg = types.ModuleType("bsm_look")
    pkg.__path__ = [str(_PKG_DIR)]
    sys.modules["bsm_look"] = pkg
    m = importlib.import_module("bsm_look.coordinator")
    monkeypatch.setattr(m.dt_util, "now", lambda: NOW, raising=False)
    return m


def series(start, hours, price):
    return [
        {"start": (start + timedelta(minutes=15 * i)).isoformat(),
         "total": price((start + timedelta(minutes=15 * i)).hour)}
        for i in range(hours * 4)
    ]


def day(hour):
    if hour < 7 or hour >= 22:
        return 0.18
    return 0.28 if 15 <= hour < 19 else 0.22


def dear_day(hour):
    return 0.24 if hour < 7 else 0.36


def make(mod, soc=20.0, forecast=None):
    c = object.__new__(mod.BatteryStorageCoordinator)
    c._price_forecast = series(NOW, 32, day)
    c._battery_soc = soc
    c._chargers = [{"type": "dimmer", "power": 1440}]
    c._inverter_power = 1000
    c._battery_capacity = 15
    c._measured_roundtrip_efficiency = 0.837
    c._battery_efficiency = 0.85
    c._cycle_cost = 4
    c._house_consumption_w = 900
    c.get_hourly_consumption_forecast = lambda *_: dict.fromkeys(range(24), 900.0)
    c._solar_forecast = {}
    c._min_soc = 20
    c._max_soc = 100
    c._epex_terminal_value_per_kwh = 0.17
    c._expected_solar_kwh = 0
    c._last_dp_signature = ""
    c._log = []
    c._log_optimization = c._log.append
    c._lookahead_prices = (
        series(NOW + timedelta(hours=32), 60, forecast) if forecast else []
    )
    c._charge_target_soc = None
    c._charge_target_until = None
    c._charge_target_deadline = None
    return c


def peak(c):
    c._create_battery_plan()
    return max(x["expected_soc"] for x in c._battery_plan)


def test_dear_forecast_raises_the_charge(mod):
    cheap = make(mod, forecast=lambda h: 0.18)
    dear = make(mod, forecast=dear_day)
    assert peak(dear) > peak(cheap) + 10


def test_plan_only_covers_known_prices(mod):
    c = make(mod, forecast=dear_day)
    c._create_battery_plan()
    assert len(c._battery_plan) == 32 * 4


def test_without_forecast_old_planner_is_used(mod, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("lookahead must not run")

    monkeypatch.setattr(mod.optimizer, "solve_lookahead", boom)
    c = make(mod)
    c._create_battery_plan()
    assert c._battery_plan


@pytest.mark.parametrize("forecast", [None, dear_day])
@pytest.mark.parametrize("target", [40, 90])
def test_target_sets_the_peak(mod, forecast, target):
    c = make(mod, forecast=forecast)
    c.set_charge_target(target)
    assert peak(c) == pytest.approx(target, abs=0.5)
    assert f"Ladeziel {target} %" in c._plan_summary


def test_automatic_equals_untouched_plan(mod):
    a, b = make(mod, forecast=dear_day), make(mod, forecast=dear_day)
    b.set_charge_target(90)
    b.set_charge_target(None)
    a._create_battery_plan()
    b._create_battery_plan()
    assert a._battery_plan == b._battery_plan


def test_target_expires_after_a_day(mod, monkeypatch):
    c = make(mod)
    c.set_charge_target(90)
    c._refresh_charge_target(NOW + timedelta(hours=23))
    assert c._charge_target_soc == 90
    c._refresh_charge_target(NOW + timedelta(hours=24))
    assert c._charge_target_soc is None


def test_after_the_deadline_target_does_not_rebuy(mod):
    c = make(mod, soc=60.0)
    c._price_forecast = series(NOW, 32, lambda h: 0.30)
    c.set_charge_target(90, deadline=NOW - timedelta(hours=1))
    c._create_battery_plan()
    assert all(x["action"] != "charge" for x in c._battery_plan)


def run_loop(mod, monkeypatch, c, hours, step=5):
    """Alle paar Minuten neu planen und die laufende Aktion ausfuehren."""
    clock = {"now": c._start}
    monkeypatch.setattr(mod.dt_util, "now", lambda: clock["now"], raising=False)
    track, switches, last = {}, 0, None
    cap = c._battery_capacity
    prices = c._price_forecast
    for _ in range(hours * 60 // step):
        now = clock["now"]
        c._create_battery_plan()
        act = c._get_current_plan_action()
        if act == "charge":
            c._battery_soc += c._chargers[0]["power"] / 1000 * step / 60 / cap * 100
        elif act == "discharge":
            c._battery_soc -= 0.9 * step / 60 / cap * 100
        c._battery_soc = min(100.0, max(20.0, c._battery_soc))
        if act in ("charge", "discharge") and act != last:
            switches += 1
            last = act
        track[now] = c._battery_soc
        clock["now"] = now + timedelta(minutes=step)
    assert c._price_forecast is prices
    return track, switches


def two_windows(hour):
    """Nacht guenstig, Mittag noch guenstiger."""
    if hour < 6 or hour >= 22:
        return 0.20
    if hour < 10:
        return 0.30
    if hour < 15:
        return 0.18
    return 0.34 if hour < 20 else 0.28


def rolling(mod, soc, target, price, start=NOW, forecast=None):
    c = make(mod, soc=soc, forecast=forecast)
    c._start = start
    c._price_forecast = series(start, 32, price)
    mod.dt_util.now = lambda: start
    c.set_charge_target(target)
    return c


@pytest.mark.parametrize("forecast", [None, dear_day])
def test_target_survives_replanning_through_the_night(mod, monkeypatch, forecast):
    c = rolling(mod, 20.0, 90, two_windows, NOW + timedelta(hours=1), forecast)
    track, _ = run_loop(mod, monkeypatch, c, 16)
    morning = NOW.replace(day=27, hour=6)
    # 8 h x 1,44 kW = 77 %-Punkte sind moeglich, Ziel 90 % also erreichbar.
    assert track[morning - timedelta(minutes=5)] >= 88


def test_target_is_met_before_it_expires(mod, monkeypatch):
    """Guenstigste Zeit liegt erst nach Ablauf der 24 Stunden."""
    late = datetime(2026, 12, 27, 22)
    c = rolling(mod, 30.0, 60, lambda h: 0.26)
    for p in c._price_forecast:
        if datetime.fromisoformat(p["start"]) >= late:
            p["total"] = 0.20
    track, _ = run_loop(mod, monkeypatch, c, 24)
    assert max(track.values()) >= 58


def test_target_equal_to_current_soc_recharges_after_evening(mod, monkeypatch):
    c = rolling(mod, 80.0, 80, two_windows)
    track, _ = run_loop(mod, monkeypatch, c, 23)
    assert min(track.values()) < 75
    # Mittags ist es am guenstigsten, die Entladung beginnt um 15 Uhr.
    assert track[NOW.replace(day=27, hour=14, minute=55)] >= 78


def test_small_battery_with_hourly_prices_does_not_pump(mod, monkeypatch):
    c = rolling(mod, 20.0, 90, two_windows)
    c._battery_capacity = 5
    c._chargers = [{"type": "dimmer", "power": 1600}]
    c._price_forecast = c._price_forecast[::4]
    track, switches = run_loop(mod, monkeypatch, c, 24, step=2)
    assert switches <= 6
    assert max(track.values()) >= 86


def test_target_waits_for_tomorrows_prices(mod):
    c = make(mod)
    start = datetime(2026, 12, 26, 10)
    mod.dt_util.now = lambda: start
    c._price_forecast = series(start, 14, lambda h: 0.30 - 0.004 * h)
    c.set_charge_target(90)
    c._create_battery_plan()
    assert c._charge_target_deadline is None
    assert "wartet auf neue Preise" in c._plan_summary
    c._price_forecast = series(start, 38, day)
    c._create_battery_plan()
    assert c._charge_target_deadline is not None


def test_running_slot_stays_in_the_plan(mod):
    c = make(mod)
    slots, _ = c._build_slot_data(NOW + timedelta(minutes=14, seconds=50))
    assert slots[0]["start_dt"] == NOW
    slots, _ = c._build_slot_data(NOW + timedelta(minutes=15))
    assert slots[0]["start_dt"] == NOW + timedelta(minutes=15)


def test_forecast_solar_gap_reuses_last_day(mod):
    c = make(mod, forecast=dear_day)
    c._solar_forecast = {f"2026-12-27T{h:02d}": 5000.0 for h in range(10, 15)}
    slots, _ = c._build_slot_data(NOW)
    future = c._build_future_slots(slots, 0.25, 1000)
    assert sum(1 for s in future if s["solar_surplus_kwh"] > 1) == 10  # 2 Tage


def test_regression_ignores_predicted_prices(mod):
    """Tibber = 17,7 ct + 1,19 x Spot, trotz falscher Vorhersage fuer morgen."""
    c = make(mod)
    c._epex_enabled = True
    c._epex_cache_ttl = timedelta(hours=2)
    c._epex_cache_time = NOW
    c._epex_known_until = datetime(2026, 12, 26, 23, 45)
    spot = lambda h: 0.02 + 0.005 * h  # noqa: E731
    c._price_forecast = series(NOW, 32, lambda h: 0.177 + 1.19 * spot(h))
    c._epex_cache = (
        series(NOW, 8, spot)
        + series(datetime(2026, 12, 27), 72, lambda h: 0.15 - 0.004 * h)
    )
    asyncio.run(c._extend_prices_with_epex())
    assert c._epex_markup["a"] == pytest.approx(0.177, abs=0.001)
    assert c._epex_markup["b"] == pytest.approx(1.19, abs=0.01)
    assert c._lookahead_prices


def test_disabled_forecast_clears_lookahead(mod):
    c = make(mod, forecast=dear_day)
    c._epex_enabled = False
    asyncio.run(c._extend_prices_with_epex())
    assert c._lookahead_prices == []


def test_prices_without_timezone_and_aware_clock(mod):
    from datetime import timezone

    aware = NOW.replace(tzinfo=timezone(timedelta(hours=1)))
    mod.dt_util.now = lambda: aware
    c = make(mod, forecast=dear_day)
    c.set_charge_target(90)
    c._create_battery_plan()
    assert c._charge_target_deadline is not None
