"""How long a batch takes to handle, on Home Assistant's event loop.

Skipped unless COMPACT_GPS_BENCH=1: a measurement for reviews, not a check
(`docs/audits.md` → "Data and load, measured"). Run it with
`COMPACT_GPS_BENCH=1 pytest tests/test_load.py -s`.
"""

from __future__ import annotations

import base64
import os
import time

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import WEBHOOK_ID
from .encode import batch

pytestmark = pytest.mark.skipif(
    os.environ.get("COMPACT_GPS_BENCH") != "1",
    reason="a measurement: COMPACT_GPS_BENCH=1",
)

T = int(time.time()) // 60 * 60 - 86400


def fixes(count: int) -> list[dict]:
    """A drive of count fixes, ten seconds apart, ending with a stop."""
    out: list[dict] = [
        {
            "kind": "start",
            "time": T,
            "lat": 43.8,
            "lon": -72.3,
            "speed": 20,
            "battery": 14.1,
        }
    ]
    for i in range(1, count - 1):
        out.append(
            {
                "kind": "fix",
                "time": T + 10 * i,
                "lat": 43.8 + i * 0.0001,
                "lon": -72.3 + i * 0.0001,
                "speed": 48,
                "course": 44,
                "sats": 10,
                "hdop": 9,
                "alt": 241,
            }
        )
    out.append(
        {"kind": "stop", "time": T + 10 * count, "lat": 43.9, "lon": -72.2, "fuel": 70}
    )
    return out


@pytest.mark.parametrize("count", [40, 2000])
async def test_batch_handling_time(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth, count: int
) -> None:
    """40 records: what the dongle sends at most; 2000: a body near the limit."""
    client = await hass_client_no_auth()
    body = base64.b64encode(batch(fixes(count)))
    start = time.perf_counter()
    response = await client.post(f"/api/webhook/{WEBHOOK_ID}", data=body)
    await hass.async_block_till_done()
    took = time.perf_counter() - start
    assert response.status == 200
    print(f"\n{count} records, {len(body)} bytes: {took * 1000:.1f} ms")
