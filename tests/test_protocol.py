"""docs/protocol.md's worked example and scripts/compact_sender.py, against the
decoder: the document and the reference sender stay what the integration reads."""

from __future__ import annotations

import base64
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest

from custom_components.compact_gps_tracker.compact import decode, decode_body

ROOT = Path(__file__).parent.parent


def _sender() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "compact_sender", ROOT / "scripts/compact_sender.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sender = _sender()

EXAMPLE = [
    sender.Record(
        "start",
        1766275200,
        40.712776,
        -74.005974,
        satellites=9,
        hdop=0.9,
        battery_v=12.6,
        extras=[(5, b"Example tracker", 1), (6, b"0.1", 1)],
    ),
    sender.Record("fix", 1766275210, 40.712876, -74.005874, 30, 90, 9, 0.9),
]


def _documented() -> tuple[bytes, bytes]:
    """The example's bytes and its base64, as docs/protocol.md shows them."""
    text = (ROOT / "docs/protocol.md").read_text(encoding="utf-8")
    block = text.split("## A worked example")[1].split("```text")[1].split("```")[0]
    raw = bytes(
        int(b, 16)
        for line in block.strip().splitlines()
        for b in re.match(r"((?:[0-9a-f]{2} )*[0-9a-f]{2})", line).group(1).split()  # type: ignore[union-attr]
    )
    wire = re.search(r"that's `([A-Za-z0-9+/=]+)`", text).group(1)  # type: ignore[union-attr]
    return raw, wire.encode()


def test_the_documented_example_is_what_the_sender_encodes() -> None:
    raw, wire = _documented()
    assert sender.encode(EXAMPLE, sequence=7) == raw
    assert base64.b64encode(raw) == wire


def test_the_documented_example_decodes() -> None:
    raw, wire = _documented()
    sequence, records = decode(raw)
    assert sequence == 7
    start, fix = records
    assert (start.kind, start.time, start.latitude, start.longitude) == (
        "start",
        1766275200,
        40.712776,
        -74.005974,
    )
    assert (start.satellites, start.hdop, start.battery_v) == (9, 0.9, 12.6)
    assert (start.model, start.firmware) == ("Example tracker", "0.1")
    assert (fix.kind, fix.time, fix.latitude, fix.longitude) == (
        "fix",
        1766275210,
        40.712876,
        -74.005874,
    )
    assert (fix.speed_kmh, fix.course) == (30, 90)
    assert decode_body(wire) == (sequence, records)


def test_the_sender_round_trips_through_the_decoder() -> None:
    records = [
        sender.Record("heartbeat", 1000, extras=[(2, -71, 1), (21, 123456, 4)]),
        sender.Record("start", 1005, -33.8688, 151.2093, altitude_m=-12),
        sender.Record("fix", 1010, -33.8, 151.3, 255, 359, 30, 30.0, 40),
        sender.Record(
            "stop",
            1700,
            -33.8,
            151.3,
            battery_v=14.1,
            extras=[(4, 360, 2), (7, 25000, 4), (16, b"P0420 P0171", 1)],
        ),
    ]
    sequence, decoded = decode(sender.encode(records, sequence=0x1FFFF))
    assert sequence == 0xFFFF
    heartbeat, start, fix, stop = decoded
    assert (heartbeat.latitude, heartbeat.signal, heartbeat.cellular_bytes) == (
        None,
        -71,
        123456,
    )
    assert (start.latitude, start.longitude, start.altitude) == (
        -33.8688,
        151.2093,
        -12,
    )
    assert (fix.speed_kmh, fix.course, fix.satellites, fix.hdop) == (255, 358, 30, 25.5)
    assert fix.altitude == 40
    assert (stop.time, stop.battery_v, stop.next_report_min) == (1700, 14.1, 360)
    assert (stop.trip_distance_m, stop.fault_codes) == (25000, "P0420 P0171")
    assert decode(sender.encode([], sequence=1))[1] == []


def test_the_sender_refuses_what_the_format_cant_carry() -> None:
    with pytest.raises(ValueError):
        sender.encode([sender.Record("fix", 10), sender.Record("fix", 9)], sequence=1)
    with pytest.raises(ValueError):
        sender.encode_extra(5, b"x" * 256)


def test_post_and_main(capsys: pytest.CaptureFixture[str]) -> None:
    response = MagicMock()
    answer = response.__enter__.return_value
    answer.status = 202
    answer.read.return_value = b"L"
    with patch.object(
        sender.urllib.request, "urlopen", return_value=response
    ) as urlopen:
        assert sender.main(["x", "https://example.invalid/hook", "51.5", "-0.12"]) == 0
    request = urlopen.call_args[0][0]
    assert request.get_method() == "POST"
    _, (record,) = decode_body(request.data)
    assert (record.kind, record.latitude, record.model) == (
        "heartbeat",
        51.5,
        "Example tracker",
    )
    assert "requests waiting: L" in capsys.readouterr().out
    assert sender.main(["x"]) == 2


def test_the_sender_keeps_what_wasnt_taken() -> None:
    """200 is Home Assistant's own answer, for a webhook it doesn't know."""
    response = MagicMock()
    response.__enter__.return_value.status = 200
    with (
        patch.object(sender.urllib.request, "urlopen", return_value=response),
        pytest.raises(OSError, match="HTTP 200"),
    ):
        sender.post("https://example.invalid/hook", b"")
