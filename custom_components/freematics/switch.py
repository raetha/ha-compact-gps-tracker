"""Requests for the dongle, waiting for its next batch: it can't be reached
otherwise, asleep or behind its carrier's NAT."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FreematicsConfigEntry
from .const import (
    DOMAIN,
    REQUEST_KEEP_AWAKE,
    REQUEST_UPLOAD_LOG,
    REQUEST_VEHICLE_READ,
)
from .entity import FreematicsEntity

# Nothing is polled or sent: a request waits in Home Assistant for the dongle.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class FreematicsRequestDescription(SwitchEntityDescription):
    """A request and its letter in the webhook's answer."""

    request: str


REQUESTS: tuple[FreematicsRequestDescription, ...] = (
    FreematicsRequestDescription(
        key="keep_awake",
        translation_key="keep_awake",
        entity_category=EntityCategory.CONFIG,
        request=REQUEST_KEEP_AWAKE,
    ),
    FreematicsRequestDescription(
        key="upload_log",
        translation_key="upload_log",
        entity_category=EntityCategory.CONFIG,
        request=REQUEST_UPLOAD_LOG,
    ),
    # For a dongle with the optional OBD packages: off by default
    FreematicsRequestDescription(
        key="vehicle_read",
        translation_key="vehicle_read",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        request=REQUEST_VEHICLE_READ,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FreematicsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The requests."""
    # The OBD listen request went with the dongle's listening (it heard nothing
    # on a car with a gateway): its switch goes from the registry too.
    registry = er.async_get(hass)
    if entity_id := registry.async_get_entity_id(
        Platform.SWITCH, DOMAIN, f"{entry.entry_id}_vehicle_listen"
    ):
        registry.async_remove(entity_id)
    async_add_entities(FreematicsRequest(entry, desc) for desc in REQUESTS)


class FreematicsRequest(FreematicsEntity, SwitchEntity):
    """On while the request waits: for the dongle's next batch (stay awake,
    OBD reading), or until its log has arrived (upload log).
    Turning it off withdraws it."""

    entity_description: FreematicsRequestDescription
    # A request is for a dongle that isn't reporting, whatever the reason.
    _kept_when_overdue = True

    def __init__(
        self, entry: FreematicsConfigEntry, description: FreematicsRequestDescription
    ) -> None:
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool:
        """Whether the request is waiting."""
        return self.entity_description.request in self.device.requests

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Make the request wait for the dongle's next batch."""
        self.device.async_set_request(self.entity_description.request, True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Withdraw the request."""
        self.device.async_set_request(self.entity_description.request, False)
