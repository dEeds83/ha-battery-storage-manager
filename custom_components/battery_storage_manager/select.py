"""Select entities for Battery Storage Manager."""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BatteryStorageCoordinator

_LOGGER = logging.getLogger(__name__)

OPTION_AUTO = "Automatik"
TARGET_OPTIONS = [f"{soc} %" for soc in range(30, 101, 10)]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up select entities."""
    coordinator: BatteryStorageCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ChargeTargetSelect(coordinator, entry)])


class ChargeTargetSelect(CoordinatorEntity, RestoreEntity, SelectEntity):
    """Target SOC for the next charge. "Automatik" follows the plan."""

    _attr_has_entity_name = True
    _attr_name = "Ladeziel"
    _attr_icon = "mdi:battery-charging-high"
    _attr_options = [OPTION_AUTO, *TARGET_OPTIONS]

    def __init__(
        self, coordinator: BatteryStorageCoordinator, entry: ConfigEntry
    ) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_charge_target"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Battery Storage Manager",
            "manufacturer": "Custom",
            "model": "Battery Storage Manager",
            "sw_version": "1.0.0",
        }

    @property
    def current_option(self) -> str:
        """Return the active target."""
        target = self.coordinator._charge_target_soc
        return OPTION_AUTO if target is None else f"{target:.0f} %"

    @property
    def extra_state_attributes(self) -> dict:
        """Expose validity, also used to restore after a restart."""
        until = self.coordinator._charge_target_until
        deadline = self.coordinator._charge_target_deadline
        return {
            "gueltig_bis": until.isoformat() if until else None,
            "laden_bis": deadline.isoformat() if deadline else None,
        }

    async def async_select_option(self, option: str) -> None:
        """Apply the user's choice and replan."""
        self.coordinator.set_charge_target(_parse_option(option))
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_added_to_hass(self) -> None:
        """Restore a target that is still valid."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None or last.state not in TARGET_OPTIONS:
            return
        until = _parse_time(last.attributes.get("gueltig_bis"))
        if until is None:
            return
        # An expired target is dropped by the coordinator on the next refresh.
        self.coordinator.set_charge_target(
            _parse_option(last.state),
            until,
            _parse_time(last.attributes.get("laden_bis")),
        )
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()


def _parse_time(value: str | None) -> datetime | None:
    """Parse a stored timestamp, ``None`` if missing or invalid."""
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _parse_option(option: str) -> float | None:
    """Convert an option label to a SOC, ``None`` for automatic."""
    return None if option == OPTION_AUTO else float(option.split()[0])
