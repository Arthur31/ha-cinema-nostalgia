"""Home Assistant actions for Cinema Nostalgia."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .coordinator import CinemaNostalgiaCoordinator


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register actions independently of config entry setup."""

    def get_coordinator() -> CinemaNostalgiaCoordinator:
        coordinator = next(iter(hass.data.get(DOMAIN, {}).values()), None)
        if coordinator is None:
            raise HomeAssistantError("Cinema Nostalgia is not loaded.")
        return coordinator

    async def add_to_radarr(call: ServiceCall) -> None:
        await get_coordinator().async_add_movie_to_radarr(
            call.data["tmdb_id"], call.data.get("title"), call.data.get("year")
        )

    async def mark_seen(call: ServiceCall) -> None:
        await get_coordinator().async_mark_today_as_seen()

    async def repick_today(call: ServiceCall) -> None:
        await get_coordinator().async_repick_today()

    async def reset_seen(call: ServiceCall) -> None:
        await get_coordinator().async_reset_seen_movies()

    hass.services.async_register(
        DOMAIN,
        "add_to_radarr",
        add_to_radarr,
        schema=vol.Schema(
            {
                vol.Required("tmdb_id"): vol.All(
                    cv.positive_int, vol.Range(min=1, max=2147483647)
                ),
                vol.Optional("title"): cv.string,
                vol.Optional("year"): vol.All(
                    cv.positive_int, vol.Range(min=1, max=9999)
                ),
            }
        ),
    )
    hass.services.async_register(DOMAIN, "mark_seen", mark_seen, schema=vol.Schema({}))
    hass.services.async_register(
        DOMAIN, "repick_today", repick_today, schema=vol.Schema({})
    )
    hass.services.async_register(
        DOMAIN, "reset_seen", reset_seen, schema=vol.Schema({})
    )
