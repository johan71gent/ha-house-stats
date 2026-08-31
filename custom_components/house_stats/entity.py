"""Base entity with the write throttle.

All House Stats entities limit their state writes to one per
``coordinator.write_interval_s`` (default 60 s): motion events arrive per second and the
"today" counters change constantly, which would otherwise flood the recorder. Fan-outs
with ``coordinator.force_write`` (finished cycle, running flip, midnight, reset) bypass
the throttle. The underlying ledgers are always current; only the state machine write is
rate-limited.
"""

from __future__ import annotations

from datetime import datetime

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HouseStatsCoordinator


class HouseStatsEntity(CoordinatorEntity[HouseStatsCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: HouseStatsCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._last_write_at: datetime | None = None
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=coordinator.entry.title,
            manufacturer="House Stats",
            model="Behavioural statistics",
            entry_type=DeviceEntryType.SERVICE,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        now = self.coordinator.data
        if not self.coordinator.force_write and now is not None:
            last = self._last_write_at
            if (
                last is not None
                and (now - last).total_seconds() < self.coordinator.write_interval_s
            ):
                return
        self._last_write_at = now
        super()._handle_coordinator_update()


class ApplianceEntity(HouseStatsEntity):
    """Entity that belongs to one appliance subentry (its own device)."""

    def __init__(
        self, coordinator: HouseStatsCoordinator, subentry_id: str, name: str, key: str
    ) -> None:
        super().__init__(coordinator, f"{subentry_id}_{key}")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry_id)},
            name=name,
            manufacturer="House Stats",
            model="Appliance cycle tracking",
            entry_type=DeviceEntryType.SERVICE,
        )
