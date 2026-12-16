"""Speed, heading, altitude, battery voltage, temperature, the last trip, the
fix's and the cellular signal's quality, the cellular data used, and the car's
own values (OBD)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfInformation,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CompactGpsConfigEntry
from .device import CompactGpsDevice
from .entity import CompactGpsEntity


@dataclass(frozen=True, kw_only=True)
class CompactGpsSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value: Callable[[CompactGpsDevice], float | int | str | datetime | None]
    attributes: Callable[[CompactGpsDevice], dict[str, Any]] | None = None
    kept_when_overdue: bool = (
        False  # stays available when the dongle is long overdue (entity.py)
    )


SENSORS: tuple[CompactGpsSensorDescription, ...] = (
    CompactGpsSensorDescription(
        key="speed",
        translation_key="speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value=lambda d: d.position.speed_kmh if d.position else None,
    ),
    CompactGpsSensorDescription(
        key="heading",
        translation_key="heading",
        native_unit_of_measurement=DEGREE,
        value=lambda d: d.position.course if d.position else None,
    ),
    CompactGpsSensorDescription(
        key="altitude",
        translation_key="altitude",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.METERS,
        value=lambda d: d.position.altitude if d.position else None,
    ),
    CompactGpsSensorDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        value=lambda d: d.battery_v,
    ),
    CompactGpsSensorDescription(
        key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda d: d.temperature,
    ),
    CompactGpsSensorDescription(
        key="last_trip_distance",
        translation_key="last_trip_distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=1,
        value=lambda d: d.last_trip.distance_km if d.last_trip else None,
    ),
    CompactGpsSensorDescription(
        key="last_trip_duration",
        translation_key="last_trip_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value=lambda d: d.last_trip.duration_min if d.last_trip else None,
    ),
    CompactGpsSensorDescription(
        key="last_trip_max_speed",
        translation_key="last_trip_max_speed",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value=lambda d: d.last_trip.max_speed_kmh if d.last_trip else None,
    ),
    CompactGpsSensorDescription(
        key="last_trip_average_speed",
        translation_key="last_trip_average_speed",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        suggested_display_precision=0,
        value=lambda d: d.last_trip.average_speed_kmh if d.last_trip else None,
    ),
    CompactGpsSensorDescription(
        key="signal",
        translation_key="signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.signal,
    ),
    # A running total from the dongle (since its power-on): Home Assistant's
    # statistics, or a Utility Meter helper, make it a total per day or month.
    CompactGpsSensorDescription(
        key="cellular_data",
        translation_key="cellular_data",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfInformation.KILOBYTES,
        suggested_unit_of_measurement=UnitOfInformation.MEGABYTES,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: (
            d.cellular_bytes / 1000 if d.cellular_bytes is not None else None
        ),
    ),
    CompactGpsSensorDescription(
        key="satellites",
        translation_key="satellites",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.position.satellites if d.position else None,
    ),
    CompactGpsSensorDescription(
        key="hdop",
        translation_key="hdop",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda d: d.position.hdop if d.position else None,
    ),
    CompactGpsSensorDescription(
        key="last_report",
        translation_key="last_report",
        kept_when_overdue=True,
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.last_report,
    ),
    CompactGpsSensorDescription(
        key="next_report",
        translation_key="next_report",
        kept_when_overdue=True,
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.report_due,
    ),
)


# Made once the dongle has sent a vehicle value (obd-read.yaml); each comes
# from the newest trip's stop that had it.
VEHICLE_SENSORS: tuple[CompactGpsSensorDescription, ...] = (
    CompactGpsSensorDescription(
        key="fuel_level",
        translation_key="fuel_level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.vehicle.fuel_level if d.vehicle else None,
    ),
    CompactGpsSensorDescription(
        key="ev_battery",
        translation_key="ev_battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.vehicle.ev_battery if d.vehicle else None,
    ),
    CompactGpsSensorDescription(
        key="odometer",
        translation_key="odometer",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        value=lambda d: d.vehicle.odometer_km if d.vehicle else None,
    ),
    # One sensor for automations: every code the car reported, from any list.
    CompactGpsSensorDescription(
        key="all_fault_count",
        translation_key="all_fault_count",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: (
            len(codes)
            if d.vehicle and (codes := d.vehicle.all_codes) is not None
            else None
        ),
        attributes=lambda d: {
            "codes": (d.vehicle.all_codes or []) if d.vehicle else []
        },
    ),
    CompactGpsSensorDescription(
        key="fault_count",
        translation_key="fault_count",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.vehicle.fault_count if d.vehicle else None,
        attributes=lambda d: {"codes": d.vehicle.fault_codes if d.vehicle else []},
    ),
    CompactGpsSensorDescription(
        key="pending_fault_count",
        translation_key="pending_fault_count",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: (
            len(d.vehicle.pending_codes)
            if d.vehicle and d.vehicle.pending_codes is not None
            else None
        ),
        attributes=lambda d: {
            "codes": (d.vehicle.pending_codes or []) if d.vehicle else []
        },
    ),
    # Codes only the car clears, once it has seen the fault gone: what clearing
    # with a scan tool leaves, and what an emissions inspection looks at
    CompactGpsSensorDescription(
        key="permanent_fault_count",
        translation_key="permanent_fault_count",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: (
            len(d.vehicle.permanent_codes)
            if d.vehicle and d.vehicle.permanent_codes is not None
            else None
        ),
        attributes=lambda d: {
            "codes": (d.vehicle.permanent_codes or []) if d.vehicle else []
        },
    ),
    # The make's own fault-code request (a Volvo's, for now): codes from every
    # module, emissions or not, that the standard requests don't show
    CompactGpsSensorDescription(
        key="manufacturer_fault_count",
        translation_key="manufacturer_fault_count",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: (
            len(d.vehicle.make_codes)
            if d.vehicle and d.vehicle.make_codes is not None
            else None
        ),
        attributes=lambda d: {
            "codes": (d.vehicle.make_codes or []) if d.vehicle else []
        },
    ),
    CompactGpsSensorDescription(
        key="vin",
        translation_key="vin",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.vehicle.vin if d.vehicle else None,
    ),
)


# Nothing is polled or sent: entities update from the dongle's batches.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CompactGpsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The dongle's sensors."""
    async_add_entities(CompactGpsSensor(entry, description) for description in SENSORS)
    entry.async_on_unload(
        entry.runtime_data.async_when_vehicle(
            lambda: async_add_entities(
                CompactGpsSensor(entry, description) for description in VEHICLE_SENSORS
            )
        )
    )


class CompactGpsSensor(CompactGpsEntity, SensorEntity):
    """A value from the dongle's newest record."""

    entity_description: CompactGpsSensorDescription

    def __init__(
        self, entry: CompactGpsConfigEntry, description: CompactGpsSensorDescription
    ) -> None:
        super().__init__(entry, description.key)
        self.entity_description = description
        self._kept_when_overdue = description.kept_when_overdue

    @property
    @override
    def native_value(self) -> float | int | str | datetime | None:
        """The value."""
        return self.entity_description.value(self.device)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The fault codes, on the fault count."""
        if attributes := self.entity_description.attributes:
            return attributes(self.device)
        return None
