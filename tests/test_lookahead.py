"""Tests fuer den Vorausschau-Planer (Prognosepreise + Ladeziel)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent
        / "custom_components" / "battery_storage_manager"),
)

import optimizer  # noqa: E402

BASE = dict(
    cap=15.0, efficiency=0.84, cycle_cost_eur=0.04,
    min_soc=20.0, max_soc=100.0, solar_max_soc=100.0,
)


def slots(prices, charge=1.44, discharge=0.8, slot_h=1.0, solar=0.0):
    return [
        {"price": p, "charge_kwh": charge * slot_h,
         "discharge_kwh": discharge * slot_h, "solar_surplus_kwh": solar}
        for p in prices
    ]


def soc_track(actions, data, soc, cap=15.0, lo=20.0, hi=100.0):
    out = []
    for act, h in zip(actions, data):
        if act == "charge":
            soc = min(hi, soc + h["charge_kwh"] / cap * 100)
        elif act == "discharge":
            soc = max(lo, soc - h["discharge_kwh"] / cap * 100)
        out.append(soc)
    return out


def solve(known, future=(), soc=20.0, **kw):
    return optimizer.solve_lookahead(
        known, list(future), soc, **{**BASE, "terminal_value_per_kwh": 0.0, **kw}
    )


def test_charges_only_what_can_be_sold():
    """Ohne Folgetage: nicht mehr laden als teure Stunden abnehmen."""
    known = slots([0.18] * 8 + [0.22] * 4 + [0.32] * 4)
    actions, profit = solve(known)
    assert actions.count("discharge") == 4
    # 3.2 kWh Bedarf: ein dritter 1.44-kWh-Slot waere ueberwiegend unverkauft.
    assert actions.count("charge") == 2
    assert profit > 0


def test_expensive_forecast_day_increases_charge():
    known = slots([0.18] * 8 + [0.22] * 4 + [0.32] * 4)
    future = slots([0.24] * 6 + [0.34] * 8)
    without, _ = solve(known)
    with_forecast, _ = solve(known, future)
    assert with_forecast.count("charge") > without.count("charge")


def test_no_stockpile_when_next_night_is_cheaper():
    known = slots([0.18] * 8 + [0.22] * 4 + [0.32] * 4)
    future = slots([0.10] * 8 + [0.34] * 6)
    without, _ = solve(known)
    with_forecast, _ = solve(known, future)
    assert with_forecast.count("charge") == without.count("charge")


def test_flat_prices_do_nothing():
    actions, profit = solve(slots([0.30] * 20), soc=20.0)
    assert set(actions) == {"idle"}
    assert profit == pytest.approx(0.0, abs=1e-6)


def test_returns_only_known_slots():
    known = slots([0.18] * 5)
    actions, _ = solve(known, slots([0.40] * 7))
    assert len(actions) == 5


def test_picks_cheapest_slots():
    known = slots([0.20, 0.18, 0.20, 0.18, 0.20] + [0.40] * 3)
    actions, _ = solve(known)
    assert [i for i, a in enumerate(actions) if a == "charge"][:2] == [1, 3] or \
        {1, 3} <= {i for i, a in enumerate(actions) if a == "charge"}


def test_target_above_plan_is_reached_before_discharge():
    known = slots([0.18] * 12 + [0.32] * 4)
    actions, _ = solve(known, target_soc=80.0, target_deadline=12)
    first_dis = actions.index("discharge")
    assert max(soc_track(actions, known, 20.0)[:first_dis]) >= 79.0


def test_target_without_any_worthwhile_charge():
    known = slots([0.30] * 12)
    assert "charge" not in solve(known)[0]
    actions, _ = solve(known, target_soc=60.0, target_deadline=12)
    assert max(soc_track(actions, known, 20.0)) >= 59.0


def test_target_never_overshoots():
    known = slots([0.10] * 20 + [0.40] * 12)
    assert max(soc_track(solve(known)[0], known, 20.0)) > 60
    actions, _ = solve(known, target_soc=50.0)
    assert max(soc_track(actions, known, 20.0)) <= 50.0 + 1.44 / 15 * 100


def test_reached_target_only_caps():
    """Nach Erreichen darf das Ziel kein Nachladen mehr erzwingen."""
    known = slots([0.30] * 12)
    actions, _ = solve(known, soc=55.0, target_soc=60.0)
    assert "charge" not in actions


def test_target_below_current_soc_blocks_charge():
    known = slots([0.10] * 6 + [0.40] * 6)
    actions, _ = solve(known, soc=70.0, target_soc=50.0)
    assert actions[:6].count("charge") == 0


def test_unreachable_target_is_best_effort():
    known = slots([0.30] * 3)
    actions, _ = solve(known, target_soc=100.0, target_deadline=3)
    assert actions == ["charge"] * 3


def test_solar_surplus_reduces_grid_charge():
    known = slots([0.18] * 6) + slots([0.25] * 4, solar=2.0) + slots([0.34] * 6)
    dry = slots([0.18] * 6) + slots([0.25] * 4) + slots([0.34] * 6)
    assert solve(known)[0].count("charge") < solve(dry)[0].count("charge")


def test_target_only_applies_to_its_slots():
    known = slots([0.30] * 4 + [0.10] * 14 + [0.40] * 12)
    actions, _ = solve(known, target_soc=30.0, target_slots=4)
    assert max(soc_track(actions, known, 20.0)) > 60


def test_deadline_is_first_discharge_after_first_charge():
    acts = ["discharge", "idle", "charge", "idle", "discharge", "discharge"]
    data = slots([0.2] * 6)
    assert optimizer.find_target_deadline(acts, data, 6) == 4
    assert optimizer.find_target_deadline(acts, data, 3) is None
