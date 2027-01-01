"""Compact GPS Tracker: GPS trackers (ESPHome for Freematics, or any device
that sends the compact format) reporting through a webhook."""

from __future__ import annotations

import base64
import binascii
import logging
import secrets
from http import HTTPStatus

from aiohttp import web
from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_flow
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from . import firmware
from .compact import CompactError, LogChunk, decode_body
from .const import (
    CONF_FIRMWARE_KEY,
    CONF_WEBHOOK_ID,
    DOMAIN,
    LOCAL_REQUEST,
    MAX_BODY,
    OFFER_PREFIX,
)
from .device import CompactGpsDevice
from .firmware import FirmwareStore
from .logs import LogStore, async_register_view

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.DEVICE_TRACKER,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]

type CompactGpsConfigEntry = ConfigEntry[CompactGpsDevice]


def _answer(device: CompactGpsDevice, status: int) -> web.Response:
    # The answer costs the dongle data: empty unless a request waits (a
    # letter each).
    if HTTPStatus(status).is_success and (answer := device.async_answer()):
        return web.Response(status=status, text=answer)
    return web.Response(status=status)


async def async_setup_entry(hass: HomeAssistant, entry: CompactGpsConfigEntry) -> bool:
    """Set up a dongle: restore its state and listen on its webhook."""
    if CONF_FIRMWARE_KEY not in entry.data:
        # Added before the key existed: one now, shown in the options
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_FIRMWARE_KEY: secrets.token_hex(16)}
        )
    device = CompactGpsDevice(hass, entry.entry_id, entry.title)
    await device.async_load()
    updates = FirmwareStore(hass, entry.entry_id)
    await updates.async_load()
    device.updates = updates
    device.async_check_installed()
    firmware.async_register_view(hass)
    entry.async_on_unload(updates.async_stop)
    entry.runtime_data = device
    device.async_start()
    entry.async_on_unload(device.async_stop)
    logs = LogStore(hass, entry.entry_id, entry.title, device)
    async_register_view(hass)
    await logs.async_start()
    entry.async_on_unload(logs.async_stop)

    async def handle_webhook(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        # read(n) returns what has arrived so far: a log chunk (up to 64 KB) can
        # take more than one. One reader: Home Assistant Link's request
        # makes a new one, from the start, each time `content` is read.
        reader = request.content
        body = b""
        while part := await reader.read(MAX_BODY + 1 - len(body)):
            body += part
            if len(body) > MAX_BODY:
                return web.Response(status=413)
        if body[: len(OFFER_PREFIX)] == OFFER_PREFIX:
            # The dongle is ready to download its firmware update: its link,
            # once it proves it has the firmware key
            try:
                request_text = base64.b64decode(body, validate=True)
            except binascii.Error, ValueError:
                return web.Response(status=400)
            now = int(dt_util.utcnow().timestamp())
            key = entry.data[CONF_FIRMWARE_KEY]
            if not updates.check_request(request_text, key, now, entry.title):
                return web.Response(status=403)
            if offer := device.async_offer():
                return web.Response(status=200, text=offer)
            return web.Response(status=404)
        if body == LOCAL_REQUEST:
            # Never logged: a direct way in that Home Assistant Link doesn't guard
            if local := _local_webhook_url(hass, webhook_id):
                return web.Response(status=200, text=local)
            return web.Response(status=404)
        try:
            decoded = decode_body(body)
        except CompactError as err:
            _LOGGER.warning("%s sent a batch that can't be read: %s", entry.title, err)
            return web.Response(status=400)
        if isinstance(decoded, LogChunk):
            status, where = await logs.async_chunk(decoded)
            if where:
                return web.Response(status=status, text=where)
            return _answer(device, status)
        sequence, records = decoded
        device.async_apply(sequence, records, len(body))
        # Not 200: Home Assistant itself answers that for a webhook nobody has
        # registered, as this one is until the integration has loaded
        return _answer(device, HTTPStatus.ACCEPTED)

    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        entry.data[CONF_WEBHOOK_ID],
        handle_webhook,
        allowed_methods=["POST"],
    )
    entry.async_on_unload(
        lambda: webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _local_webhook_url(hass: HomeAssistant, webhook_id: str) -> str | None:
    """The webhook at Home Assistant's local address: its "Local network" URL
    setting, or the address it works out for itself."""
    try:
        base = get_url(
            hass, allow_external=False, allow_cloud=False, prefer_external=False
        )
    except NoURLAvailableError:
        return None
    return f"{base}{webhook.async_generate_path(webhook_id)}"


async def async_unload_entry(hass: HomeAssistant, entry: CompactGpsConfigEntry) -> bool:
    """Stop listening, remove the entities and save the state now."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: CompactGpsConfigEntry) -> None:
    """Delete the cloud webhook and the stored state."""
    await config_entry_flow.webhook_async_remove_entry(hass, entry)
    device = CompactGpsDevice(hass, entry.entry_id)
    await device.async_remove()
    await LogStore(hass, entry.entry_id, entry.title, device).async_remove()
    await FirmwareStore(hass, entry.entry_id).async_remove()
