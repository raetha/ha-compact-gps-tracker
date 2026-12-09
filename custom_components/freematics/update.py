"""The dongle's firmware: the image it runs, and the one uploaded in the
options (firmware.py), which installing asks it to download."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FreematicsConfigEntry
from .const import CONF_UPDATE_OVER_CELLULAR, DOMAIN
from .entity import FreematicsEntity
from .firmware import FirmwareError

# Nothing is polled: the dongle reports its image with its identity.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FreematicsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The firmware, once the dongle reports its image (it takes updates)."""
    entry.async_on_unload(
        entry.runtime_data.async_when_image(
            lambda: async_add_entities([FreematicsFirmware(entry)])
        )
    )


class FreematicsFirmware(FreematicsEntity, UpdateEntity):
    """The uploaded image is the latest version whether it's newer or older
    than the running one (installing an older one rolls back). Installing
    waits for the dongle's next batch, then for a network it may download on;
    in progress until it reports running the image."""

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    )
    # An update is for a dongle that isn't reporting, whatever the reason.
    _kept_when_overdue = True

    def __init__(self, entry: FreematicsConfigEntry) -> None:
        super().__init__(entry, "firmware")
        self._entry = entry

    @property
    @override
    def installed_version(self) -> str | None:
        """The running image: its build time when it's the uploaded one, else
        the firmware version and the image's ID (the entity exists once the
        dongle has reported it)."""
        running = self.device.image or ""
        updates = self.device.updates
        if updates is not None and updates.image is not None:
            if updates.image.image_id == running:
                return updates.image.label
        if self.device.firmware:
            return f"{self.device.firmware} ({running[:8]})"
        return running[:8]

    @property
    @override
    def latest_version(self) -> str | None:
        """The uploaded image, or the running one when none is uploaded."""
        updates = self.device.updates
        if updates is not None and updates.image is not None:
            return updates.image.label
        return self.installed_version

    @property
    @override
    def title(self) -> str | None:
        """The uploaded image's ESPHome name."""
        updates = self.device.updates
        return updates.image.project if updates and updates.image else None

    @property
    @override
    def in_progress(self) -> bool:
        """While the install waits for the dongle."""
        return self.device.update_waiting

    @override
    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """Any other image is an update: images carry no version order, and an
        older one is how to roll back."""
        return latest_version != installed_version

    @override
    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        """Ask the dongle to install the uploaded image."""
        updates = self.device.updates
        assert updates is not None  # set up with the entry
        try:
            updates.url()
        except FirmwareError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key=f"update_{err}"
            ) from err
        self.device.async_request_update(
            self._entry.options.get(CONF_UPDATE_OVER_CELLULAR, False)
        )
