"""The values kept for one dongle: its position, trips, events and vehicle."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any

from .compact import Record


def restore[T](cls: type[T], saved: dict[str, Any]) -> T:
    """A data class from what an earlier version saved: values it no longer
    has are left out (a removed sensor's), ones it didn't have yet take their
    defaults."""
    known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return cls(**{key: value for key, value in saved.items() if key in known})


@dataclass
class Position:
    """The newest position a dongle reported."""

    latitude: float
    longitude: float
    speed_kmh: int
    course: int
    satellites: int
    hdop: float
    altitude: int | None


@dataclass
class TripSummary:
    """A trip's totals: the dongle's own, or what its records add up to."""

    distance_km: float
    duration_min: float
    max_speed_kmh: int
    average_speed_kmh: float | None  # None for a trip of no time


@dataclass
class Trip:
    """A trip under way: what's been added up since its start."""

    start: int  # Unix time
    end: int = 0  # Unix time of the last record added
    distance_m: float = 0.0
    max_speed_kmh: int = 0
    latitude: float | None = None  # the last point
    longitude: float | None = None

    def add(self, record: Record) -> None:
        """Add a record's leg from the last point."""
        self.end = max(self.end, record.time)
        if record.latitude is None or record.longitude is None:
            return
        if self.latitude is not None and self.longitude is not None:
            self.distance_m += _metres(
                self.latitude, self.longitude, record.latitude, record.longitude
            )
        self.latitude, self.longitude = record.latitude, record.longitude
        self.max_speed_kmh = max(self.max_speed_kmh, record.speed_kmh or 0)

    def summary(
        self,
        end: int,
        distance_m: float | None = None,
        max_speed_kmh: int | None = None,
    ) -> TripSummary:
        """The trip, ending at end (Unix time).

        The dongle's own totals, from every GPS fix, replace what the records
        received add up to (only the start and stop, when it sends no fixes
        while driving).
        """
        seconds = max(0, end - self.start)
        if distance_m is None:
            distance_m = self.distance_m
        if max_speed_kmh is None:
            max_speed_kmh = self.max_speed_kmh
        return TripSummary(
            distance_km=round(distance_m / 1000, 2),
            duration_min=round(seconds / 60, 1),
            max_speed_kmh=max_speed_kmh,
            average_speed_kmh=(
                round(distance_m / seconds * 3.6, 1) if seconds else None
            ),
        )


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(a))


@dataclass
class DeviceEvent:
    """A trip start or stop, or an impact, with the time the dongle recorded it."""

    event_type: str
    time: datetime
    latitude: float | None
    longitude: float | None
    data: dict[str, Any]


@dataclass
class BatchInfo:
    """The newest batch, for diagnostics: no coordinates."""

    received: datetime
    sequence: int
    size: int  # bytes of base64 text
    records: int
    taken: int
    delay_s: int | None  # from the newest record taken to its arrival


@dataclass
class Vehicle:
    """The car's own values (OBD), from the newest trip's stop that had them."""

    fuel_level: int | None = None  # %
    ev_battery: int | None = None  # hybrid or EV battery, %
    odometer_km: float | None = None
    outside_temperature: int | None = None  # deg C
    check_engine: bool | None = None
    fault_count: int | None = None
    fault_codes: list[str] = field(default_factory=list)
    pending_codes: list[str] | None = None  # None until a reading asks for them
    permanent_codes: list[str] | None = None  # the same (service 0A)
    vin: str | None = None

    @property
    def all_codes(self) -> list[str] | None:
        """Every code from every list, once each; None until any was read."""
        lists = (self.pending_codes, self.permanent_codes)
        if self.fault_count is None and all(codes is None for codes in lists):
            return None
        return sorted(set(self.fault_codes).union(*(codes or [] for codes in lists)))

    def take(self, record: Record) -> bool:
        """Take a record's values; returns whether it had any."""
        taken = False
        for name in (
            "fuel_level",
            "ev_battery",
            "outside_temperature",
            "check_engine",
            "vin",
        ):
            if (value := getattr(record, name)) is not None:
                setattr(self, name, value)
                taken = True
        if record.odometer_m is not None:
            self.odometer_km = record.odometer_m / 1000
            taken = True
        if record.fault_count is not None:
            self.fault_count = record.fault_count
            # The codes ride only on a trip's stop record: a count without them
            # (a start, a heartbeat) keeps the last ones, unless it's none
            if record.fault_codes is not None:
                self.fault_codes = record.fault_codes.split()
            elif record.fault_count == 0:
                self.fault_codes = []
            taken = True
        if record.pending_codes is not None:
            self.pending_codes = record.pending_codes.split()
            taken = True
        if record.permanent_codes is not None:
            self.permanent_codes = record.permanent_codes.split()
            taken = True
        return taken
