"""Whether the car is on a trip, whether the dongle is tracking it live, and
whether the car's check engine light is on (OBD)."""

from __future__ import annotations

from datetime import datetime
from typing import override

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from . import CompactGpsConfigEntry
from .entity import CompactGpsEntity

# Nothing is polled or sent: entities update from the dongle's batches.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CompactGpsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The moving and live tracking sensors."""
    async_add_entities(
        [
            CompactGpsMoving(entry, "moving"),
            CompactGpsLiveTracking(entry, "live_tracking"),
        ]
    )
    entry.async_on_unload(
        entry.runtime_data.async_when_vehicle(
            lambda: async_add_entities([CompactGpsCheckEngine(entry, "check_engine")])
        )
    )


class CompactGpsMoving(CompactGpsEntity, BinarySensorEntity):
    """On from a trip's start to its stop, as the dongle decides them."""

    _attr_device_class = BinarySensorDeviceClass.MOVING
    _attr_translation_key = "moving"

    @property
    @override
    def is_on(self) -> bool | None:
        """Whether a trip is under way."""
        return self.device.moving


class CompactGpsCheckEngine(CompactGpsEntity, BinarySensorEntity):
    """The check engine light (MIL), as of the newest trip's stop that read
    it: on if any of the car's modules has it on."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "check_engine"

    @property
    @override
    def is_on(self) -> bool | None:
        """Whether the light is on."""
        return self.device.vehicle.check_engine if self.device.vehicle else None


class CompactGpsLiveTracking(CompactGpsEntity, BinarySensorEntity):
    """On while the dongle streams a trip: on a trip, with a batch arriving at
    least every few minutes. Off when parked or asleep, and when a trip's
    batches stop coming (out of coverage, unplugged). Whether a quiet dongle is
    late is the Next report due sensor's: overdue once that time has passed
    with no newer Last report. Costs the dongle nothing."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "live_tracking"
    _kept_when_overdue = True
    _unsub_timer: CALLBACK_TYPE | None = None

    @property
    @override
    def is_on(self) -> bool:
        """Whether the dongle is reporting a trip live."""
        until = self.device.live_until
        return until is not None and dt_util.utcnow() < until

    @override
    async def async_added_to_hass(self) -> None:
        """Turn off on time even when nothing arrives."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.async_add_listener(self._schedule))
        self.async_on_remove(self._cancel)
        self._schedule()

    @callback
    def _cancel(self) -> None:
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    @callback
    def _schedule(self) -> None:
        self._cancel()
        until = self.device.live_until
        if until is not None and until > dt_util.utcnow():
            self._unsub_timer = async_track_point_in_utc_time(
                self.hass, self._quiet, until
            )

    @callback
    def _quiet(self, now: datetime) -> None:
        self._unsub_timer = None
        # A batch of repeats alone tells no listener, but it's a sign of life
        # too: still on then, until it's quiet for as long again.
        self._schedule()
        self.async_write_ha_state()
