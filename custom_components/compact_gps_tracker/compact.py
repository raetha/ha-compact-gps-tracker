"""The compact batches the dongles post to the webhook, as base64 text, and
the log chunks they upload when asked.

The encoder is components/compact_gps_uplink/compact.h in raetha/esphome-freematics,
whose tests carry a copy of this decoder: keep the two the same.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

VERSION = 1
KINDS = ("fix", "start", "stop", "heartbeat")
POSITION, ALTITUDE, BATTERY, EXTRAS = 0x04, 0x08, 0x10, 0x20
TEMPERATURE, SIGNAL, IMPACT, NEXT_REPORT, MODEL, FIRMWARE = 1, 2, 3, 4, 5, 6
TRIP_DISTANCE, TRIP_MAX_SPEED, MAC = 7, 8, 9
FUEL_LEVEL, EV_BATTERY, ODOMETER, CHECK_ENGINE, FAULT_COUNT = 10, 11, 12, 13, 14
VIN, FAULT_CODES, PENDING_CODES = 15, 16, 17
CRASH_SPEED, ROLLOVER = 19, 20
OUTSIDE = 24


LOG_CHUNK = 2  # a log chunk's first byte (a batch's is its version)
LOG_HEADER = 10
LOG_FRESH = 0x80  # in the file byte: an upload that starts over, not a resumed one


class CompactError(ValueError):
    """A body that isn't a valid batch or log chunk."""


@dataclass
class LogChunk:
    """Part of a log file the dongle uploads: file 0 is its current one, 1
    the one before; size is the file's size when the upload began; fresh:
    the dongle starts over rather than asking where to go on."""

    file: int
    offset: int
    size: int
    data: bytes
    fresh: bool = False


@dataclass
class Record:
    kind: str
    time: int
    latitude: float | None = None
    longitude: float | None = None
    speed_kmh: int | None = None
    course: int | None = None
    satellites: int | None = None
    hdop: float | None = None
    altitude: int | None = None
    battery_v: float | None = None
    temperature: int | None = None  # deg C
    signal: int | None = None  # dBm
    impact_g: float | None = None  # a crash's peak acceleration beyond gravity
    crash_kmh: int | None = None  # a crash's change of speed
    rollover: bool = False  # the vehicle rolled over
    cellular_bytes: int | None = None  # cellular data since power-on, once a batch
    next_report_min: int | None = None  # going to sleep: the next report within
    model: str | None = None  # the device's, once per boot
    firmware: str | None = None  # its firmware version, once per boot
    trip_distance_m: int | None = None  # a trip's stop: its distance, every fix
    trip_max_speed_kmh: int | None = None  # and its top speed
    mac: str | None = None  # its MAC address (aa:bb:cc:dd:ee:ff), once per boot
    # The vehicle's values (OBD), on a trip's stop
    fuel_level: int | None = None  # %
    ev_battery: int | None = None  # hybrid or EV battery, %
    odometer_m: int | None = None
    outside_temperature: int | None = None  # deg C
    check_engine: bool | None = None
    fault_count: int | None = None  # stored fault codes
    fault_codes: str | None = None  # space-separated, with a count above 0
    vin: str | None = None  # with the identity, again when it changes
    pending_codes: str | None = None  # space-separated, "" for none; None: not read
    permanent_codes: str | None = None  # the same, for permanent codes (service 0A)
    image: str | None = None  # the running firmware image's ID, with the identity


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if pos >= len(data) or shift > 28:
            raise CompactError("truncated or oversized varint")
        b = data[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, pos
        shift += 7


def _zigzag(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _byte(data: bytes, pos: int) -> tuple[int, int]:
    if pos >= len(data):
        raise CompactError("truncated record")
    return data[pos], pos + 1


def _extras(data: bytes, pos: int, rec: Record) -> int:
    count, pos = _byte(data, pos)
    for _ in range(count):
        tag, pos = _byte(data, pos)
        size = (1, 2, 4, 0)[tag >> 6]
        if not size:
            size, pos = _byte(data, pos)
        if pos + size > len(data):
            raise CompactError("truncated extra")
        value = data[pos : pos + size]
        pos += size
        match tag & 0x3F:
            case 1 if size == 1:
                rec.temperature = int.from_bytes(value, "little", signed=True)
            case 2 if size == 1:
                rec.signal = int.from_bytes(value, "little", signed=True)
            case 3 if size == 1:
                rec.impact_g = value[0] / 10
            case 19 if size == 1:
                rec.crash_kmh = value[0]
            case 20 if size == 1:
                rec.rollover = value[0] != 0
            case 21 if size == 4:
                rec.cellular_bytes = int.from_bytes(value, "little")
            case 4 if size == 2:
                rec.next_report_min = int.from_bytes(value, "little")
            case 5:
                rec.model = value.decode("utf-8", "replace")
            case 6:
                rec.firmware = value.decode("utf-8", "replace")
            case 7 if size == 4:
                rec.trip_distance_m = int.from_bytes(value, "little")
            case 8 if size == 1:
                rec.trip_max_speed_kmh = value[0]
            case 9 if len(value) == 6:
                rec.mac = ":".join(f"{b:02x}" for b in value)
            case 10 if size == 1:
                rec.fuel_level = value[0]
            case 11 if size == 1:
                rec.ev_battery = value[0]
            case 12 if size == 4:
                rec.odometer_m = int.from_bytes(value, "little")
            case 24 if size == 1:
                rec.outside_temperature = int.from_bytes(value, "little", signed=True)
            case 13 if size == 1:
                rec.check_engine = value[0] != 0
            case 14 if size == 1:
                rec.fault_count = value[0]
            case 15:
                rec.vin = value.decode("ascii", "replace")
            case 16:
                rec.fault_codes = value.decode("ascii", "replace")
            case 17:
                rec.pending_codes = value.decode("ascii", "replace")
            case 22:
                rec.permanent_codes = value.decode("ascii", "replace")
            case 18:
                rec.image = value.decode("ascii", "replace")
            # Others are newer than this reader: skipped.
    return pos


def decode(data: bytes) -> tuple[int, list[Record]]:
    """Return the batch's sequence number and its records, oldest first."""
    if len(data) < 7 or data[0] != VERSION:
        raise CompactError("not a version 1 batch")
    sequence = int.from_bytes(data[1:3], "little")
    time = int.from_bytes(data[3:7], "little")
    lat = lon = alt = 0
    records = []
    pos = 7
    while pos < len(data):
        flags = data[pos]
        pos += 1
        if flags & ~0x3F:
            raise CompactError(f"unknown flags {flags:#04x}")
        dt, pos = _varint(data, pos)
        time += dt
        rec = Record(kind=KINDS[flags & 0x03], time=time)
        if flags & POSITION:
            d, pos = _varint(data, pos)
            lat += _zigzag(d)
            d, pos = _varint(data, pos)
            lon += _zigzag(d)
            rec.latitude, rec.longitude = lat / 1e6, lon / 1e6
            rec.speed_kmh, pos = _byte(data, pos)
            course, pos = _byte(data, pos)
            rec.course = course * 2
            rec.satellites, pos = _byte(data, pos)
            hdop, pos = _byte(data, pos)
            rec.hdop = hdop / 10
            if flags & ALTITUDE:
                d, pos = _varint(data, pos)
                alt += _zigzag(d)
                rec.altitude = alt
        elif flags & ALTITUDE:
            raise CompactError("altitude without a position")
        if flags & BATTERY:
            battery, pos = _byte(data, pos)
            rec.battery_v = battery / 10
        if flags & EXTRAS:
            pos = _extras(data, pos, rec)
        records.append(rec)
    return sequence, records


def decode_log_chunk(data: bytes) -> LogChunk:
    """A log chunk: kind, file (0x80: fresh), offset (uint32 LE), size
    (uint32 LE), data."""
    if len(data) < LOG_HEADER or data[0] != LOG_CHUNK or data[1] & 0x7F > 1:
        raise CompactError("not a log chunk")
    return LogChunk(
        file=data[1] & 0x7F,
        fresh=bool(data[1] & LOG_FRESH),
        offset=int.from_bytes(data[2:6], "little"),
        size=int.from_bytes(data[6:10], "little"),
        data=data[LOG_HEADER:],
    )


def decode_body(body: bytes) -> tuple[int, list[Record]] | LogChunk:
    """A webhook body: a batch or a log chunk as base64 text (Home Assistant
    Cloud relays bodies as UTF-8 text, which binary wouldn't survive)."""
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as err:
        raise CompactError("not base64") from err
    if data[:1] == bytes([LOG_CHUNK]):
        return decode_log_chunk(data)
    return decode(data)
