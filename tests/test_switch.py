"""Requests waiting for the dongle, sent in the answer to its next batch."""

from __future__ import annotations

import base64

from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.compact_gps_tracker.const import DOMAIN

from .conftest import WEBHOOK_ID
from .encode import batch
from .test_init import T, trip

URL = f"/api/webhook/{WEBHOOK_ID}"
KEEP_AWAKE = "switch.volvo_request_stay_awake_timed"


async def answer(hass_client_no_auth, records) -> tuple[int, str]:
    """Post a batch as the dongle does; returns the status and the answer."""
    client = await hass_client_no_auth()
    response = await client.post(URL, data=base64.b64encode(batch(records)))
    return response.status, await response.text()


async def switch(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        "switch", service, {ATTR_ENTITY_ID: KEEP_AWAKE}, blocking=True
    )


async def test_the_answer_is_empty_without_a_request(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    assert await answer(hass_client_no_auth, trip()) == (200, "")
    assert hass.states.get(KEEP_AWAKE).state == "off"


async def test_keep_awake_goes_with_the_next_answer_once(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    await switch(hass, "turn_on")
    assert hass.states.get(KEEP_AWAKE).state == "on"
    assert await answer(hass_client_no_auth, trip()[:1]) == (200, "A")
    await hass.async_block_till_done()
    assert hass.states.get(KEEP_AWAKE).state == "off"
    assert await answer(hass_client_no_auth, trip()[1:]) == (200, "")


async def test_clear_log_and_restart_wait_for_the_log(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    """Asked with a log upload, clear and restart wait until the log is here
    (or the upload is withdrawn), then go once, in one answer: the dongle
    clears at once and restarts two seconds later."""
    for entity in (
        "switch.volvo_request_log_clear",
        "switch.volvo_request_restart",
        "switch.volvo_request_log_upload",
    ):
        await hass.services.async_call(
            "switch", "turn_on", {ATTR_ENTITY_ID: entity}, blocking=True
        )
    assert await answer(hass_client_no_auth, trip()[:1]) == (200, "L")
    await hass.async_block_till_done()
    assert hass.states.get("switch.volvo_request_log_clear").state == "on"
    assert hass.states.get("switch.volvo_request_restart").state == "on"
    await hass.services.async_call(
        "switch",
        "turn_off",
        {ATTR_ENTITY_ID: "switch.volvo_request_log_upload"},
        blocking=True,
    )
    assert await answer(hass_client_no_auth, trip()[1:2]) == (200, "CR")
    await hass.async_block_till_done()
    assert hass.states.get("switch.volvo_request_log_clear").state == "off"
    assert hass.states.get("switch.volvo_request_restart").state == "off"
    assert await answer(hass_client_no_auth, trip()[2:3]) == (200, "")


async def test_a_request_can_be_withdrawn(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    await switch(hass, "turn_on")
    await switch(hass, "turn_on")  # already waiting: nothing changes
    await switch(hass, "turn_off")
    assert hass.states.get(KEEP_AWAKE).state == "off"
    assert await answer(hass_client_no_auth, trip()) == (200, "")


async def test_a_request_waits_through_a_restart(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth, hass_storage
) -> None:
    await switch(hass, "turn_on")
    await hass.config_entries.async_unload(loaded.entry_id)
    assert hass_storage[f"{DOMAIN}.{loaded.entry_id}"]["data"]["requests"] == ["A"]
    assert await hass.config_entries.async_setup(loaded.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(KEEP_AWAKE).state == "on"
    assert await answer(hass_client_no_auth, trip()) == (200, "A")


async def test_a_request_can_wait_for_a_dongle_long_overdue(
    hass: HomeAssistant, loaded: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    # Never reported, or a day past due: still there to press.
    loaded.runtime_data.last_time = T - 30 * 24 * 3600
    loaded.runtime_data.async_set_request("A", True)
    await hass.async_block_till_done()
    assert hass.states.get(KEEP_AWAKE).state == "on"
    entity = entity_registry.async_get(KEEP_AWAKE)
    assert entity is not None
    assert entity.entity_category is EntityCategory.CONFIG


async def test_the_obd_requests_are_gone_after_an_update(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    hass_client_no_auth,
    hass_storage,
    entity_registry: er.EntityRegistry,
) -> None:
    """An install from before: its OBD request switches leave the registry,
    and the requests still stored ("B" to listen, "V" to read) aren't sent
    again."""
    await async_setup_component(hass, "http", {})
    entry.add_to_hass(hass)
    old = [
        entity_registry.async_get_or_create(
            "switch", DOMAIN, f"{entry.entry_id}_{key}", config_entry=entry
        )
        for key in ("vehicle_listen", "vehicle_read")
    ]
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {"last_time": T - 60, "requests": ["A", "B", "V"]},
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert all(entity_registry.async_get(e.entity_id) is None for e in old)
    assert await answer(hass_client_no_auth, trip()) == (200, "A")
