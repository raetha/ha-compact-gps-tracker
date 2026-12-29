"""Firmware updates: the uploaded image, the update entity, the link the
dongle asks for, and the download."""

from __future__ import annotations

import base64
import hashlib
import itertools
import logging
import threading
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.compact_gps_tracker import firmware
from custom_components.compact_gps_tracker.const import (
    CONF_FIRMWARE,
    CONF_FIRMWARE_KEY,
    CONF_REMOVE_FIRMWARE,
    CONF_UPDATE_OVER_CELLULAR,
    DOMAIN,
    OFFER_PREFIX,
)
from custom_components.compact_gps_tracker.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.compact_gps_tracker.firmware import FirmwareError, read_image

from .conftest import FIRMWARE_KEY, WEBHOOK_ID
from .encode import batch

URL = f"/api/webhook/{WEBHOOK_ID}"
T = int(time.time()) // 60 * 60 - 3600
EXTERNAL = "https://ha.example.com"
RUNNING = "00112233445566ff"
NEW = "a1b2c3d4e5f60718"
ENTITY = "update.volvo_firmware"
FILE_ID = "0b6e4d6a-6b0e-4a43-9f2d-6c1e2d3f4a5b"
# Each batch newer than the last: a record no newer is taken as a repeat
_times = itertools.count(T)


def image(
    image_id: str = NEW,
    project: str = "volvo",
    size: int = 4096,
    esphome: bool = False,
    version: str = "",
) -> bytes:
    """An ESP32 app image as Device Builder's OTA download has it. ESPHome
    builds reproducibly (no time in the app description) and says when it
    built it in its own text."""
    desc = bytearray(176)
    desc[0:4] = b"\x32\x54\xcd\xab"
    desc[16:21] = b"0.1.0"
    desc[48 : 48 + len(project)] = project.encode()
    if not esphome:
        desc[80:88] = b"00:04:12"
        desc[96:107] = b"Dec  9 2026"
    desc[144:152] = bytes.fromhex(image_id)
    head = bytes([0xE9]) + bytes(31)
    data = head + bytes(desc)
    if esphome:
        data += b"compiled on %s\x00" + b"2026-12-11 07:30:57 -0500\x00"
    if version:
        data += b"firmware-version:" + version.encode() + b"\x00"
    return data + bytes(size - len(data))


async def post(client, body: bytes, raw: bool = False):
    """Post as the dongle does: base64 text."""
    return await client.post(URL, data=body if raw else base64.b64encode(body))


# Each request for the link is newer than the last, within Home Assistant's window
_asked = itertools.count(int(time.time()) - 200)


async def ask(client, key: str = FIRMWARE_KEY, when: int | None = None):
    """The dongle's request for the link, with its proof of the firmware key."""
    when = next(_asked) if when is None else when
    proof = firmware.offer_proof(key, when)
    return await post(client, f"?F {when} {proof}".encode())


async def report(client, image_id: str = RUNNING, **extra: Any) -> str:
    """A batch carrying the dongle's identity; the answer's text. The dongle
    reports its image's ID as its first 8 hex digits (ESP-IDF's default)."""
    record = {"kind": "heartbeat", "time": next(_times), "image": image_id[:8], **extra}
    response = await post(client, batch([record]))
    assert response.status == 200
    return await response.text()


@contextmanager
def uploaded(tmp_path: Path, data: bytes) -> Iterator[None]:
    """file_upload's uploaded file, faked."""
    path = tmp_path / "upload.bin"
    path.write_bytes(data)

    @contextmanager
    def process(hass: HomeAssistant, file_id: str) -> Iterator[Path]:
        assert file_id == FILE_ID
        yield path

    with patch(
        "custom_components.compact_gps_tracker.config_flow.process_uploaded_file",
        process,
    ):
        yield


async def options(
    hass: HomeAssistant, entry: MockConfigEntry, user_input: dict[str, Any]
) -> dict[str, Any]:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.options.async_configure(
        result["flow_id"], user_input
    )


async def upload(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    tmp_path: Path,
    data: bytes,
    over_cellular: bool = False,
) -> dict[str, Any]:
    with uploaded(tmp_path, data):
        return await options(
            hass,
            entry,
            {CONF_FIRMWARE: FILE_ID, CONF_UPDATE_OVER_CELLULAR: over_cellular},
        )


async def install(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "update", "install", {"entity_id": ENTITY}, blocking=True
    )


@pytest.fixture
async def external(hass: HomeAssistant) -> None:
    """Home Assistant at an external HTTPS address."""
    await hass.config.async_update(external_url=EXTERNAL)


def test_read_image() -> None:
    assert read_image(image()) == (NEW, "volvo", "Dec  9 2026 00:04:12", "")
    assert read_image(image(esphome=True)) == (NEW, "volvo", "2026-12-11 07:30", "")
    assert read_image(image(esphome=True, version="0.1.0+b7f80d2")) == (
        NEW,
        "volvo",
        "2026-12-11 07:30",
        "0.1.0+b7f80d2",
    )
    no_time = bytearray(image(esphome=True))
    no_time[no_time.index(b"2026-12-11") :] = bytes(
        len(no_time) - no_time.index(b"2026-12-11")
    )
    assert read_image(bytes(no_time)) == (NEW, "volvo", "", "")
    labels = [
        firmware.Image(NEW, "", 0, "", built, "").label
        for built in ("2026-12-11 07:30", "")
    ]
    assert labels == ["2026-12-11 07:30 (a1b2c3d4)", "a1b2c3d4"]
    # The version the dongle will report, as the installed version shows it
    versioned = firmware.Image(NEW, "", 0, "", "2026-12-11 07:30", "", "0.1.0+b7f80d2")
    assert versioned.label == "0.1.0+b7f80d2 (a1b2c3d4)"
    for bad in (b"", image()[:100], b"\x00" + image()[1:]):
        with pytest.raises(FirmwareError, match="not_an_image"):
            read_image(bad)
    broken = bytearray(image())
    broken[32] = 0
    with pytest.raises(FirmwareError, match="not_an_image"):
        read_image(bytes(broken))
    with pytest.raises(FirmwareError, match="image_too_large"):
        read_image(image(size=firmware.MAX_IMAGE_SIZE + 1))


async def test_no_entity_until_the_dongle_reports_its_image(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    """Dongles without the firmware package get no update entity."""
    client = await hass_client_no_auth()
    response = await post(client, batch([{"kind": "heartbeat", "time": T - 60}]))
    assert response.status == 200
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY) is None
    await report(client)
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    # Nothing uploaded: the running image is the latest
    assert state.state == "off"
    assert state.attributes["installed_version"] == RUNNING[:8]
    assert state.attributes["latest_version"] == RUNNING[:8]
    assert state.attributes["title"] is None


async def test_an_update_from_upload_to_install(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    client = await hass_client_no_auth()
    assert await report(client, firmware="0.1.0+ff6a429") == ""
    await hass.async_block_till_done()
    data = image()
    result = await upload(hass, loaded, tmp_path, data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.options == {CONF_UPDATE_OVER_CELLULAR: False}
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == "on"
    assert state.attributes["installed_version"] == "0.1.0+ff6a429 (00112233)"
    assert state.attributes["latest_version"] == "Dec 9 2026 00:04:12 (a1b2c3d4)"
    assert state.attributes["title"] == "volvo"
    assert state.attributes["in_progress"] is False

    # Nothing waits: the dongle's request for the link finds nothing
    response = await ask(client)
    assert response.status == 404

    await install(hass)
    assert hass.states.get(ENTITY).attributes["in_progress"] is True
    # Each answer carries the letter, never the link: Wi-Fi only by default
    assert await report(client) == "W"
    assert await report(client) == "W"
    response = await ask(client)
    assert response.status == 200
    letters, line = (await response.text()).split("\n")
    md5, size, link = line.split(" ")
    assert letters == "W"
    assert md5 == hashlib.md5(data).hexdigest()
    assert int(size) == len(data)
    assert link.startswith(f"{EXTERNAL}/api/compact_gps_tracker_firmware/")
    assert len(link) <= firmware.MAX_URL
    # The key in the link is never logged: it opens an image with secrets
    assert link.rsplit("/", 1)[1] not in caplog.text

    download = await client.get(link.removeprefix(EXTERNAL))
    assert download.status == 200
    # Deflated, with no more than the 4 KB window the dongle's inflater keeps
    assert zlib.decompressobj(-12).decompress(await download.read()) == data
    assert (await client.get("/api/compact_gps_tracker_firmware/nope")).status == 404

    # The dongle restarts into it and says so with its identity; the image,
    # served for nothing else, is deleted
    path = loaded.runtime_data.updates.path
    assert await report(client, NEW, firmware="0.1.0+ff6a430") == ""
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == "off"
    assert state.attributes["in_progress"] is False
    assert state.attributes["installed_version"] == "0.1.0+ff6a430 (a1b2c3d4)"
    assert state.attributes["latest_version"] == "0.1.0+ff6a430 (a1b2c3d4)"
    assert "runs its firmware update" in caplog.text
    assert not path.exists()
    assert loaded.runtime_data.updates.image is None
    assert (await client.get(link.removeprefix(EXTERNAL))).status == 404


async def test_an_upload_is_handled_off_the_event_loop(
    hass: HomeAssistant, loaded: MockConfigEntry, tmp_path: Path
) -> None:
    """Searching, hashing and deflating up to 7 MB would stall Home Assistant."""
    threads: dict[str, int] = {}

    def spy(name: str, real: Any) -> Any:
        def call(data: bytes) -> Any:
            threads[name] = threading.get_ident()
            return real(data)

        return call

    with (
        patch.object(firmware, "read_image", spy("read", firmware.read_image)),
        patch.object(firmware, "deflate", spy("deflate", firmware.deflate)),
        patch.object(firmware, "hashlib", SimpleNamespace(md5=spy("md5", hashlib.md5))),
    ):
        result = await upload(hass, loaded, tmp_path, image())
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert threads.keys() == {"read", "deflate", "md5"}
    assert threading.get_ident() not in threads.values()


async def test_an_image_already_running_is_deleted(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth, tmp_path: Path
) -> None:
    """Uploading what the dongle runs installs nothing: the next report
    deletes it."""
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image(RUNNING))
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == "off"
    assert state.attributes["installed_version"] == "Dec 9 2026 00:04:12 (00112233)"
    path = loaded.runtime_data.updates.path
    assert path.exists()
    await report(client)
    await hass.async_block_till_done()
    assert not path.exists()


async def test_a_new_upload_replaces_the_image(
    hass: HomeAssistant, loaded: MockConfigEntry, tmp_path: Path
) -> None:
    """One image per dongle: a new upload takes the old one's place."""
    await upload(hass, loaded, tmp_path, image(NEW))
    first = loaded.runtime_data.updates.image
    second = image("ffeeddccbbaa9988", size=8192)
    await upload(hass, loaded, tmp_path, second)
    updates = loaded.runtime_data.updates
    assert [p.name for p in updates.folder.iterdir()] == [updates.path.name]
    assert updates.path.read_bytes() == firmware.deflate(second)
    assert first.key not in hass.data[firmware.DATA_KEYS]


async def test_over_cellular_and_changing_it_while_waiting(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
) -> None:
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image(), over_cellular=True)
    await install(hass)
    assert await report(client) == "U"
    result = await options(hass, loaded, {CONF_UPDATE_OVER_CELLULAR: False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert await report(client) == "W"
    # The same choice again: nothing changes
    await options(hass, loaded, {CONF_UPDATE_OVER_CELLULAR: False})
    assert await report(client) == "W"


async def test_an_older_image_rolls_back(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
) -> None:
    """Any image other than the running one is an update, older or not."""
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image(RUNNING))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "off"  # it already runs it
    await report(client, NEW)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "on"


async def test_install_refused(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth, tmp_path: Path
) -> None:
    client = await hass_client_no_auth()
    await report(client)
    await hass.async_block_till_done()
    # Nothing uploaded: Home Assistant itself refuses (nothing newer)
    with pytest.raises(HomeAssistantError):
        await install(hass)
    await upload(hass, loaded, tmp_path, image())
    # No external address: the dongle couldn't download it
    with pytest.raises(HomeAssistantError) as err:
        await install(hass)
    assert err.value.translation_key == "update_no_external_url"
    await hass.config.async_update(external_url="https://" + "x" * 150 + ".example")
    with pytest.raises(HomeAssistantError) as err:
        await install(hass)
    assert err.value.translation_key == "update_url_too_long"
    assert await report(client) == ""


async def test_an_offer_that_cant_be_made_warns_once(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    await install(hass)
    await hass.config.async_update(external_url=None)
    caplog.set_level(logging.WARNING)
    for _ in range(2):
        assert (await ask(client)).status == 404
    assert caplog.text.count("can't be offered") == 1
    await hass.config.async_update(external_url=EXTERNAL)
    assert (await ask(client)).status == 200


async def test_options_refuse_what_isnt_an_image(
    hass: HomeAssistant, loaded: MockConfigEntry, tmp_path: Path
) -> None:
    result = await upload(hass, loaded, tmp_path, b"not an image")
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_FIRMWARE: "not_an_image"}
    assert loaded.runtime_data.updates.image is None


async def test_removing_the_image_withdraws_the_install(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
) -> None:
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    await install(hass)
    path = loaded.runtime_data.updates.path
    assert path.is_file()
    result = await options(
        hass,
        loaded,
        {CONF_UPDATE_OVER_CELLULAR: False, CONF_REMOVE_FIRMWARE: True},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert not path.is_file()
    assert await report(client) == ""
    state = hass.states.get(ENTITY)
    assert state.state == "off"
    assert state.attributes["latest_version"] == RUNNING[:8]


async def test_the_image_survives_a_restart(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
) -> None:
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    await install(hass)
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["latest_version"].endswith("(a1b2c3d4)")
    response = await ask(client)
    assert response.status == 200
    link = (await response.text()).split(" ")[-1]
    assert (await client.get(link.removeprefix(EXTERNAL))).status == 200
    # Unloaded: no longer served
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
    assert (await client.get(link.removeprefix(EXTERNAL))).status == 404


async def test_an_image_installed_before_a_restart_is_deleted_on_load(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
) -> None:
    """The dongle reports its image once a boot: one that came while the
    install wasn't recognised (or Home Assistant was down) is caught when the
    entry loads."""
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    await install(hass)
    device = loaded.runtime_data
    path = device.updates.path
    device.image = NEW[:8]  # as if taken without the check
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert not path.exists()
    assert loaded.runtime_data.updates.image is None
    assert hass.states.get(ENTITY).attributes["in_progress"] is False


async def test_a_stored_image_whose_file_is_gone(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth, tmp_path: Path
) -> None:
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    loaded.runtime_data.updates.path.unlink()
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert loaded.runtime_data.updates.image is None


async def test_removing_the_entry_deletes_the_image(
    hass: HomeAssistant, loaded: MockConfigEntry, tmp_path: Path
) -> None:
    await upload(hass, loaded, tmp_path, image())
    path = loaded.runtime_data.updates.path
    assert path.is_file()
    assert await hass.config_entries.async_remove(loaded.entry_id)
    assert not path.is_file()


async def test_diagnostics_show_the_image_not_its_link(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    tmp_path: Path,
) -> None:
    client = await hass_client_no_auth()
    assert (await async_get_config_entry_diagnostics(hass, loaded))[
        "uploaded_image"
    ] is None
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    diag = await async_get_config_entry_diagnostics(hass, loaded)
    assert diag["image"] == RUNNING[:8]
    assert diag["uploaded_image"] == {
        "image_id": NEW,
        "size": 4096,
        "project": "volvo",
        "built": "Dec  9 2026 00:04:12",
    }
    assert loaded.runtime_data.updates.image.key not in str(diag)
    assert FIRMWARE_KEY not in str(diag)


async def test_the_link_request_is_not_a_batch() -> None:
    """A batch's base64 starts with its version byte's: "A"."""
    assert base64.b64encode(b"?F 1766275200 ab")[:3] == OFFER_PREFIX == b"P0Y"
    assert base64.b64encode(batch([{"kind": "heartbeat", "time": T}]))[:1] == b"A"


@pytest.mark.parametrize("domain", [DOMAIN])
def test_view_url_has_the_domain(domain: str) -> None:
    assert firmware.VIEW_URL.startswith(f"/api/{domain}_firmware/")


async def test_the_link_needs_the_firmware_key(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_client_no_auth,
    external,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The webhook URL alone doesn't get the image: each request proves the
    key, near Home Assistant's clock, and works once."""
    client = await hass_client_no_auth()
    await report(client)
    await upload(hass, loaded, tmp_path, image())
    await install(hass)
    caplog.set_level(logging.WARNING)
    now = int(time.time())
    refused = [
        b"?F",  # a dongle built before the key existed
        f"?F {now} {'0' * 64}".encode(),  # a wrong proof
        f"?F {now} {firmware.offer_proof('ff' * 16, now)}".encode(),  # another key
        f"?F {now - 400} {firmware.offer_proof(FIRMWARE_KEY, now - 400)}".encode(),
        f"?F {now + 400} {firmware.offer_proof(FIRMWARE_KEY, now + 400)}".encode(),
        f"?F x {firmware.offer_proof(FIRMWARE_KEY, now)}".encode(),
    ]
    for body in refused:
        assert (await post(client, body)).status == 403
    assert caplog.text.count("without its firmware key") == 1
    assert FIRMWARE_KEY not in caplog.text
    # The right proof: offered, once
    assert (await ask(client, when=now)).status == 200
    assert (await ask(client, when=now)).status == 403
    assert (await ask(client, when=now - 1)).status == 403
    assert caplog.text.count("without its firmware key") == 2
    assert (await ask(client, when=now + 1)).status == 200
    # Not base64, though it starts like a request for the link
    assert (await post(client, OFFER_PREFIX + b"!", raw=True)).status == 400


async def test_an_entry_from_before_the_key_gets_one(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    data = dict(entry.data)
    del data[CONF_FIRMWARE_KEY]
    old = MockConfigEntry(domain=DOMAIN, title="Volvo", data=data)
    await async_setup_component(hass, "http", {})
    old.add_to_hass(hass)
    assert await hass.config_entries.async_setup(old.entry_id)
    await hass.async_block_till_done()
    key = old.data[CONF_FIRMWARE_KEY]
    assert len(bytes.fromhex(key)) == 16
    assert await hass.config_entries.async_reload(old.entry_id)
    assert old.data[CONF_FIRMWARE_KEY] == key
