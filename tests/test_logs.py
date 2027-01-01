"""The log the dongle uploads when asked: stored per dongle, linked in a
notification, served behind the login, and deleted a day later."""

from __future__ import annotations

import asyncio
import base64
import html
import os
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.components import persistent_notification
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.compact_gps_tracker.const import (
    CONF_CLOUDHOOK,
    CONF_WEBHOOK_ID,
    DOMAIN,
)
from custom_components.compact_gps_tracker.logs import LogStore

from .conftest import WEBHOOK_ID
from .encode import batch
from .test_init import trip

URL = f"/api/webhook/{WEBHOOK_ID}"
UPLOAD = "switch.volvo_request_log_upload"


def chunk(file: int, offset: int, size: int, data: bytes, fresh: bool = False) -> bytes:
    flags = 0x80 if fresh else 0
    header = (
        bytes([2, file | flags])
        + offset.to_bytes(4, "little")
        + size.to_bytes(4, "little")
    )
    return base64.b64encode(header + data)


async def post(client, body: bytes) -> tuple[int, str]:
    response = await client.post(URL, data=body)
    return response.status, await response.text()


async def request_upload(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: UPLOAD}, blocking=True
    )


def folder(hass: HomeAssistant, entry: MockConfigEntry) -> Path:
    return Path(hass.config.path(DOMAIN, entry.entry_id))


async def upload(
    client, old: bytes, new: bytes, step: int = 4
) -> list[tuple[int, str]]:
    """The dongle's upload: the previous file, then the current one."""
    answers = []
    for file, data in ((1, old), (0, new)):
        if not data:
            answers.append(await post(client, chunk(file, 0, 0, b"")))
        for offset in range(0, len(data), step):
            answers.append(
                await post(
                    client, chunk(file, offset, len(data), data[offset : offset + step])
                )
            )
    return answers


async def test_an_upload_lands_and_is_linked(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth, hass_client
) -> None:
    client = await hass_client_no_auth()
    # Asked for: every answer carries L until the log is here.
    await request_upload(hass)
    assert await post(client, base64.b64encode(batch(trip()))) == (202, "L")
    with patch(
        "homeassistant.components.persistent_notification.async_create"
    ) as notify:
        answers = await upload(client, b"older lines\n", b"newest lines\n")
        await hass.async_block_till_done()
    assert answers[:-1] == [(200, "L")] * (len(answers) - 1)
    assert answers[-1] == (200, "")
    assert hass.states.get(UPLOAD).state == "off"
    files = folder(hass, loaded)
    assert (files / "esphome.log.1").read_bytes() == b"older lines\n"
    assert (files / "esphome.log").read_bytes() == b"newest lines\n"
    assert not list(files.glob("*.part"))
    message = notify.call_args.args[1]
    assert (
        notify.call_args.kwargs["notification_id"] == f"{DOMAIN}_log_{loaded.entry_id}"
    )
    assert notify.call_args.kwargs["title"] == "Volvo: log uploaded"
    # The links work without a login while signed...
    # An HTML link with a target, so the frontend lets the browser load it.
    link = html.unescape(message.split('<a href="')[1].split('"')[0])
    assert 'target="_blank">esphome.log</a>' in message
    assert "authSig=" in link
    response = await client.get(link)
    assert response.status == 200
    assert await response.read() == b"newest lines\n"
    assert 'filename="volvo-esphome.log"' in response.headers["Content-Disposition"]
    # ...and otherwise only with one.
    path = f"/api/compact_gps_tracker/{loaded.entry_id}/esphome.log.1"
    assert (await client.get(path)).status == 401
    authed = await hass_client()
    assert await (await authed.get(path)).read() == b"older lines\n"
    for bad in (
        f"/api/compact_gps_tracker/{loaded.entry_id}/secrets.yaml",
        "/api/compact_gps_tracker/not-an-entry/esphome.log",
    ):
        assert (await authed.get(bad)).status == 404


async def test_files_are_touched_off_the_event_loop(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    """An upload, and the kept log linked again after a restart."""
    client = await hass_client_no_auth()
    await request_upload(hass)
    files = folder(hass, loaded)
    threads: list[int] = []
    real = Path.is_file

    def is_file(self: Path, **kwargs: Any) -> bool:
        if self.parent == files:
            threads.append(threading.get_ident())
        return real(self, **kwargs)

    with patch.object(Path, "is_file", is_file):
        assert (await upload(client, b"old\n", b"new\n"))[-1] == (200, "")
        uploaded = len(threads)
        assert await hass.config_entries.async_reload(loaded.entry_id)
        await hass.async_block_till_done()
    assert 0 < uploaded < len(threads)
    assert threading.get_ident() not in threads


async def test_chunks_as_large_as_the_dongle_sends(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    """The dongle streams 48 KB chunks from its card (64 KB as base64)."""
    client = await hass_client_no_auth()
    await request_upload(hass)
    old = bytes(i % 251 for i in range(40000))
    new = bytes(i % 241 for i in range(70000))
    answers = await upload(client, old, new, step=49142)
    await hass.async_block_till_done()
    assert answers[-1] == (200, "")
    files = folder(hass, loaded)
    assert (files / "esphome.log.1").read_bytes() == old
    assert (files / "esphome.log").read_bytes() == new


async def test_the_log_is_deleted_a_day_later(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    await request_upload(hass)
    with patch(
        "homeassistant.components.persistent_notification.async_dismiss"
    ) as dismiss:
        # Only a current file: none is kept for the empty previous one.
        await upload(client, b"", b"lines\n")
        files = folder(hass, loaded)
        assert [p.name for p in files.iterdir()] == ["esphome.log"]
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=24, seconds=1))
        await hass.async_block_till_done(wait_background_tasks=True)
    assert not (files / "esphome.log").exists()
    dismiss.assert_called_with(hass, f"{DOMAIN}_log_{loaded.entry_id}")
    authed = await client.get(f"/api/compact_gps_tracker/{loaded.entry_id}/esphome.log")
    assert authed.status == 401


async def test_an_empty_log(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    await request_upload(hass)
    with patch(
        "homeassistant.components.persistent_notification.async_create"
    ) as notify:
        assert (await upload(client, b"", b""))[-1] == (200, "")
    assert "were empty" in notify.call_args.args[1]
    assert not list(folder(hass, loaded).iterdir())
    assert hass.states.get(UPLOAD).state == "off"


async def test_the_view_says_when_a_file_is_gone(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client
) -> None:
    client = await hass_client()
    response = await client.get(
        f"/api/compact_gps_tracker/{loaded.entry_id}/esphome.log"
    )
    assert response.status == 404


async def test_chunks_out_of_turn(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    # Not asked for (or withdrawn): taken as nothing, and the answer says so.
    assert await post(client, chunk(1, 0, 4, b"abcd")) == (200, "")
    await request_upload(hass)
    # No upload under way (Home Assistant restarted): start over.
    assert await post(client, chunk(0, 0, 8, b"abcd")) == (409, "")
    assert await post(client, chunk(1, 0, 12, b"abcd")) == (200, "L")
    assert await post(client, chunk(1, 4, 12, b"efgh")) == (200, "L")
    # Sent again because the dongle missed the answer: fine.
    assert await post(client, chunk(1, 4, 12, b"efgh")) == (200, "L")
    # Sent again smaller after the dongle gave up on one that arrived, or
    # ahead of what arrived: where this upload is.
    assert await post(client, chunk(1, 4, 12, b"ef")) == (409, "@1,8")
    assert await post(client, chunk(1, 10, 12, b"ab")) == (409, "@1,8")
    assert await post(client, chunk(0, 0, 8, b"abcd")) == (409, "@1,8")
    # Can't be right
    assert await post(client, chunk(1, 10, 12, b"abcd")) == (400, "")
    assert await post(client, chunk(1, 0, 32 * 1024 * 1024, b"")) == (400, "")
    assert await post(client, base64.b64encode(bytes([2, 7]) + bytes(8))) == (400, "")
    assert hass.states.get(UPLOAD).state == "on"
    stats = loaded.runtime_data.upload
    assert stats["refused"] == {"409": 1, "400": 2}
    assert stats["realigned"] == 3
    assert stats["chunks"] == 2
    assert stats["bytes"] == 8
    assert "past its file's size" in stats["last_refusal"]


async def test_a_chunk_sent_again_while_it_is_written(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    """The dongle gave up waiting and sent the chunk again while a slow disk
    still wrote the first: it's in the file once."""
    client = await hass_client_no_auth()
    await request_upload(hass)
    write = LogStore._write

    def slow(self: LogStore, part: Path, new: bool, data: bytes) -> None:
        time.sleep(0.1)
        write(self, part, new, data)

    with patch.object(LogStore, "_write", slow):
        assert await post(client, chunk(1, 0, 8, b"abcd")) == (200, "L")
        again = chunk(1, 4, 8, b"efgh")
        assert await asyncio.gather(post(client, again), post(client, again)) == [
            (200, "L"),
            (409, "@0,0"),
        ]
        assert await post(client, chunk(0, 0, 4, b"ijkl")) == (200, "")
    await hass.async_block_till_done()
    assert (folder(hass, loaded) / "esphome.log.1").read_bytes() == b"abcdefgh"


async def test_through_home_assistant_cloud(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    # The cloud hands the body over as a MockRequest, whose `content` is a
    # new reader each time it's read.
    from homeassistant.components import webhook
    from homeassistant.util.aiohttp import MockRequest, serialize_response

    request = MockRequest(
        content=base64.b64encode(batch(trip())),
        method="POST",
        mock_source="cloud",
    )
    response = await webhook.async_handle_webhook(hass, WEBHOOK_ID, request)
    # As the cloud hands it back: 202 tells the dongle it was the integration
    assert serialize_response(response)["status"] == 202
    assert loaded.runtime_data.batches == 1


async def test_a_chunk_that_arrives_in_pieces(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    # Straight to Home Assistant (not through its cloud), a 5.5 KB body can
    # arrive in more than one read.
    client = await hass_client_no_auth()
    await request_upload(hass)
    data = bytes(range(256)) * 16
    body = chunk(1, 0, len(data), data)

    async def pieces():
        for i in range(0, len(body), 1000):
            yield body[i : i + 1000]

    response = await client.post(URL, data=pieces())
    assert response.status == 200
    assert loaded.runtime_data.upload["bytes"] == len(data)


async def test_a_new_upload_starts_over(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    await request_upload(hass)
    await post(client, chunk(1, 0, 12, b"abcd"))
    # The first file changed (rotated): a new upload.
    await upload(client, b"12345678", b"x")
    files = folder(hass, loaded)
    assert (files / "esphome.log.1").read_bytes() == b"12345678"


async def test_an_upload_goes_on_after_the_dongle_slept(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    await request_upload(hass)
    assert await post(client, chunk(1, 0, 8, b"abcd")) == (200, "L")
    # It woke and begins again: told where to go on.
    assert await post(client, chunk(1, 0, 8, b"abcd")) == (409, "@1,4")
    assert await post(client, chunk(1, 4, 8, b"efgh")) == (200, "L")
    assert await post(client, chunk(0, 0, 6, b"ijk")) == (200, "L")
    # Into the current file, which has grown since.
    assert await post(client, chunk(1, 0, 8, b"abcd")) == (409, "@0,3")
    assert await post(client, chunk(0, 3, 9, b"lmnopq")) == (200, "")
    files = folder(hass, loaded)
    assert (files / "esphome.log.1").read_bytes() == b"abcdefgh"
    assert (files / "esphome.log").read_bytes() == b"ijklmnopq"
    assert loaded.runtime_data.upload["resumed"] == 2


async def test_a_fresh_upload_doesnt_go_on(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    await request_upload(hass)
    assert await post(client, chunk(1, 0, 8, b"abcd")) == (200, "L")
    # The dongle can't go on (its window of the file moved): from the start.
    assert await post(client, chunk(1, 0, 8, b"ABCD", fresh=True)) == (200, "L")
    assert await post(client, chunk(1, 4, 8, b"EFGH")) == (200, "L")
    assert (folder(hass, loaded) / "esphome.log.1.part").read_bytes() == b"ABCDEFGH"


async def test_a_kept_log_after_a_restart(hass: HomeAssistant, hass_storage) -> None:
    from homeassistant.setup import async_setup_component

    await async_setup_component(hass, "http", {})
    entries = []
    for title, hook in (("Volvo", "a" * 16), ("Subaru", "b" * 16)):
        entry = MockConfigEntry(
            domain=DOMAIN,
            title=title,
            data={CONF_WEBHOOK_ID: hook, CONF_CLOUDHOOK: False},
        )
        entry.add_to_hass(hass)
        entries.append(entry)
    volvo, subaru = (folder(hass, e) for e in entries)
    # A fresh log, an unfinished upload, and a log past its day: each dongle
    # has a folder of its own.
    volvo.mkdir(parents=True)
    (volvo / "esphome.log").write_text("fresh\n")
    (volvo / "esphome.log.part").write_text("half")
    subaru.mkdir(parents=True)
    (subaru / "esphome.log").write_text("old\n")
    old = time.time() - 25 * 3600
    os.utime(subaru / "esphome.log", (old, old))
    with patch(
        "homeassistant.components.persistent_notification.async_create"
    ) as notify:
        # Setting one up sets up every entry of the domain.
        assert await hass.config_entries.async_setup(entries[0].entry_id)
        await hass.async_block_till_done()
    assert (volvo / "esphome.log").exists()
    assert not (volvo / "esphome.log.part").exists()
    assert not (subaru / "esphome.log").exists()
    assert notify.call_count == 1
    assert notify.call_args.kwargs["title"] == "Volvo: log uploaded"
    # Posted again after the restart: when it arrived says it's the same log.
    arrived = dt_util.as_local(
        dt_util.utc_from_timestamp((volvo / "esphome.log").stat().st_mtime)
    ).strftime("%Y-%m-%d %H:%M")
    assert f"Uploaded {arrived};" in notify.call_args.args[1]
    # Deleting the dongle deletes its folder.
    await hass.config_entries.async_remove(entries[0].entry_id)
    await hass.async_block_till_done()
    assert not volvo.exists()
    assert subaru.exists()


async def test_dismissing_the_notification_deletes_the_log(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    """Done with it: the files go, and no notification comes back after a
    restart."""
    client = await hass_client_no_auth()
    await request_upload(hass)
    await upload(client, b"old\n", b"new\n")
    await hass.async_block_till_done()
    notification_id = f"{DOMAIN}_log_{loaded.entry_id}"
    files = folder(hass, loaded)
    assert (files / "esphome.log").exists()
    # Another notification going doesn't touch the log.
    persistent_notification.async_create(hass, "other", notification_id="other")
    persistent_notification.async_dismiss(hass, "other")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (files / "esphome.log").exists()
    await hass.services.async_call(
        "persistent_notification",
        "dismiss",
        {"notification_id": notification_id},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not (files / "esphome.log").exists()
    assert not (files / "esphome.log.1").exists()
    with patch(
        "homeassistant.components.persistent_notification.async_create"
    ) as notify:
        await hass.config_entries.async_reload(loaded.entry_id)
        await hass.async_block_till_done()
    notify.assert_not_called()


async def test_the_day_later_deletion_is_not_taken_for_a_dismissal(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    await request_upload(hass)
    await upload(client, b"", b"lines\n")
    await hass.async_block_till_done()
    files = folder(hass, loaded)
    with patch.object(Path, "unlink", autospec=True, side_effect=Path.unlink) as unlink:
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=24, seconds=1))
        await hass.async_block_till_done(wait_background_tasks=True)
    assert not (files / "esphome.log").exists()
    # Deleted once, by the timer: the dismissal it makes isn't the user's.
    assert unlink.call_count == len(("esphome.log", "esphome.log.1"))
