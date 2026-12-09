"""The base entity: one device per dongle, updated after each batch."""

from __future__ import annotations

from typing import override

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from . import CompactGpsConfigEntry
from .const import DEFAULT_MODEL, DOMAIN
from .device import CompactGpsDevice, manufacturer


class CompactGpsEntity(Entity):
    """An entity of one dongle."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # Stays available when the dongle is long overdue: the entities about the
    # reporting itself (that's what they're for) and the location (where it
    # last was stays worth knowing, perhaps months later).
    _kept_when_overdue = False

    def __init__(self, entry: CompactGpsConfigEntry, key: str) -> None:
        self.device: CompactGpsDevice = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=manufacturer(self.device.model),
            model=self.device.model or DEFAULT_MODEL,
            sw_version=self.device.firmware,
            connections=self.device.connections(),
        )

    @property
    @override
    def available(self) -> bool:
        """Unavailable once the dongle is a day past its next report due."""
        return super().available and (self._kept_when_overdue or self.device.available)

    @override
    async def async_added_to_hass(self) -> None:
        """Update with each batch."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.async_add_listener(self.async_write_ha_state))
