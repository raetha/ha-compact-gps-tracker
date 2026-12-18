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

from . import CompactGpsConfigEntry
from .const import (
    DOMAIN,
    REQUEST_CLEAR_LOG,
    REQUEST_KEEP_AWAKE,
    REQUEST_RESTART,
    REQUEST_UPLOAD_LOG,
)
from .entity import CompactGpsEntity

# Nothing is polled or sent: a request waits in Home Assistant for the dongle.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CompactGpsRequestDescription(SwitchEntityDescription):
    """A request and its letter in the webhook's answer."""

    request: str


REQUESTS: tuple[CompactGpsRequestDescription, ...] = (
    CompactGpsRequestDescription(
        key="keep_awake",
        translation_key="keep_awake",
        entity_category=EntityCategory.CONFIG,
        request=REQUEST_KEEP_AWAKE,
    ),
    CompactGpsRequestDescription(
        key="upload_log",
        translation_key="upload_log",
        entity_category=EntityCategory.CONFIG,
        request=REQUEST_UPLOAD_LOG,
    ),
    CompactGpsRequestDescription(
        key="clear_log",
        translation_key="clear_log",
        entity_category=EntityCategory.CONFIG,
        request=REQUEST_CLEAR_LOG,
    ),
    CompactGpsRequestDescription(
        key="restart",
        translation_key="restart",
        entity_category=EntityCategory.CONFIG,
        request=REQUEST_RESTART,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CompactGpsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The requests."""
    # The OBD requests went: listening (it heard nothing on a car with a
    # gateway) and the reading request (the dongle reads on every trip anyway).
    # Their switches go from the registry too.
    registry = er.async_get(hass)
    for key in ("vehicle_listen", "vehicle_read"):
        if entity_id := registry.async_get_entity_id(
            Platform.SWITCH, DOMAIN, f"{entry.entry_id}_{key}"
        ):
            registry.async_remove(entity_id)
    async_add_entities(CompactGpsRequest(entry, desc) for desc in REQUESTS)


class CompactGpsRequest(CompactGpsEntity, SwitchEntity):
    """On while the request waits: for the dongle's next batch (stay awake,
    clear log, restart), or until its log has arrived (upload log).
    Turning it off withdraws it."""

    entity_description: CompactGpsRequestDescription
    # A request is for a dongle that isn't reporting, whatever the reason.
    _kept_when_overdue = True

    def __init__(
        self, entry: CompactGpsConfigEntry, description: CompactGpsRequestDescription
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
