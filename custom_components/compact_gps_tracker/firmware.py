"""Firmware updates for a dongle that rarely sees Device Builder on Wi-Fi: an
admin uploads the image (Device Builder's "OTA format" download) in the
options; it's kept deflated in the dongle's folder (about two thirds of its
size, so less cellular data) and served at a link with a random key. While an
install waits, each answer to the dongle carries a letter; once it can
download, the dongle asks for the link, proving it has its firmware key, so
the link goes only to it, not to whoever has the webhook URL. The link
isn't Home Assistant Link's webhook relay, which can't carry a binary
download, but Home Assistant's own external address."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from aiohttp import hdrs, web
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.storage import Store

from .const import DOMAIN, OFFER_WINDOW

_LOGGER = logging.getLogger(__name__)

IMAGE_FILE = "firmware.deflate"
# Raw deflate with a 4 KB window: what ESPHome's OTA inflater on the dongle
# takes (its window is its output buffer).
_WINDOW_BITS = 12
# The dongle's app partition is 7.75 MB; its images are about 1 MB.
MAX_IMAGE_SIZE = 7 * 1024 * 1024
# What the dongle keeps of a link (FirmwareOffer::URL_MAX in its firmware).
MAX_URL = 160
VIEW_URL = "/api/compact_gps_tracker_firmware/{key}"
DATA_VIEW = f"{DOMAIN}_firmware_view"
DATA_KEYS = f"{DOMAIN}_firmware_keys"  # link key -> the image's path
STORAGE_VERSION = 1

# An ESP32 app image: its header (24 bytes), the first segment's (8), then
# the app description (esp_app_desc_t).
_IMAGE_MAGIC = 0xE9
_DESC_AT = 32
# ESPHome's build time, in every image it builds ("compiled on ..."): ESPHome
# builds reproducibly, so the app description's own time and date are empty.
_ESPHOME_BUILT = re.compile(rb"(20\d\d-\d\d-\d\d \d\d:\d\d):\d\d [+-]\d{4}")
_DESC_MAGIC = b"\x32\x54\xcd\xab"  # 0xABCD5432, little-endian
# The version ESPHome for Freematics reports with its identity, stored after
# this marker in the image ("firmware-version:0.1.0+b7f80d2")
_VERSION = re.compile(rb"firmware-version:([\x21-\x7e]{1,32})\x00")


class FirmwareError(Exception):
    """Not an image the dongle can install; the message is a translation key."""


@dataclass
class Image:
    """An uploaded image: what it is, and where the dongle downloads it."""

    image_id: str  # 16 hex digits; the dongle reports the first 8 for its running image
    md5: str  # of the image, not the deflated file
    size: int  # the image's
    project: str
    built: (
        str  # "2026-12-11 07:30" (ESPHome's), or "Dec  9 2026 00:04:12"; may be empty
    )
    key: str  # the link's random part
    version: str = ""  # as the dongle will report it ("0.1.0+b7f80d2"); may be empty

    @property
    def label(self) -> str:
        """How Home Assistant shows the version: the version the dongle will
        report when the image says (as the installed version shows), else
        when it was built; and its ID."""
        if self.version:
            return f"{self.version} ({self.image_id[:8]})"
        if built := " ".join(self.built.split()):
            return f"{built} ({self.image_id[:8]})"
        return self.image_id[:8]

    def runs_on(self, running: str | None) -> bool:
        """Whether the dongle's running image is this one. It reports the
        first 8 hex digits of the image's ID (ESP-IDF keeps only that many by
        default), not all 16."""
        return (
            running is not None
            and len(running) >= 8
            and (self.image_id.startswith(running) or running.startswith(self.image_id))
        )


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("ascii", "replace")


def deflate(data: bytes) -> bytes:
    """The image as the dongle downloads it."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, -_WINDOW_BITS, 9)
    return compressor.compress(data) + compressor.flush()


def read_image(data: bytes) -> tuple[str, str, str, str]:
    """The image's ID, project name, build time and version (empty when it
    has none); FirmwareError when it isn't an ESP32 app image."""
    if len(data) > MAX_IMAGE_SIZE:
        raise FirmwareError("image_too_large")
    if len(data) < _DESC_AT + 176 or data[0] != _IMAGE_MAGIC:
        raise FirmwareError("not_an_image")
    desc = data[_DESC_AT : _DESC_AT + 176]
    if desc[:4] != _DESC_MAGIC:
        raise FirmwareError("not_an_image")
    project = _text(desc[48:80])
    built = f"{_text(desc[96:112])} {_text(desc[80:96])}".strip()
    if not built and (match := _ESPHOME_BUILT.search(data)):
        built = match.group(1).decode()
    # esp_app_get_elf_sha256() on the dongle gives the first 8 bytes as hex
    image_id = desc[144:152].hex()
    version = match.group(1).decode() if (match := _VERSION.search(data)) else ""
    return image_id, project, built, version


def offer_proof(key: str, when: int) -> str:
    """The proof a request for the link carries: HMAC-SHA256 of "?F <time>"
    with the dongle's firmware key (hex), as 64 hex digits."""
    message = f"?F {when}".encode()
    return hmac.new(bytes.fromhex(key), message, hashlib.sha256).hexdigest()


class FirmwareStore:
    """One dongle's uploaded image."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self.folder = Path(hass.config.path(DOMAIN, entry_id))
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.firmware"
        )
        self.image: Image | None = None
        self._warned: str | None = None  # why the image couldn't be offered, last time
        self._offer_time = 0  # the newest request for the link taken (Unix s)
        self._refused = False  # a request was refused since the last taken: warned

    @property
    def path(self) -> Path:
        return self.folder / IMAGE_FILE

    async def async_load(self) -> None:
        """Restore the uploaded image, if its file is still there."""
        if not (data := await self._store.async_load()):
            return
        if await self._hass.async_add_executor_job(self._image_kept):
            self.image = Image(**data)
            self._hass.data.setdefault(DATA_KEYS, {})[self.image.key] = self.path

    def _image_kept(self) -> bool:
        return self.path.is_file()

    async def async_set(self, data: bytes) -> Image:
        """Keep a new image (FirmwareError when it isn't one), replacing any."""
        image = await self._hass.async_add_executor_job(self._keep, data)
        self._forget_key()
        self.image = image
        self._hass.data.setdefault(DATA_KEYS, {})[image.key] = self.path
        await self._store.async_save(asdict(image))
        _LOGGER.info("Firmware image %s uploaded (%d bytes)", image.label, image.size)
        return image

    def _keep(self, data: bytes) -> Image:
        """Check an image and write it deflated. In the executor, all of it:
        searching, hashing and deflating megabytes takes a while."""
        image_id, project, built, version = read_image(data)
        image = Image(
            image_id=image_id,
            md5=hashlib.md5(data).hexdigest(),  # what the dongle checks
            size=len(data),
            project=project,
            built=built,
            key=secrets.token_hex(16),
            version=version,
        )
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.path.with_name(IMAGE_FILE + ".part")
        part.write_bytes(deflate(data))
        part.replace(self.path)
        return image

    async def async_remove(self) -> None:
        """Delete the image (the entry was deleted, or the admin removed it)."""
        self._forget_key()
        self.image = None
        await self._store.async_remove()
        await self._hass.async_add_executor_job(
            lambda: self.path.unlink(missing_ok=True)
        )

    def async_stop(self) -> None:
        """Stop serving the image (the entry is unloaded)."""
        self._forget_key()

    def _forget_key(self) -> None:
        if self.image is not None:
            self._hass.data.get(DATA_KEYS, {}).pop(self.image.key, None)

    def check_request(self, request: bytes, key: str, now: int, name: str) -> bool:
        """Whether a request for the link ("?F <time> <proof>") proves the
        firmware key, within OFFER_WINDOW of now and newer than the last one
        taken. A refusal is logged once until a request is taken again."""
        parts = request.split(b" ")
        when = int(parts[1]) if len(parts) == 3 and parts[1].isdigit() else None
        if (
            when is not None
            and parts[0] == b"?F"
            and abs(now - when) <= OFFER_WINDOW
            and when > self._offer_time
            and hmac.compare_digest(parts[2], offer_proof(key, when).encode())
        ):
            self._offer_time = when
            self._refused = False
            return True
        if not self._refused:
            _LOGGER.warning(
                "%s asked for its firmware update without its firmware key: set "
                "the dongle's ha_firmware_key to the key in this integration's "
                "options, and check its clock (a request is good for %d minutes). "
                "A dongle built before the key existed needs one build from "
                "Device Builder first",
                name,
                OFFER_WINDOW // 60,
            )
            self._refused = True
        return False

    def url(self) -> str:
        """The image's link: Home Assistant's external HTTPS address (Home
        Assistant Cloud's remote access counts, its webhook relay doesn't).
        FirmwareError when there's none, or it's too long for the dongle."""
        # Installing needs an image, and removing it withdraws the install
        assert self.image is not None
        try:
            base = get_url(
                self._hass,
                allow_internal=False,
                allow_ip=False,
                require_ssl=True,
                allow_cloud=True,
            )
        except NoURLAvailableError as err:
            raise FirmwareError("no_external_url") from err
        url = base + VIEW_URL.format(key=self.image.key)
        if len(url) > MAX_URL:
            raise FirmwareError("url_too_long")
        return url

    def offer(self) -> str | None:
        """The second line of the answer to the dongle's request for the link:
        "<md5> <size> <url>", the image's MD5 and size; None when it can't be
        offered."""
        try:
            url = self.url()
        except FirmwareError as err:
            if str(err) != self._warned:
                _LOGGER.warning("The firmware update can't be offered: %s", err)
                self._warned = str(err)
            return None
        self._warned = None
        assert self.image is not None  # url() needs one
        return f"{self.image.md5} {self.image.size} {url}"


def async_register_view(hass: HomeAssistant) -> None:
    """Serve the uploaded images (once, for every dongle)."""
    if not hass.data.get(DATA_VIEW):
        hass.http.register_view(FirmwareView())
        hass.data[DATA_VIEW] = True


class FirmwareView(HomeAssistantView):
    """An uploaded image, for the dongle: no login (it has none), only the
    link's random key, which only the dongle's answers carry."""

    url = VIEW_URL
    name = "api:compact_gps_tracker:firmware"
    requires_auth = False

    async def get(self, request: web.Request, key: str) -> web.StreamResponse:
        """The image, deflated."""
        hass = request.app[KEY_HASS]
        path: Path | None = hass.data.get(DATA_KEYS, {}).get(key)
        if path is None or not await hass.async_add_executor_job(path.is_file):
            return web.Response(status=404)
        _LOGGER.info("A dongle is downloading its firmware update")
        return web.FileResponse(
            path, headers={hdrs.CONTENT_TYPE: "application/octet-stream"}
        )
