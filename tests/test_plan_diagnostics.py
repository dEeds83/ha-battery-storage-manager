"""Effizienz-Mittelung, Lade-Watchdog und Begruendung bei leerem Plan.

Laedt den echten Coordinator mit gestubbtem Home Assistant, damit auch die
Verdrahtung und nicht nur die reinen Helfer getestet wird.
"""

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


@pytest.fixture(scope="module")
def coord_mod():
    """Coordinator-Modul ohne das Paket-__init__ (braucht HA) importieren."""
    uc = sys.modules["homeassistant.helpers.update_coordinator"]
    uc.DataUpdateCoordinator = type("DataUpdateCoordinator", (), {})
    pkg = types.ModuleType("bsm_pkg")
    pkg.__path__ = [str(_PKG_DIR)]
    sys.modules["bsm_pkg"] = pkg
    return importlib.import_module("bsm_pkg.coordinator")


@pytest.fixture
def helpers(coord_mod):
    return importlib.import_module("bsm_pkg.helpers")


# Reale History vom 24.12.2026: ein Ausreissertag drueckte den Wert auf 63 %.
LIVE_HISTORY = [
    {"date": "2026-12-07", "charge_eff": 0.8982, "charge_kwh": 6.79,
     "discharge_eff": 0.9322, "discharge_kwh": 6.41},
    {"date": "2026-12-08", "charge_eff": 0.8935, "charge_kwh": 5.46,
     "discharge_eff": 0.9331, "discharge_kwh": 6.1},
    {"date": "2026-12-18", "charge_eff": 0.0271, "charge_kwh": 0.38},
    {"date": "2026-12-20", "discharge_eff": 0.9418, "discharge_kwh": 1.94},
]


def _eff_coordinator(coord_mod, history):
    c = object.__new__(coord_mod.BatteryStorageCoordinator)
    c._eff_history = history
    c._eff_rolling_days = 7
    c._eff_charge_grid_kwh = 0.0
    c._eff_charge_battery_kwh = 0.0
    c._eff_discharge_battery_kwh = 0.0
    c._eff_discharge_grid_kwh = 0.0
    return c


class TestEfficiency:
    def test_outlier_day_is_ignored(self, coord_mod):
        c = _eff_coordinator(coord_mod, LIVE_HISTORY)
        c._recalculate_rolling_efficiency()
        assert c._measured_charge_efficiency == pytest.approx(0.8961, abs=0.001)
        assert 0.82 < c._measured_roundtrip_efficiency < 0.86

    def test_only_outliers_fall_back_to_configured(self, coord_mod):
        c = _eff_coordinator(coord_mod, LIVE_HISTORY[2:])
        c._recalculate_rolling_efficiency()
        assert c._measured_charge_efficiency is None
        assert c._measured_roundtrip_efficiency is None

    def test_implausible_today_is_ignored(self, coord_mod):
        c = _eff_coordinator(coord_mod, LIVE_HISTORY[:2])
        c._eff_charge_grid_kwh = 5.0
        c._eff_charge_battery_kwh = 0.1
        c._recalculate_rolling_efficiency()
        assert c._measured_charge_efficiency == pytest.approx(0.8961, abs=0.001)

    def test_weighted_by_energy(self, helpers):
        assert helpers.weighted_efficiency(
            [(0.9, 9.0), (0.7, 1.0)]
        ) == pytest.approx(0.88)

    def test_no_samples(self, helpers):
        assert helpers.weighted_efficiency([]) is None


class TestChargeFaultMonitor:
    def test_fault_only_after_delay_and_once(self, helpers):
        m = helpers.ChargeFaultMonitor()
        assert m.update(True, 0.0, 21.6, 0) is None
        assert m.update(True, 0.0, 21.6, 299) is None
        assert m.update(True, 0.0, 21.6, 300) == "fault"
        assert m.active
        assert m.update(True, 0.0, 21.6, 315) is None

    def test_normal_charging_never_faults(self, helpers):
        m = helpers.ChargeFaultMonitor()
        assert all(m.update(True, 400.0, 50, t) is None for t in range(0, 900, 15))

    def test_missing_sensor_restarts_delay(self, helpers):
        m = helpers.ChargeFaultMonitor()
        m.update(True, 0.0, 50, 0)
        m.update(True, None, 50, 200)
        assert m.update(True, 0.0, 50, 310) is None

    def test_full_battery_is_no_fault(self, helpers):
        m = helpers.ChargeFaultMonitor()
        m.update(True, 0.0, 99, 0)
        assert m.update(True, 0.0, 99, 900) is None

    def test_fault_survives_idle_and_clears_on_current(self, helpers):
        m = helpers.ChargeFaultMonitor()
        m.update(True, 0.0, 50, 0)
        m.update(True, 0.0, 50, 300)
        assert m.update(False, 0.0, 50, 400) is None
        assert m.active
        # Entladestrom ist kein Beweis fuer funktionierende Lader.
        assert m.update(False, 500.0, 50, 450) is None
        assert m.active
        assert m.update(True, 400.0, 50, 500) == "recovered"
        assert not m.active

    def test_coordinator_notifies_and_dismisses(self, coord_mod, monkeypatch):
        c = object.__new__(coord_mod.BatteryStorageCoordinator)
        c.hass = MagicMock()
        c.hass.services.async_call = AsyncMock()
        c.entry = MagicMock(entry_id="abc")
        c._charge_fault = coord_mod.ChargeFaultMonitor()
        c._operating_mode = coord_mod.MODE_CHARGING
        c._battery_voltage = 52.0
        c._battery_soc = 21.6
        c._log_optimization = MagicMock()
        t0 = datetime(2026, 12, 24, tzinfo=timezone.utc)
        # Entladestrom (negativ) darf weder den Timer noch die Stoerung loeschen.
        for sec, current in ((0, 0.0), (150, -0.6), (300, 0.0), (315, -10.0), (330, 8.0)):
            monkeypatch.setattr(
                coord_mod.dt_util, "utcnow",
                lambda s=sec: t0 + timedelta(seconds=s),
                raising=False,
            )
            c._battery_current = current
            asyncio.run(c._check_charge_fault())
            assert c._charge_fault.active is (300 <= sec < 330)
        calls = [a.args[:2] for a in c.hass.services.async_call.await_args_list]
        assert calls == [
            ("persistent_notification", "create"),
            ("persistent_notification", "dismiss"),
        ]

    def test_socket_that_stays_off_is_reported(self, coord_mod, monkeypatch):
        """_validate_operating_mode setzt pro Tick auf IDLE zurueck."""
        class Stop(Exception):
            pass

        c = object.__new__(coord_mod.BatteryStorageCoordinator)
        c.hass = MagicMock()
        c.hass.services.async_call = AsyncMock()
        c.entry = MagicMock(entry_id="abc")
        c._tibber_price_entity = c._tibber_prices_entity = ""
        c._charge_fault = coord_mod.ChargeFaultMonitor()
        c._strategy = coord_mod.STRATEGY_PRICE_OPTIMIZED
        c._manual_enable_grace = False
        c._chargers = [{"active": False}]
        c._battery_voltage, c._battery_current, c._battery_soc = 52.0, 0.0, 50.0
        c._log_optimization = MagicMock()
        for name in ("_load_consumption_stats", "_load_solar_calibration",
                     "_load_efficiency_data"):
            setattr(c, name, AsyncMock())
        c._read_sensor_states = MagicMock()
        c._check_tibber_watchdog = AsyncMock(side_effect=Stop)
        t0 = datetime(2026, 12, 24, tzinfo=timezone.utc)
        for sec in range(0, 316, 15):
            c._operating_mode = coord_mod.MODE_CHARGING  # Plan startet neu
            monkeypatch.setattr(
                coord_mod.dt_util, "utcnow",
                lambda s=sec: t0 + timedelta(seconds=s),
                raising=False,
            )
            with pytest.raises(Stop):
                asyncio.run(c._async_update_data())
            assert c._operating_mode == coord_mod.MODE_IDLE
        assert c._charge_fault.active

    def test_unload_dismisses_active_fault(self, coord_mod):
        c = object.__new__(coord_mod.BatteryStorageCoordinator)
        c.hass = MagicMock()
        c.hass.services.async_call = AsyncMock()
        c.entry = MagicMock(entry_id="abc")
        c._charge_fault = coord_mod.ChargeFaultMonitor()
        asyncio.run(c.dismiss_charge_fault())
        c.hass.services.async_call.assert_not_awaited()
        c._charge_fault.active = True
        asyncio.run(c.dismiss_charge_fault())
        assert c.hass.services.async_call.await_args.args == (
            "persistent_notification", "dismiss",
            {"notification_id": f"{coord_mod.DOMAIN}_abc_charge_fault"},
        )


class TestEmptyPlanReason:
    def test_reason_text(self, helpers):
        assert helpers.empty_plan_reason([0.277, 0.3556], 0.84) == (
            "Kein lohnender Slot (Preise 27,7–35,6 ct, Wirkungsgrad 84 %)"
        )

    def test_without_prices(self, helpers):
        assert helpers.empty_plan_reason([], 0.84) == "Keine Preisdaten verfügbar"
