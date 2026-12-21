"""Add a dongle: name it, and get the webhook URL for its ESPHome config."""

from __future__ import annotations

import secrets
from typing import Any, override

import voluptuous as vol
from homeassistant.components import webhook
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import FileSelector, FileSelectorConfig

from .const import (
    CONF_CLOUDHOOK,
    CONF_FIRMWARE,
    CONF_FIRMWARE_KEY,
    CONF_REMOVE_FIRMWARE,
    CONF_UPDATE_OVER_CELLULAR,
    CONF_WEBHOOK_ID,
    DOMAIN,
)
from .firmware import FirmwareError


def _form(schema: Any) -> Any:
    """A schema in whatever type this Home Assistant takes.

    From 2026.10 Home Assistant validates with probatio and makes `import
    voluptuous` load it, so at run time this already is a probatio schema; only
    the static types differ.
    """
    return schema


class CompactGpsConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per dongle, each with its own webhook."""

    VERSION = 1

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Firmware updates."""
        return CompactGpsOptionsFlow()

    async def _async_webhook_url(self, webhook_id: str) -> tuple[str, bool] | None:
        """The address the dongle posts to, and whether it's a cloud one.

        The dongle is out on the internet and only speaks HTTPS: Home Assistant
        Cloud's address when there's a subscription, otherwise Home
        Assistant's own external HTTPS address; None when there's neither.
        """
        if "cloud" in self.hass.config.components:
            # Imported only when it's loaded: cloud pulls in much of Home Assistant.
            from homeassistant.components import cloud  # noqa: PLC0415

            if cloud.async_active_subscription(self.hass) and cloud.async_is_connected(
                self.hass
            ):
                url = await cloud.async_get_or_create_cloudhook(self.hass, webhook_id)
                return url, True
        try:
            base = get_url(
                self.hass,
                allow_internal=False,
                allow_ip=False,
                require_ssl=True,
                allow_cloud=False,
            )
        except NoURLAvailableError:
            return None
        return f"{base}{webhook.async_generate_path(webhook_id)}", False

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name the dongle (the car it's in)."""
        if user_input is None:
            return self.async_show_form(
                step_id="user",
                data_schema=_form(vol.Schema({vol.Required(CONF_NAME): str})),
            )
        webhook_id = webhook.async_generate_id()
        found = await self._async_webhook_url(webhook_id)
        if found is None:
            return self.async_abort(reason="no_https_url")
        url, cloudhook = found
        key = secrets.token_hex(16)
        return self.async_create_entry(
            title=user_input[CONF_NAME],
            data={
                CONF_WEBHOOK_ID: webhook_id,
                CONF_CLOUDHOOK: cloudhook,
                CONF_FIRMWARE_KEY: key,
            },
            description_placeholders={"webhook_url": url, "firmware_key": key},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the webhook URL again (and switch to the cloud one if it's new)."""
        entry = self._get_reconfigure_entry()
        if user_input is None:
            return self.async_show_form(step_id="reconfigure")
        found = await self._async_webhook_url(entry.data[CONF_WEBHOOK_ID])
        if found is None:
            return self.async_abort(reason="no_https_url")
        url, cloudhook = found
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_CLOUDHOOK: cloudhook}
        )
        return self.async_abort(
            reason="webhook_url",
            description_placeholders={
                "webhook_url": url,
                "firmware_key": entry.data[CONF_FIRMWARE_KEY],
            },
        )


def _read_upload(hass: HomeAssistant, file_id: str) -> bytes:
    """An uploaded file's content (in the executor: file_upload deletes it after)."""
    with process_uploaded_file(hass, file_id) as path:
        return path.read_bytes()


class CompactGpsOptionsFlow(OptionsFlow):
    """Upload a firmware image for the dongle's update entity, choose whether
    it may download over cellular, or remove the image."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The firmware options."""
        device = self.config_entry.runtime_data
        updates = device.updates
        assert updates is not None  # set up with the entry
        over_cellular = self.config_entry.options.get(CONF_UPDATE_OVER_CELLULAR, False)
        errors: dict[str, str] = {}
        if user_input is not None:
            over_cellular = user_input[CONF_UPDATE_OVER_CELLULAR]
            if (file_id := user_input.get(CONF_FIRMWARE)) is not None:
                data = await self.hass.async_add_executor_job(
                    _read_upload, self.hass, file_id
                )
                try:
                    await updates.async_set(data)
                except FirmwareError as err:
                    errors[CONF_FIRMWARE] = str(err)
            elif user_input.get(CONF_REMOVE_FIRMWARE):
                await updates.async_remove()
                device.async_request_update(None)
            if not errors:
                if device.update_waiting:
                    device.async_request_update(over_cellular)  # the new choice
                device.async_firmware_changed()
                return self.async_create_entry(
                    data={CONF_UPDATE_OVER_CELLULAR: over_cellular}
                )
        schema: dict[Any, Any] = {
            vol.Optional(CONF_FIRMWARE): FileSelector(
                FileSelectorConfig(accept=".bin")
            ),
            vol.Required(CONF_UPDATE_OVER_CELLULAR, default=over_cellular): bool,
        }
        if updates.image is not None:
            schema[vol.Required(CONF_REMOVE_FIRMWARE, default=False)] = bool
        return self.async_show_form(
            step_id="init",
            data_schema=_form(vol.Schema(schema)),
            errors=errors,
            description_placeholders={
                "image": updates.image.label if updates.image else "-",
                "firmware_key": self.config_entry.data[CONF_FIRMWARE_KEY],
            },
        )
