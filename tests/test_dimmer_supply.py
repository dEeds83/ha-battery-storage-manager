"""Steckdose vor dem regelbaren Lader: an im Leerlauf, aus bei Stopp/Notfall."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

_PKG_DIR = Path(__file__).resolve().parent.parent / (
    "custom_components/battery_storage_manager"
)
SOCKET = "switch.socket"
SOCKET_OFF = ("switch", "turn_off", {"entity_id": SOCKET})
ZERO_W = ("input_number", "set_value",
          {"entity_id": "input_number.soll", "value": 0})


@pytest.fixture(scope="module")
def coord_mod():
    uc = sys.modules["homeassistant.helpers.update_coordinator"]
    uc.DataUpdateCoordinator = type("DataUpdateCoordinator", (), {})
    pkg = types.ModuleType("bsm_supply_pkg")
    pkg.__path__ = [str(_PKG_DIR)]
    sys.modules["bsm_supply_pkg"] = pkg
    return importlib.import_module("bsm_supply_pkg.coordinator")


@pytest.fixture
def coord(coord_mod, monkeypatch):
    c = object.__new__(coord_mod.BatteryStorageCoordinator)
    c.hass = MagicMock()
    c.hass.services.async_call = AsyncMock()
    c.socket_state = "on"
    c.hass.states.get = lambda _e: MagicMock(state=c.socket_state)
    c._chargers = [
        {"type": "dimmer", "switch": SOCKET, "power": 1440, "min_power": 20,
         "power_entity": "input_number.soll", "actual_power_entity": "sensor.ist",
         "target_power": 1440.0, "active": True, "measured_power": 1380.0},
        {"type": "switch", "switch": "switch.static", "power": 440,
         "active": True},
    ]
    c._inverter_switch = "switch.inverter"
    c._inverter_power_entity = ""
    c._inverter_active = False
    c._operating_mode = coord_mod.MODE_CHARGING
    c._strategy = coord_mod.STRATEGY_PRICE_OPTIMIZED
    c._manual_enable_grace = False
    c._log_optimization = MagicMock()
    c.now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    devices = importlib.import_module("bsm_supply_pkg.devices")
    monkeypatch.setattr(devices.dt_util, "utcnow", lambda: c.now, raising=False)
    return c


def _calls(c):
    return [a.args for a in c.hass.services.async_call.await_args_list]


def _idle_for(c, seconds):
    """Watchdog-Ticks im Leerlauf (Sollwert 0 W)."""
    c._chargers[0].update(target_power=0.0, active=False)
    for _ in range(0, seconds + 1, 15):
        asyncio.run(c._cut_runaway_dimmer())
        c.now += timedelta(seconds=15)


def test_idle_keeps_supply_on_and_sets_zero(coord, coord_mod):
    asyncio.run(coord._set_mode_idle())
    assert ZERO_W in _calls(coord)
    assert SOCKET_OFF not in _calls(coord)
    assert ("switch", "turn_off", {"entity_id": "switch.static"}) in _calls(coord)
    assert ("switch", "turn_off", {"entity_id": "switch.inverter"}) in _calls(coord)
    assert coord._operating_mode == coord_mod.MODE_IDLE


def test_user_stop_cuts_supply(coord):
    asyncio.run(coord.stop_all())
    assert ZERO_W in _calls(coord)
    assert SOCKET_OFF in _calls(coord)


def test_runaway_is_cut_after_delay(coord):
    _idle_for(coord, 75)
    assert SOCKET_OFF not in _calls(coord)
    _idle_for(coord, 0)
    assert SOCKET_OFF in _calls(coord)


def test_standby_draw_is_no_runaway(coord):
    coord._chargers[0]["measured_power"] = 8.0
    _idle_for(coord, 600)
    assert _calls(coord) == []


def test_ramp_down_resets_delay(coord):
    _idle_for(coord, 60)
    coord._chargers[0]["measured_power"] = 8.0
    _idle_for(coord, 0)
    coord._chargers[0]["measured_power"] = 1380.0
    _idle_for(coord, 60)
    assert _calls(coord) == []


def test_requested_charging_is_never_cut(coord):
    for _ in range(20):
        asyncio.run(coord._cut_runaway_dimmer())
        coord.now += timedelta(seconds=15)
    assert _calls(coord) == []


@pytest.mark.parametrize("case", ["manual", "grace", "no_sensor", "socket_off"])
def test_not_cut_when_not_responsible(coord, coord_mod, case):
    if case == "manual":
        coord._strategy = coord_mod.STRATEGY_MANUAL
    elif case == "grace":
        coord._manual_enable_grace = True
    elif case == "no_sensor":
        coord._chargers[0]["actual_power_entity"] = ""
    else:
        coord.socket_state = "off"
    _idle_for(coord, 600)
    assert _calls(coord) == []


def test_small_residual_setpoint_is_zeroed(coord):
    """Deadband darf den Schritt auf 0 W nicht verschlucken."""
    coord._chargers[0]["target_power"] = 6.0
    asyncio.run(coord._set_mode_idle())
    assert ZERO_W in _calls(coord)


def test_zero_is_not_rewritten(coord):
    coord._chargers[0]["target_power"] = 0.0
    asyncio.run(coord._set_dimmer_power(0, 0))
    assert _calls(coord) == []


def test_charging_between_ticks_resets_delay(coord):
    _idle_for(coord, 75)
    asyncio.run(coord._set_dimmer_power(0, 150))
    _idle_for(coord, 60)
    assert SOCKET_OFF not in _calls(coord)


def test_runaway_is_cut_during_forced_discharge(coord, coord_mod):
    coord._strategy = coord_mod.STRATEGY_MANUAL
    coord._operating_mode = coord_mod.MODE_DISCHARGING
    _idle_for(coord, 90)
    assert SOCKET_OFF in _calls(coord)


def _end_forced_charge(c, coord_mod):
    c._strategy = coord_mod.STRATEGY_MANUAL
    asyncio.run(c.stop_force_charge())


def test_end_of_forced_charge_keeps_supply_on(coord, coord_mod):
    _end_forced_charge(coord, coord_mod)
    assert ZERO_W in _calls(coord)
    assert SOCKET_OFF not in _calls(coord)
    assert ("switch", "turn_off", {"entity_id": "switch.static"}) in _calls(coord)
    assert coord._operating_mode == coord_mod.MODE_IDLE


def test_runaway_after_forced_charge_is_cut(coord, coord_mod):
    """Automatik ist aus, der Sollwert 0 muss trotzdem ankommen."""
    _end_forced_charge(coord, coord_mod)
    _idle_for(coord, 90)
    assert SOCKET_OFF in _calls(coord)


def test_manual_use_after_forced_charge_is_not_cut(coord, coord_mod):
    """Hat der Lader abgeregelt, steuert danach wieder der User."""
    _end_forced_charge(coord, coord_mod)
    coord._chargers[0]["measured_power"] = 8.0
    _idle_for(coord, 15)
    coord._chargers[0]["measured_power"] = 1380.0
    _idle_for(coord, 600)
    assert SOCKET_OFF not in _calls(coord)


def test_forced_charge_switch_uses_soft_stop():
    """switch.py braucht echtes HA, daher nur die Verdrahtung pruefen."""
    src = (_PKG_DIR / "switch.py").read_text()
    body = src.split("class ForceChargeSwitch")[1].split("\nclass ")[0]
    assert "stop_force_charge()" in body
    assert "stop_all()" not in body
