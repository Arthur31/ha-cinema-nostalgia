"""Cinema Nostalgia integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import CinemaNostalgiaCoordinator
from .services import async_setup_services

PLATFORMS = [Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions."""
    async_setup_services(hass)
    return True


def _migrate_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Rename shipped French sensor IDs and remove superseded entities."""
    registry = er.async_get(hass)
    prefix = f"{entry.entry_id}_"
    sensors = {"daily_movie": ("film_du_jour", "daily_movie")}
    for slot in range(1, 8):
        new_name = f"movie_{slot}"
        sensors[f"title_slot_{slot}"] = sensors[new_name] = (f"titre_{slot}", new_name)
    obsolete = {"daily_poster", *(f"poster_slot_{slot}" for slot in range(1, 8))}
    obsolete.update({"mark_seen", "repick_today", "reset_seen", "add_radarr"})

    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if not entity.unique_id.startswith(prefix):
            continue
        suffix = entity.unique_id.removeprefix(prefix)
        if entity.domain in {"button", "image"} and suffix in obsolete:
            registry.async_remove(entity.entity_id)
        elif entity.domain == "sensor" and suffix in sensors:
            old_name, new_name = sensors[suffix]
            new_unique_id = prefix + new_name
            existing = registry.async_get_entity_id("sensor", DOMAIN, new_unique_id)
            if existing and existing != entity.entity_id:
                registry.async_remove(entity.entity_id)
                continue

            entity_id = entity.entity_id
            if suffix != new_name:
                registry.async_update_entity(entity_id, new_unique_id=new_unique_id)

            if entity_id == f"sensor.{DOMAIN}_{old_name}":
                new_entity_id = f"sensor.{DOMAIN}_{new_name}"
                if registry.async_get(new_entity_id) or hass.states.get(new_entity_id):
                    generate_entity_id = (
                        getattr(registry, "async_get_available_entity_id", None)
                        or registry.async_generate_entity_id
                    )
                    new_entity_id = generate_entity_id("sensor", f"{DOMAIN}_{new_name}")
                registry.async_update_entity(entity_id, new_entity_id=new_entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the movie schedule and forward it to the sensor platform."""
    coordinator = CinemaNostalgiaCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    _migrate_entities(hass, entry)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(coordinator.async_track_daily_refresh())
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the sensor platform and coordinator."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data[DOMAIN].pop(entry.entry_id)
    return True
