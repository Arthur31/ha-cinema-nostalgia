"""Config Flow et Options Flow pour Cinema Nostalgia."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_MIN_SCORE,
    CONF_RADARR_API_KEY,
    CONF_RADARR_QUALITY_PROFILE_ID,
    CONF_RADARR_ROOT_FOLDER,
    CONF_RADARR_SEARCH_ON_ADD,
    CONF_RADARR_URL,
    DEFAULT_MIN_SCORE,
    DEFAULT_SEARCH_ON_ADD,
    DOMAIN,
)


async def _fetch_radarr_options(
    hass: HomeAssistant, url: str, api_key: str
) -> tuple[list[str], dict[str, str]]:
    """Interroge Radarr pour récupérer les root folders et quality profiles."""
    base = url.rstrip("/")
    headers = {"X-Api-Key": api_key}
    session = async_get_clientsession(hass)
    timeout = aiohttp.ClientTimeout(total=10)

    async with session.get(
        f"{base}/api/v3/rootfolder", headers=headers, timeout=timeout
    ) as resp:
        resp.raise_for_status()
        folders_data = await resp.json()
        folders = [
            f["path"] for f in folders_data if isinstance(f, dict) and f.get("path")
        ]

    async with session.get(
        f"{base}/api/v3/qualityprofile", headers=headers, timeout=timeout
    ) as resp:
        resp.raise_for_status()
        profiles_data = await resp.json()
        profiles = {
            str(p["id"]): p["name"]
            for p in profiles_data
            if isinstance(p, dict) and p.get("id") and p.get("name")
        }

    if not folders or not profiles:
        raise ValueError(
            "Aucun dossier racine ou profil de qualité trouvé dans Radarr."
        )
    return folders, profiles


def _base_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_MIN_SCORE, default=defaults.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10.0,
                    max=22.0,
                    step=0.5,
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_RADARR_URL,
                description={"suggested_value": defaults.get(CONF_RADARR_URL, "")},
            ): str,
            vol.Optional(
                CONF_RADARR_API_KEY,
                description={"suggested_value": defaults.get(CONF_RADARR_API_KEY, "")},
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        }
    )


class CinemaNostalgiaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Flux d'installation initiale."""

    VERSION = 1

    def __init__(self) -> None:
        self._draft: dict[str, Any] = {}
        self._folders: list[str] = []
        self._profiles: dict[str, str] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        errors: dict[str, str] = {}
        if user_input is not None:
            radarr_url = (user_input.get(CONF_RADARR_URL) or "").strip()
            radarr_key = (user_input.get(CONF_RADARR_API_KEY) or "").strip()

            self._draft = {
                CONF_MIN_SCORE: user_input[CONF_MIN_SCORE],
                CONF_RADARR_URL: radarr_url,
                CONF_RADARR_API_KEY: radarr_key,
            }

            if bool(radarr_url) != bool(radarr_key):
                errors["base"] = "incomplete_radarr_settings"
            elif radarr_url:
                try:
                    self._folders, self._profiles = await _fetch_radarr_options(
                        self.hass, radarr_url, radarr_key
                    )
                    return await self.async_step_radarr()
                except (
                    aiohttp.ClientError,
                    TimeoutError,
                    ValueError,
                    KeyError,
                    TypeError,
                ):
                    errors["base"] = "cannot_connect_radarr"
            else:
                return self.async_create_entry(
                    title="Cinema Nostalgia", data=self._draft
                )

        return self.async_show_form(
            step_id="user", data_schema=_base_schema(self._draft), errors=errors
        )

    async def async_step_radarr(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            self._draft.update(user_input)
            return self.async_create_entry(title="Cinema Nostalgia", data=self._draft)

        profile_options = [
            selector.SelectOptionDict(value=k, label=v)
            for k, v in self._profiles.items()
        ]
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_RADARR_ROOT_FOLDER, default=self._folders[0]
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=self._folders)
                ),
                vol.Required(
                    CONF_RADARR_QUALITY_PROFILE_ID,
                    default=next(iter(self._profiles.keys())),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=profile_options)
                ),
                vol.Required(
                    CONF_RADARR_SEARCH_ON_ADD, default=DEFAULT_SEARCH_ON_ADD
                ): bool,
            }
        )
        return self.async_show_form(step_id="radarr", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return CinemaNostalgiaOptionsFlow(config_entry)


class CinemaNostalgiaOptionsFlow(config_entries.OptionsFlow):
    """Permet de modifier le seuil ou la configuration Radarr après installation."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry
        self._draft: dict[str, Any] = {}
        self._folders: list[str] = []
        self._profiles: dict[str, str] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        current = {**self._entry.data, **self._entry.options}
        errors: dict[str, str] = {}

        if user_input is not None:
            radarr_url = (user_input.get(CONF_RADARR_URL) or "").strip()
            radarr_key = (user_input.get(CONF_RADARR_API_KEY) or "").strip()
            self._draft = {
                CONF_MIN_SCORE: user_input[CONF_MIN_SCORE],
                CONF_RADARR_URL: radarr_url,
                CONF_RADARR_API_KEY: radarr_key,
            }

            if bool(radarr_url) != bool(radarr_key):
                errors["base"] = "incomplete_radarr_settings"
            elif radarr_url:
                try:
                    self._folders, self._profiles = await _fetch_radarr_options(
                        self.hass, radarr_url, radarr_key
                    )
                    return await self.async_step_radarr()
                except (
                    aiohttp.ClientError,
                    TimeoutError,
                    ValueError,
                    KeyError,
                    TypeError,
                ):
                    errors["base"] = "cannot_connect_radarr"
            else:
                return self.async_create_entry(title="", data=self._draft)

        return self.async_show_form(
            step_id="init",
            data_schema=_base_schema(self._draft or current),
            errors=errors,
        )

    async def async_step_radarr(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        current = {**self._entry.data, **self._entry.options}
        if user_input is not None:
            self._draft.update(user_input)
            return self.async_create_entry(title="", data=self._draft)

        profile_options = [
            selector.SelectOptionDict(value=k, label=v)
            for k, v in self._profiles.items()
        ]
        default_folder = current.get(CONF_RADARR_ROOT_FOLDER, self._folders[0])
        if default_folder not in self._folders:
            default_folder = self._folders[0]

        default_profile = str(
            current.get(
                CONF_RADARR_QUALITY_PROFILE_ID, next(iter(self._profiles.keys()))
            )
        )
        if default_profile not in self._profiles:
            default_profile = next(iter(self._profiles.keys()))

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_RADARR_ROOT_FOLDER, default=default_folder
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=self._folders)
                ),
                vol.Required(
                    CONF_RADARR_QUALITY_PROFILE_ID, default=default_profile
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=profile_options)
                ),
                vol.Required(
                    CONF_RADARR_SEARCH_ON_ADD,
                    default=current.get(
                        CONF_RADARR_SEARCH_ON_ADD, DEFAULT_SEARCH_ON_ADD
                    ),
                ): bool,
            }
        )
        return self.async_show_form(step_id="radarr", data_schema=schema)
