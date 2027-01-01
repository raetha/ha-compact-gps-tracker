#!/usr/bin/env python3
"""A reference sender for Compact GPS Tracker's webhook (docs/protocol.md).

Encodes records into a compact batch, base64-encodes it and posts it, as a
tracker would. Standard library only, so it runs anywhere Python 3.10+ does: a
template for another device's firmware, or a way to try the integration
without hardware:

    python3 scripts/compact_sender.py <webhook URL> <latitude> <longitude>

posts a heartbeat at that position, now. The ESPHome encoder this format comes
from is components/compact_gps_uplink/compact.h in raetha/esphome-freematics.
"""

from __future__ import annotations

import base64
import sys
import time
import urllib.request
from dataclasses import dataclass, field

VERSION = 1
KINDS = {"fix": 0, "start": 1, "stop": 2, "heartbeat": 3}
POSITION, ALTITUDE, BATTERY, EXTRAS = 0x04, 0x08, 0x10, 0x20
# An extra's tag: its id in the low 6 bits, its value's size in the top 2
SIZE_1, SIZE_2, SIZE_4, SIZE_TEXT = 0x00, 0x40, 0x80, 0xC0


@dataclass
class Record:
    """One record; leave out (None) what the device doesn't have."""

    kind: str  # fix (on a trip), start, stop or heartbeat (parked)
    time: int  # Unix seconds, UTC
    latitude: float | None = None  # degrees; with longitude, speed and the rest
    longitude: float | None = None
    speed_kmh: int = 0  # 0 to 255
    course: int = 0  # degrees, 0 to 359
    satellites: int = 0
    hdop: float = 0.0  # 0 to 25.5
    altitude_m: int | None = None  # only with a position
    battery_v: float | None = None  # 0 to 25.5
    # Extras: (id, value) pairs, value an int sized by encode_extra's size
    # argument, or bytes for text
    extras: list[tuple[int, int | bytes, int]] = field(default_factory=list)


def varint(value: int) -> bytes:
    """Unsigned LEB128: 7 bits a byte, the top bit set on all but the last."""
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def zigzag(value: int) -> int:
    """Signed to unsigned, small magnitudes small: 0, -1, 1, -2 -> 0, 1, 2, 3."""
    return (value << 1) ^ (value >> 63)


def encode_extra(ident: int, value: int | bytes, size: int = 1) -> bytes:
    """An extra: size 1, 2 or 4 for an integer (little-endian; a negative one
    as two's complement), or bytes as text (a length byte first)."""
    if isinstance(value, bytes):
        if len(value) > 255:
            raise ValueError("an extra's text is at most 255 bytes")
        return bytes([SIZE_TEXT | ident, len(value)]) + value
    tag = {1: SIZE_1, 2: SIZE_2, 4: SIZE_4}[size] | ident
    return bytes([tag]) + value.to_bytes(size, "little", signed=value < 0)


def encode(records: list[Record], sequence: int) -> bytes:
    """A batch: records oldest first, each time no earlier than the one before."""
    base = records[0].time if records else int(time.time())
    out = bytearray([VERSION])
    out += (sequence & 0xFFFF).to_bytes(2, "little") + base.to_bytes(4, "little")
    last_time, lat, lon, alt = base, 0, 0, 0
    for r in records:
        if r.time < last_time:
            raise ValueError("records must be oldest first")
        flags = KINDS[r.kind]
        body = bytearray(varint(r.time - last_time))
        last_time = r.time
        if r.latitude is not None and r.longitude is not None:
            flags |= POSITION
            la, lo = round(r.latitude * 1e6), round(r.longitude * 1e6)
            body += varint(zigzag(la - lat)) + varint(zigzag(lo - lon))
            lat, lon = la, lo
            body += bytes(
                [
                    min(max(r.speed_kmh, 0), 255),
                    (r.course % 360) // 2,
                    min(max(r.satellites, 0), 255),
                    min(round(r.hdop * 10), 255),
                ]
            )
            if r.altitude_m is not None:
                flags |= ALTITUDE
                body += varint(zigzag(r.altitude_m - alt))
                alt = r.altitude_m
        if r.battery_v is not None:
            flags |= BATTERY
            body.append(min(round(r.battery_v * 10), 255))
        if r.extras:
            flags |= EXTRAS
            body.append(len(r.extras))
            for ident, value, size in r.extras:
                body += encode_extra(ident, value, size)
        out.append(flags)
        out += body
    return bytes(out)


def post(url: str, batch: bytes, timeout: float = 30) -> str:
    """Post a batch; returns the answer's text: "" or a letter per request the
    integration has waiting (docs/protocol.md). Raises on anything but 202,
    200 included (Home Assistant's answer for a webhook it doesn't know, or
    hasn't loaded yet): keep the records and send them again later (repeats
    are dropped)."""
    request = urllib.request.Request(
        url,
        data=base64.b64encode(batch),
        headers={"Content-Type": "text/plain"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        if response.status != 202:
            raise OSError(f"not taken: HTTP {response.status}")
        answer: bytes = response.read()
        return answer.decode("ascii", "replace")


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    url, latitude, longitude = argv[1], float(argv[2]), float(argv[3])
    record = Record(
        "heartbeat",
        int(time.time()),
        latitude,
        longitude,
        satellites=8,
        hdop=1.0,
        # The device's model and firmware version, which name it in Home Assistant
        extras=[(5, b"Example tracker", 1), (6, b"0.1", 1)],
    )
    answer = post(url, encode([record], sequence=int(time.time()) & 0xFFFF))
    print(f"Taken; requests waiting: {answer or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
