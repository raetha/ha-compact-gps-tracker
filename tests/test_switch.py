"""Requests waiting for the dongle, sent in the answer to its next batch."""

from __future__ import annotations

import base64

from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.freematics.const import DOMAIN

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


async def test_obd_requests_are_off_by_default_and_go_once(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    entity_registry: er.EntityRegistry,
) -> None:
    # Only a dongle with the OBD packages acts on them: disabled until enabled.
    for key in ("vehicle_read",):
        entity_id = entity_registry.async_get_entity_id(
            "switch", DOMAIN, f"{loaded.entry_id}_{key}"
        )
        assert entity_id is not None
        entity = entity_registry.async_get(entity_id)
        assert entity is not None
        assert entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    loaded.runtime_data.async_set_request("V", True)
    loaded.runtime_data.async_set_request("L", True)
    assert await answer(hass_client_no_auth, trip()[:1]) == (200, "LV")
    # The log waits until it arrives; the OBD requests went once.
    assert await answer(hass_client_no_auth, trip()[1:]) == (200, "L")


async def test_the_listen_request_is_gone_after_an_update(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    hass_client_no_auth,
    hass_storage,
    entity_registry: er.EntityRegistry,
) -> None:
    """An install from before: its OBD listen switch leaves the registry, and
    a listen request still stored ("B") isn't sent again."""
    await async_setup_component(hass, "http", {})
    entry.add_to_hass(hass)
    old = entity_registry.async_get_or_create(
        "switch", DOMAIN, f"{entry.entry_id}_vehicle_listen", config_entry=entry
    )
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {"last_time": T - 60, "requests": ["A", "B"]},
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get(old.entity_id) is None
    assert await answer(hass_client_no_auth, trip()) == (200, "A")
