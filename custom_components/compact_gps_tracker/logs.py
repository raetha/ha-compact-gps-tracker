"""The dongle's log, uploaded when asked (the Upload log request): kept a day
in Home Assistant's config folder, one folder per dongle, and served only
behind Home Assistant's login, through links in a notification. Dismissing
the notification deletes the files: done with them, and nothing comes back."""

from __future__ import annotations

import asyncio
import html
import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from aiohttp import hdrs, web
from homeassistant.components import persistent_notification
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import translation
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .compact import LogChunk
from .const import DOMAIN, REQUEST_UPLOAD_LOG
from .device import CompactGpsDevice

_LOGGER = logging.getLogger(__name__)

# By file number in a chunk: the dongle's current file, and the one before.
LOG_FILES = ("esphome.log", "esphome.log.1")
KEPT_FOR = timedelta(hours=24)
# A dongle keeps at most two files of sd_log_max_size (1 MB by default).
MAX_FILE_SIZE = 16 * 1024 * 1024
VIEW_URL = "/api/compact_gps_tracker/{entry_id}/{name}"
DATA_VIEW = f"{DOMAIN}_log_view"


def _part(path: Path) -> Path:
    return path.with_name(path.name + ".part")


class LogStore:
    """One dongle's uploaded log: receives its chunks, keeps the files, and
    deletes them KEPT_FOR after they arrived."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        name: str,
        device: CompactGpsDevice,
    ) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._name = name
        self._device = device
        self.folder = Path(hass.config.path(DOMAIN, entry_id))
        self._file: int | None = None  # the file whose chunks are expected
        self._received = 0
        self._size1 = 0  # the first file's size, in the upload under way
        # One chunk at a time: one sent again while the first is still being
        # written would be written twice.
        self._taking = asyncio.Lock()
        self._unsub_expire: CALLBACK_TYPE | None = None
        self._unsub_dismiss: CALLBACK_TYPE | None = None
        self._dismissing = False  # our own dismissal, not the user's

    @property
    def _notification_id(self) -> str:
        return f"{DOMAIN}_log_{self._entry_id}"

    async def async_start(self) -> None:
        """After a restart: delete an expired log (and unfinished uploads),
        or link a kept one again (the notification and its links don't
        survive a restart)."""
        self._unsub_dismiss = persistent_notification.async_register_callback(
            self._hass, self._notifications_changed
        )
        kept = await self._hass.async_add_executor_job(self._tidy)
        if kept is None:
            return
        arrived, names = kept
        if dt_util.utcnow() >= arrived + KEPT_FOR:
            await self._async_delete()
        else:
            await self._async_announce(arrived, names)

    @callback
    def async_stop(self) -> None:
        """The entry is unloading: stop the timer and stop watching the
        notification; the files stay."""
        self._stop_expiry()
        if self._unsub_dismiss is not None:
            self._unsub_dismiss()
            self._unsub_dismiss = None

    @callback
    def _stop_expiry(self) -> None:
        if self._unsub_expire is not None:
            self._unsub_expire()
            self._unsub_expire = None

    @callback
    def _notifications_changed(
        self,
        update: persistent_notification.UpdateType,
        notifications: dict[str, persistent_notification.Notification],
    ) -> None:
        """The user dismissed the notification: delete the files, so it isn't
        posted again after a restart."""
        if (
            update != persistent_notification.UpdateType.REMOVED
            or self._notification_id not in notifications
            or self._dismissing
        ):
            return
        _LOGGER.debug("%s: the log notification was dismissed", self._name)
        self._stop_expiry()
        self._hass.async_add_executor_job(self._delete_files)

    async def async_remove(self) -> None:
        """Delete the folder (the entry was deleted)."""
        self.async_stop()
        persistent_notification.async_dismiss(self._hass, self._notification_id)
        await self._hass.async_add_executor_job(
            shutil.rmtree,
            self.folder,
            True,  # ignore_errors
        )

    def _tidy(self) -> tuple[datetime, list[str]] | None:
        """Drop unfinished uploads; when the kept log arrived and its files'
        names (None: none is kept)."""
        if not self.folder.is_dir():
            return None
        for part in self.folder.glob("*.part"):
            part.unlink()
        names = self._kept()
        if not names:
            return None
        arrived = max((self.folder / name).stat().st_mtime for name in names)
        return dt_util.utc_from_timestamp(arrived), names

    def _kept(self) -> list[str]:
        """The names of the files kept."""
        return [name for name in LOG_FILES if (self.folder / name).is_file()]

    async def async_chunk(self, chunk: LogChunk) -> tuple[int, str]:
        """Take a chunk; returns the HTTP status for the dongle and, with 409,
        where to go on ("@<file>,<offset>"; none: start over).

        200; 400 for one that can't be right; 409 for one out of turn, with
        where this upload is (a chunk Home Assistant got after the dongle gave
        up on it, then sent again smaller, puts them out of step). A
        dongle that woke with an upload unfinished starts at the first file's
        beginning without the fresh flag: if this upload of that file (same
        size) is under way, the 409 tells it where to go on, so an upload
        survives the dongle sleeping (the current file only grows).
        """
        async with self._taking:
            return await self._async_take(chunk)

    async def _async_take(self, chunk: LogChunk) -> tuple[int, str]:
        if REQUEST_UPLOAD_LOG not in self._device.requests:
            # Withdrawn: the answer no longer asks for it, so the dongle stops.
            return 200, ""
        stats = self._device.upload
        if chunk.size > MAX_FILE_SIZE or chunk.offset + len(chunk.data) > chunk.size:
            return self._refuse(400, f"a chunk past its file's size ({chunk.size})"), ""
        if chunk.file == 1 and chunk.offset == 0:
            if (
                not chunk.fresh
                and self._file is not None
                and chunk.size == self._size1
                and (self._file == 0 or self._received > 0)
            ):
                stats["resumed"] = stats.get("resumed", 0) + 1
                _LOGGER.info(
                    "%s goes on with its log upload (file %s at %s)",
                    self._name,
                    self._file,
                    self._received,
                )
                return 409, f"@{self._file},{self._received}"
            self._file, self._received = 1, 0  # a new upload begins
            self._size1 = chunk.size
            stats["started"] = dt_util.utcnow().isoformat()
            stats["sizes"] = [chunk.size, None]
            _LOGGER.info("%s is uploading its log", self._name)
        if chunk.file != self._file or chunk.offset != self._received:
            if chunk.file == self._file and chunk.offset + len(chunk.data) == (
                self._received
            ):
                return 200, ""  # sent again: the dongle missed our answer
            if self._file is None:
                return self._refuse(409, f"file {chunk.file} with no upload"), ""
            # Out of step with an upload under way (a chunk that arrived after
            # the dongle gave up on it, then sent again smaller): where to go on
            stats["realigned"] = stats.get("realigned", 0) + 1
            _LOGGER.debug(
                "%s sent file %s at %s; going on at file %s at %s",
                self._name,
                chunk.file,
                chunk.offset,
                self._file,
                self._received,
            )
            return 409, f"@{self._file},{self._received}"
        stats["chunks"] = stats.get("chunks", 0) + 1
        stats["bytes"] = stats.get("bytes", 0) + len(chunk.data)
        if chunk.file == 0:
            stats.setdefault("sizes", [None, None])[1] = chunk.size
        path = self.folder / LOG_FILES[chunk.file]
        await self._hass.async_add_executor_job(
            self._write, _part(path), chunk.offset == 0, chunk.data
        )
        self._received += len(chunk.data)
        if self._received < chunk.size:
            return 200, ""
        if chunk.file == 1:
            self._file, self._received = 0, 0
            return 200, ""
        self._file = None
        stats["finished"] = dt_util.utcnow().isoformat()
        names = await self._hass.async_add_executor_job(self._finish)
        self._device.async_set_request(REQUEST_UPLOAD_LOG, False)
        _LOGGER.info("%s uploaded its log", self._name)
        await self._async_announce(dt_util.utcnow(), names)
        return 200, ""

    def _refuse(self, status: int, why: str) -> int:
        stats = self._device.upload
        refused = stats.setdefault("refused", {})
        refused[str(status)] = refused.get(str(status), 0) + 1
        stats["last_refusal"] = why
        _LOGGER.warning("%s's log upload: refused %s (%s)", self._name, why, status)
        return status

    def _write(self, part: Path, new: bool, data: bytes) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with part.open("wb" if new else "ab") as f:
            f.write(data)

    def _finish(self) -> list[str]:
        """The upload's files replace the kept ones; an empty one isn't kept.
        Returns the names of the files kept."""
        for name in LOG_FILES:
            path = self.folder / name
            part = _part(path)
            if part.is_file() and part.stat().st_size:
                part.replace(path)
            else:
                part.unlink(missing_ok=True)
                path.unlink(missing_ok=True)
        return self._kept()

    async def _async_announce(self, arrived: datetime, names: list[str]) -> None:
        """A notification linking the files kept (names), until they're
        deleted, in Home Assistant's language (its text is kept with the
        exceptions': the one section of an integration's translations free text
        may go in)."""
        texts = await translation.async_get_translations(
            self._hass, self._hass.config.language, "exceptions", {DOMAIN}
        )

        def text(key: str, **values: str) -> str:
            return texts[f"component.{DOMAIN}.exceptions.{key}.message"].format(
                **values
            )

        title = text("log_uploaded_title", name=self._name)
        expires = arrived + KEPT_FOR
        if not names:
            persistent_notification.async_create(
                self._hass,
                text("log_empty"),
                title=title,
                notification_id=self._notification_id,
            )
            return
        # HTML links with a target: Home Assistant's frontend handles a click
        # on a plain link to its own origin as in-app navigation (to its
        # dashboard), never reaching this view; with a target it lets the
        # browser load it (is-navigation-click.ts).
        links = " · ".join(
            f'<a href="{html.escape(self._link(name, expires - dt_util.utcnow()))}"'
            f' target="_blank">{name}</a>'
            for name in names
        )
        # Posted again after a restart (notifications don't survive one): the
        # time it arrived says it's the same log, not a new upload.
        persistent_notification.async_create(
            self._hass,
            text(
                "log_uploaded",
                links=links,
                uploaded=dt_util.as_local(arrived).strftime("%Y-%m-%d %H:%M"),
                deleted=dt_util.as_local(expires).strftime("%Y-%m-%d %H:%M"),
            ),
            title=title,
            notification_id=self._notification_id,
        )
        self._stop_expiry()
        self._unsub_expire = async_track_point_in_utc_time(
            self._hass, self._expired, expires
        )

    def _link(self, name: str, lifetime: timedelta) -> str:
        return async_sign_path(
            self._hass,
            VIEW_URL.format(entry_id=self._entry_id, name=name),
            lifetime,
            use_content_user=True,
        )

    async def _expired(self, now: datetime) -> None:
        self._unsub_expire = None
        await self._async_delete()

    async def _async_delete(self) -> None:
        self._dismissing = True
        persistent_notification.async_dismiss(self._hass, self._notification_id)
        self._dismissing = False
        await self._hass.async_add_executor_job(self._delete_files)
        _LOGGER.debug("%s: the uploaded log was deleted", self._name)

    def _delete_files(self) -> None:
        for name in LOG_FILES:
            (self.folder / name).unlink(missing_ok=True)


@callback
def async_register_view(hass: HomeAssistant) -> None:
    """Serve the uploaded logs (once, for every dongle)."""
    if not hass.data.get(DATA_VIEW):
        hass.http.register_view(LogView())
        hass.data[DATA_VIEW] = True


class LogView(HomeAssistantView):
    """A dongle's uploaded log file, behind Home Assistant's login (or a
    signed link from the notification)."""

    url = VIEW_URL
    name = "api:compact_gps_tracker:log"
    requires_auth = True

    async def get(
        self, request: web.Request, entry_id: str, name: str
    ) -> web.StreamResponse:
        """The file, as a download named after the dongle."""
        hass = request.app[KEY_HASS]
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or name not in LOG_FILES:
            return web.Response(status=404)
        path = Path(hass.config.path(DOMAIN, entry_id, name))
        if not await hass.async_add_executor_job(path.is_file):
            return web.Response(status=404)
        return web.FileResponse(
            path,
            headers={
                hdrs.CONTENT_TYPE: "text/plain; charset=utf-8",
                hdrs.CONTENT_DISPOSITION: (
                    f'attachment; filename="{slugify(entry.title)}-{name}"'
                ),
            },
        )
