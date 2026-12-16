"""What Home Assistant knows about one dongle, kept up to date by its webhook."""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .compact import Record
from .const import (
    AWAKE_SILENCE,
    DEFAULT_MODEL,
    DOMAIN,
    EVENT_IMPACT,
    EVENT_ROLLOVER,
    EVENT_TRIP_STARTED,
    EVENT_TRIP_STOPPED,
    HELD_FOR_LOG,
    KNOWN_REQUESTS,
    LIVE_WINDOW,
    MANUFACTURERS,
    REQUEST_UPDATE,
    REQUEST_UPDATE_WIFI,
    REQUEST_UPLOAD_LOG,
    REQUESTS_ONCE,
    REQUESTS_UPDATE,
    SLEEP_GRACE,
    UNAVAILABLE_AFTER,
)

if TYPE_CHECKING:
    from .firmware import FirmwareStore

_LOGGER = logging.getLogger(__name__)


def _when(
    ready: bool, waiting: list[CALLBACK_TYPE], add_entities: CALLBACK_TYPE
) -> CALLBACK_TYPE:
    """Call add_entities now when ready, else keep it in waiting (called by
    the batch that makes it ready). Returns a cancel."""
    if ready:
        add_entities()
        return lambda: None
    waiting.append(add_entities)

    def cancel() -> None:
        if add_entities in waiting:
            waiting.remove(add_entities)

    return cancel


def freematics_id(mac: str) -> str:
    """The 8-character device ID Freematics' own firmware (telelogger) shows
    and reports, from the ESP32's factory MAC address (its genDeviceID()): the
    last five bytes, five bits a character, with B, D, I and O replaced by W, X,
    Y and Z. The dongle has no serial number of its own."""
    seed = int.from_bytes(bytes.fromhex(mac.replace(":", ""))[1:6], "little")
    out = []
    for _ in range(8):
        x, seed = seed & 0x1F, seed >> 5
        char = str(x) if x < 10 else chr(ord("A") + x - 10)
        out.append({"B": "W", "D": "X", "I": "Y", "O": "Z"}.get(char, char))
    return "".join(out)


STORAGE_VERSION = 1
SAVE_DELAY = 30  # seconds: batches close together are written once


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
    check_engine: bool | None = None
    fault_count: int | None = None
    fault_codes: list[str] = field(default_factory=list)
    pending_codes: list[str] | None = None  # None until a reading asks for them
    permanent_codes: list[str] | None = None  # the same (service 0A)
    make_codes: list[str] | None = None  # the same, from the make's own request
    vin: str | None = None

    @property
    def all_codes(self) -> list[str] | None:
        """Every code from every list, once each; None until any was read."""
        lists = (self.pending_codes, self.permanent_codes, self.make_codes)
        if self.fault_count is None and all(codes is None for codes in lists):
            return None
        return sorted(set(self.fault_codes).union(*(codes or [] for codes in lists)))

    def take(self, record: Record) -> bool:
        """Take a record's values; returns whether it had any."""
        taken = False
        for name in ("fuel_level", "ev_battery", "check_engine", "vin"):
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
        if record.make_codes is not None:
            self.make_codes = record.make_codes.split()
            taken = True
        return taken


def manufacturer(model: str | None) -> str | None:
    """The device's maker, when its model says (a Freematics ONE+ reports
    "ONE+ Model B")."""
    for start, maker in MANUFACTURERS.items():
        if model and model.startswith(start):
            return maker
    return None


class CompactGpsDevice:
    """The latest state of one dongle, restored across restarts.

    Records arrive in time order. Home Assistant keeps no back-dated states,
    so each batch moves the device to its newest record; trip starts and stops
    within it become events carrying their own times.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str, name: str = "") -> None:
        self._name = name
        self._hass = hass
        self._entry_id = entry_id
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}"
        )
        self.last_time = 0  # Unix time of the newest record taken
        # Unix time of the newest trip start taken: a start can be dated
        # before records already taken (below), and is taken only once.
        self.last_start = 0
        self.position: Position | None = None
        self.position_time: datetime | None = None
        self.moving: bool | None = None
        self.battery_v: float | None = None
        self.temperature: int | None = None
        self.signal: int | None = None
        self.cellular_bytes: int | None = None
        # The dongle said, before sleeping, it reports again by then (Unix time)
        self.sleeping_until: int | None = None
        # What the dongle says it is, once per boot
        self.model: str | None = None
        self.firmware: str | None = None
        # The running firmware image's ID (only from dongles that take updates)
        self.image: str | None = None
        # The firmware image uploaded for it (set up by the entry)
        self.updates: FirmwareStore | None = None
        # Its MAC address: the connection that links this device with the
        # ESPHome integration's device for the same dongle
        self.mac: str | None = None
        self.trip: Trip | None = None
        self.last_trip: TripSummary | None = None
        # None until the dongle sends a vehicle value (only with obd-read.yaml)
        self.vehicle: Vehicle | None = None
        self._vehicle_waiting: list[CALLBACK_TYPE] = []
        self._image_waiting: list[CALLBACK_TYPE] = []
        self.batches = 0
        self.records = 0
        self.repeats = 0
        self.last_sequence: int | None = None
        self.sequence_gaps = 0
        self.kinds: Counter[str] = Counter()
        self.last_batch: BatchInfo | None = None
        # Requests waiting for the dongle's next batch (const.py: REQUEST_*)
        self.requests: set[str] = set()
        # How log uploads went since Home Assistant started (diagnostics)
        self.upload: dict[str, Any] = {}
        self._unsaved = False
        self._update_listeners: set[CALLBACK_TYPE] = set()
        self._event_listeners: set[Callable[[DeviceEvent], None]] = set()
        self._unavailable_logged = False
        self._unsub_unavailable: CALLBACK_TYPE | None = None

    @property
    def last_report(self) -> datetime | None:
        """When the dongle recorded its newest record."""
        return datetime.fromtimestamp(self.last_time, UTC) if self.last_time else None

    @property
    def live_until(self) -> datetime | None:
        """While on a trip, when the dongle stops counting as reporting live
        unless another batch arrives (None: not on a trip, or no batch since
        Home Assistant started)."""
        if not self.moving or self.last_batch is None:
            return None
        return self.last_batch.received + timedelta(seconds=LIVE_WINDOW)

    @property
    def report_due(self) -> datetime | None:
        """When the dongle should have reported again by (None: no report yet)."""
        if not self.last_time:
            return None
        if self.sleeping_until is not None:
            due = self.sleeping_until + SLEEP_GRACE
        else:
            due = self.last_time + AWAKE_SILENCE
        return datetime.fromtimestamp(due, UTC)

    @property
    def unavailable_from(self) -> datetime | None:
        """When the dongle's values go unavailable unless it reports first: a
        day past its next report due (None: no report yet)."""
        due = self.report_due
        return due + timedelta(seconds=UNAVAILABLE_AFTER) if due else None

    @property
    def available(self) -> bool:
        """Whether the dongle's values are recent enough to show."""
        until = self.unavailable_from
        return until is None or dt_util.utcnow() < until

    @callback
    def async_start(self) -> None:
        """Start watching for a dongle gone quiet for too long."""
        self._schedule_unavailable()

    @callback
    def async_stop(self) -> None:
        """Stop the watch (the entry is unloading)."""
        if self._unsub_unavailable is not None:
            self._unsub_unavailable()
            self._unsub_unavailable = None

    @callback
    def _schedule_unavailable(self) -> None:
        self.async_stop()
        if self.available:
            self._unavailable_logged = False
            if (until := self.unavailable_from) is not None:
                self._unsub_unavailable = async_track_point_in_utc_time(
                    self._hass, self._went_unavailable, until
                )
        elif not self._unavailable_logged:
            self._log_unavailable()

    @callback
    def _went_unavailable(self, now: datetime) -> None:
        self._unsub_unavailable = None
        self._log_unavailable()
        for update in list(self._update_listeners):
            update()

    @callback
    def _log_unavailable(self) -> None:
        self._unavailable_logged = True
        _LOGGER.info(
            "%s hasn't reported since %s, a day past when it was due: its "
            "entities are unavailable until it reports again",
            self._name,
            self.last_report,
        )

    async def async_load(self) -> None:
        """Restore what was known before Home Assistant restarted."""
        data = await self._store.async_load()
        if not data:
            return
        self.last_time = data.get("last_time", 0)
        self.last_start = data.get("last_start", 0)
        if (position := data.get("position")) is not None:
            self.position = Position(**position)
        if (position_time := data.get("position_time")) is not None:
            self.position_time = datetime.fromtimestamp(position_time, UTC)
        self.moving = data.get("moving")
        self.battery_v = data.get("battery_v")
        self.temperature = data.get("temperature")
        self.signal = data.get("signal")
        self.cellular_bytes = data.get("cellular_bytes")
        self.sleeping_until = data.get("sleeping_until")
        self.model = data.get("model")
        self.firmware = data.get("firmware")
        self.image = data.get("image")
        self.mac = data.get("mac")
        if (trip := data.get("trip")) is not None:
            self.trip = Trip(**trip)
        if (last_trip := data.get("last_trip")) is not None:
            self.last_trip = TripSummary(**last_trip)
        if vehicle := data.get("vehicle"):
            self.vehicle = Vehicle(**vehicle)
        # A request this version no longer has is dropped, not sent forever.
        self.requests = set(data.get("requests", [])) & KNOWN_REQUESTS

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "last_time": self.last_time,
            "last_start": self.last_start,
            "position": asdict(self.position) if self.position else None,
            "position_time": (
                self.position_time.timestamp() if self.position_time else None
            ),
            "moving": self.moving,
            "battery_v": self.battery_v,
            "temperature": self.temperature,
            "signal": self.signal,
            "cellular_bytes": self.cellular_bytes,
            "sleeping_until": self.sleeping_until,
            "model": self.model,
            "firmware": self.firmware,
            "image": self.image,
            "mac": self.mac,
            "trip": asdict(self.trip) if self.trip else None,
            "last_trip": asdict(self.last_trip) if self.last_trip else None,
            "vehicle": asdict(self.vehicle) if self.vehicle else None,
            "requests": sorted(self.requests),
        }

    @callback
    def async_when_vehicle(self, add_entities: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call add_entities once the dongle has sent a vehicle value: at once
        if it has, else with the first batch that has one. Dongles without the
        OBD package get no vehicle entities. Returns a cancel."""
        return _when(self.vehicle is not None, self._vehicle_waiting, add_entities)

    @callback
    def async_when_image(self, add_entities: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """The same once the dongle has reported its running firmware image:
        dongles without the firmware update package get no update entity."""
        return _when(self.image is not None, self._image_waiting, add_entities)

    @callback
    def async_add_listener(self, update: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call update after each batch; returns the remover."""
        self._update_listeners.add(update)
        return lambda: self._update_listeners.discard(update)

    @callback
    def async_add_event_listener(
        self, listener: Callable[[DeviceEvent], None]
    ) -> CALLBACK_TYPE:
        """Call listener with each trip start and stop and each impact; returns
        the remover."""
        self._event_listeners.add(listener)
        return lambda: self._event_listeners.discard(listener)

    @callback
    def async_set_request(self, request: str, waiting: bool) -> None:
        """Make a request wait for the dongle's next batch, or withdraw it."""
        if (request in self.requests) == waiting:
            return
        if waiting:
            self.requests.add(request)
        else:
            self.requests.discard(request)
        _LOGGER.debug(
            "%s: request %s %s",
            self._name,
            request,
            "waits for the next batch" if waiting else "withdrawn",
        )
        self._changed()

    @callback
    def async_request_update(self, over_cellular: bool | None) -> None:
        """Ask the dongle to install the uploaded image, over any network or
        over Wi-Fi only; None withdraws the request."""
        if over_cellular is None:
            letter = None
        else:
            letter = REQUEST_UPDATE if over_cellular else REQUEST_UPDATE_WIFI
        if self.requests & REQUESTS_UPDATE == ({letter} if letter else set()):
            return
        self.requests -= REQUESTS_UPDATE
        if letter:
            self.requests.add(letter)
            _LOGGER.info(
                "%s: firmware update waits for the dongle (%s)",
                self._name,
                "any network" if over_cellular else "Wi-Fi only",
            )
        else:
            _LOGGER.info("%s: firmware update withdrawn", self._name)
        self._changed()

    @property
    def update_waiting(self) -> bool:
        """Whether an install waits for the dongle."""
        return bool(self.requests & REQUESTS_UPDATE)

    @callback
    def async_firmware_changed(self) -> None:
        """The uploaded image changed: update the entities."""
        for update in list(self._update_listeners):
            update()

    @callback
    def async_answer(self) -> str:
        """The answer to a batch just taken: the requests waiting, as letters.

        Stay awake, clear log and restart are sent once: the dongle acts on
        the answer it gets (one it missed sends the batch again, without the
        request). Asked together, they go in order: the log upload first
        (clear and restart wait until the log has arrived), then the clear,
        then the restart (the dongle restarts two seconds after the answer);
        a firmware update waits on the dongle for an upload under way.
        """
        due = set(self.requests)
        if REQUEST_UPLOAD_LOG in due:
            due -= HELD_FOR_LOG
        answer = "".join(sorted(due))
        if sent := due & REQUESTS_ONCE:
            self.requests -= sent
            _LOGGER.info("%s was asked: %s", self._name, "".join(sorted(sent)))
            self._changed()
        return answer

    @callback
    def async_offer(self) -> str | None:
        """The answer to the dongle's request for the firmware offer, once it's
        ready to download: the letter, then "<md5> <url>" on a second line.
        None when no install waits, or the image can't be offered. Asked for
        only then, so a request waiting days for Wi-Fi costs each answer one
        letter, not the link."""
        letters = "".join(sorted(self.requests & REQUESTS_UPDATE))
        if not letters or self.updates is None:
            return None
        if (line := self.updates.offer()) is None:
            return None
        _LOGGER.info("%s asked for its firmware update: offered", self._name)
        return f"{letters}\n{line}"

    @callback
    def async_check_installed(self) -> None:
        """If the dongle runs the uploaded image, its install no longer
        waits, and the image is deleted (it's served for nothing else). On each
        report of the running image, and when the entry loads (the image may
        have been installed while an older version of this code ran)."""
        updates = self.updates
        if (
            updates is None
            or updates.image is None
            or not updates.image.runs_on(self.image)
        ):
            return
        if self.update_waiting:
            self.requests -= REQUESTS_UPDATE
            _LOGGER.info(
                "%s runs its firmware update (%s)", self._name, updates.image.label
            )
        self._hass.async_create_task(self._async_delete_image(updates))

    async def _async_delete_image(self, updates: FirmwareStore) -> None:
        await updates.async_remove()
        self.async_firmware_changed()

    @callback
    def _changed(self) -> None:
        self._unsaved = True
        self._store.async_delay_save(self._data_to_save, SAVE_DELAY)
        for update in list(self._update_listeners):
            update()

    @callback
    def async_apply(self, sequence: int, records: list[Record], size: int = 0) -> int:
        """Take a batch; returns how many of its records were new."""
        received = dt_util.utcnow()
        self.batches += 1
        if (
            self.last_sequence is not None
            and sequence != (self.last_sequence + 1) & 0xFFFF
        ):
            # A post that never arrived, or the dongle restarted (which picks
            # a new random sequence).
            self.sequence_gaps += 1
            _LOGGER.debug(
                "%s: batch %d after %d: a batch went missing or the dongle restarted",
                self._name,
                sequence,
                self.last_sequence,
            )
        self.last_sequence = sequence
        _LOGGER.debug(
            "%s: batch %d, %d records in %d bytes",
            self._name,
            sequence,
            len(records),
            size,
        )
        events: list[DeviceEvent] = []
        identity_changed = False
        vehicle_found = False
        image_found = False
        taken = 0
        for record in records:
            # A trip's start is dated when the car started moving, which can
            # be before a record the dongle sent while its GPS was still
            # finding a fix (a heartbeat on waking): it's still news, once.
            # Likewise a stop dated at the trip's last fix at moving speed,
            # reported after a restart: the car parked, then the power went.
            late_trip = record.time <= self.last_time and (
                (record.kind == "start" and record.time > self.last_start)
                or (
                    record.kind == "stop"
                    and self.trip is not None
                    and record.time >= self.trip.start
                )
            )
            if record.time <= self.last_time and not late_trip:
                # Sent again because the dongle missed our answer.
                self.repeats += 1
                _LOGGER.debug("%s: repeat of %s, skipped", self._name, record)
                continue
            taken += 1
            self.kinds[record.kind] += 1
            when = datetime.fromtimestamp(record.time, UTC)
            _LOGGER.debug(
                "%s: %s, %d s old: %s",
                self._name,
                when.isoformat(),
                int((received - when).total_seconds()),
                record,
            )
            if late_trip:
                # Only the trip: the rest describes an earlier moment than
                # what's shown now.
                self._trip_record(record, when, events)
                continue
            self.last_time = record.time
            if record.latitude is not None and record.longitude is not None:
                self.position = Position(
                    latitude=record.latitude,
                    longitude=record.longitude,
                    speed_kmh=record.speed_kmh or 0,
                    course=record.course or 0,
                    satellites=record.satellites or 0,
                    hdop=record.hdop or 0.0,
                    altitude=record.altitude,
                )
                self.position_time = when
            if record.battery_v is not None:
                self.battery_v = record.battery_v
            if record.temperature is not None:
                self.temperature = record.temperature
            if record.signal is not None:
                self.signal = record.signal
            if record.cellular_bytes is not None:
                self.cellular_bytes = record.cellular_bytes
            if record.model is not None and record.model != self.model:
                self.model = record.model
                identity_changed = True
            if record.firmware is not None and record.firmware != self.firmware:
                self.firmware = record.firmware
                identity_changed = True
            if record.image is not None:
                image_found |= self.image is None
                self.image = record.image
                self.async_check_installed()
            if record.mac is not None and record.mac != self.mac:
                self.mac = record.mac
                identity_changed = True
            # Only the newest record says whether the dongle is asleep now.
            self.sleeping_until = (
                record.time + record.next_report_min * 60
                if record.next_report_min
                else None
            )
            self._trip_record(record, when, events)
            vehicle = self.vehicle or Vehicle()
            if vehicle.take(record) and self.vehicle is None:
                self.vehicle = vehicle
                vehicle_found = True
            # A crash (an older dongle's impact: its peak alone), and a rollover
            crash = {"peak_g": record.impact_g, "delta_v_kmh": record.crash_kmh}
            for event_type, happened in (
                (EVENT_IMPACT, record.impact_g is not None),
                (EVENT_ROLLOVER, record.rollover),
            ):
                if happened:
                    events.append(
                        DeviceEvent(
                            event_type,
                            when,
                            record.latitude,
                            record.longitude,
                            crash if event_type == EVENT_IMPACT else {},
                        )
                    )
        self.records += taken
        self.last_batch = BatchInfo(
            received=received,
            sequence=sequence,
            size=size,
            records=len(records),
            taken=taken,
            delay_s=(int(received.timestamp() - self.last_time) if taken else None),
        )
        if not taken:
            return 0
        self._unsaved = True
        self._store.async_delay_save(self._data_to_save, SAVE_DELAY)
        if self._unavailable_logged:
            _LOGGER.info("%s is reporting again", self._name)
        self._schedule_unavailable()
        if identity_changed:
            self._update_device_registry()
        if vehicle_found:
            waiting, self._vehicle_waiting = self._vehicle_waiting, []
            for add_entities in waiting:
                add_entities()
        if image_found:
            waiting, self._image_waiting = self._image_waiting, []
            for add_entities in waiting:
                add_entities()
        for event in events:
            for event_listener in list(self._event_listeners):
                event_listener(event)
        for update in list(self._update_listeners):
            update()
        return taken

    def _trip_record(
        self, record: Record, when: datetime, events: list[DeviceEvent]
    ) -> None:
        """Follow trips: their starts and stops, and what they add up to."""
        if record.kind == "start":
            self._end_trip_without_stop(events)
            self.moving = True
            self.last_start = max(self.last_start, record.time)
            self.trip = Trip(start=record.time)
            if record.latitude is None and self.position is not None:
                # Dated before the GPS had a fix: the car was still where it
                # was parked, the last position known.
                self.trip.latitude = self.position.latitude
                self.trip.longitude = self.position.longitude
            self.trip.add(record)
            events.append(
                DeviceEvent(
                    EVENT_TRIP_STARTED,
                    when,
                    self.trip.latitude,
                    self.trip.longitude,
                    {},
                )
            )
        elif record.kind == "stop":
            self.moving = False
            data: dict[str, Any] = {}
            if self.trip is not None:
                self.trip.add(record)
                self.last_trip = self.trip.summary(
                    record.time, record.trip_distance_m, record.trip_max_speed_kmh
                )
                data = asdict(self.last_trip)
            self.trip = None
            events.append(self._event(EVENT_TRIP_STOPPED, when, record, data))
        elif record.kind == "heartbeat":
            # A heartbeat comes only from a parked dongle
            self.moving = False
            self._end_trip_without_stop(events)
        else:
            self.moving = True
            if self.trip is not None:
                self.trip.add(record)

    def _update_device_registry(self) -> None:
        """Show the model, firmware, MAC address and serial number the dongle
        reported on its device; the MAC address links it with the ESPHome
        device."""
        registry = dr.async_get(self._hass)
        if device := registry.async_get_device_by_identifier(
            (DOMAIN, self._entry_id), self._entry_id
        ):
            registry.async_update_device(
                device.id,
                model=self.model or DEFAULT_MODEL,
                manufacturer=manufacturer(self.model),
                sw_version=self.firmware,
                serial_number=freematics_id(self.mac) if self.mac else None,
                new_connections=self.connections(),
            )

    def connections(self) -> set[tuple[str, str]]:
        """The device registry connections: its MAC address, once reported."""
        if self.mac is None:
            return set()
        return {(dr.CONNECTION_NETWORK_MAC, dr.format_mac(self.mac))}

    def _end_trip_without_stop(self, events: list[DeviceEvent]) -> None:
        """End a trip whose stop never came, at its last record.

        A dongle that restarts on a trip (unplugged, or a crash) forgets it:
        its next record is a heartbeat or another trip's start, never the stop.
        """
        if self.trip is None:
            return
        _LOGGER.debug(
            "%s: the trip's stop never came; ending it at its last record",
            self._name,
        )
        end = self.trip.end
        self.last_trip = self.trip.summary(end)
        events.append(
            DeviceEvent(
                EVENT_TRIP_STOPPED,
                datetime.fromtimestamp(end, UTC),
                self.trip.latitude,
                self.trip.longitude,
                {**asdict(self.last_trip), "stop_missed": True},
            )
        )
        self.trip = None

    @staticmethod
    def _event(
        event_type: str, when: datetime, record: Record, data: dict[str, Any]
    ) -> DeviceEvent:
        return DeviceEvent(event_type, when, record.latitude, record.longitude, data)

    async def async_save(self) -> None:
        """Write what's new now (the entry is unloading or reloading)."""
        if self._unsaved:
            await self._store.async_save(self._data_to_save())
            self._unsaved = False

    async def async_remove(self) -> None:
        """Forget the stored state (the entry was deleted)."""
        await self._store.async_remove()
