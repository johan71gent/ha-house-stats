"""Binary sensor per appliance: is it running right now (live threshold detection)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HouseStatsConfigEntry
from .coordinator import HouseStatsCoordinator
from .core import as_utc
from .entity import ApplianceEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HouseStatsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    for subentry_id in coordinator.appliances:
        async_add_entities(
            [ApplianceRunningBinarySensor(coordinator, subentry_id)],
            config_subentry_id=subentry_id,
        )


class ApplianceRunningBinarySensor(ApplianceEntity, BinarySensorEntity):
    """On while a cycle is in progress (the dip phase still counts as running).

    A flip forces the coordinator fan-out, so warnings and automations are never delayed
    by the write throttle."""

    _attr_translation_key = "running"
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator: HouseStatsCoordinator, subentry_id: str) -> None:
        runtime = coordinator.appliances[subentry_id]
        super().__init__(coordinator, subentry_id, runtime.name, "running")
        self._subentry_id = subentry_id

    @property
    def is_on(self) -> bool:
        return self.coordinator.appliances[self._subentry_id].detector.running

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        detector = self.coordinator.appliances[self._subentry_id].detector
        return {
            "cycle_start": as_utc(detector.start).isoformat() if detector.start else None,
        }
