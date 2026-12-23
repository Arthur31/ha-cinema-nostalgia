"""Boutons d'action : Marquer comme vu, Repiocher, Reset des vus et Ajouter à Radarr."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CinemaNostalgiaCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CinemaNostalgiaCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[ButtonEntity] = [
        MarkSeenButton(coordinator, entry),
        RepickMovieButton(coordinator, entry),
        ResetSeenMoviesButton(coordinator, entry),
    ]
    if coordinator.radarr_enabled:
        entities.append(AddToRadarrButton(coordinator, entry))
    async_add_entities(entities)


class _BaseCinemaButton(CoordinatorEntity[CinemaNostalgiaCoordinator], ButtonEntity):
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: CinemaNostalgiaCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Cinema Nostalgia",
            manufacturer="UMAC Company",
            model="Box-Office FR (1990-2025+)",
            entry_type=DeviceEntryType.SERVICE,
        )


class MarkSeenButton(_BaseCinemaButton):
    """Marque le film du jour comme déjà vu et tire un remplaçant."""

    _attr_name = "Marquer comme vu"
    _attr_icon = "mdi:eye-check"

    def __init__(
        self, coordinator: CinemaNostalgiaCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_mark_seen"

    async def async_press(self) -> None:
        await self.coordinator.async_mark_today_as_seen()


class RepickMovieButton(_BaseCinemaButton):
    """Tire un autre film pour aujourd'hui sans marquer celui-ci comme vu."""

    _attr_name = "Repiocher le film du jour"
    _attr_icon = "mdi:dice-multiple"

    def __init__(
        self, coordinator: CinemaNostalgiaCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_repick_today"

    async def async_press(self) -> None:
        await self.coordinator.async_repick_today()


class ResetSeenMoviesButton(_BaseCinemaButton):
    """Réinitialise la liste complète des films marqués comme vus."""

    _attr_name = "Réinitialiser les films vus"
    _attr_icon = "mdi:history"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: CinemaNostalgiaCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_reset_seen"

    async def async_press(self) -> None:
        await self.coordinator.async_reset_seen_movies()


class AddToRadarrButton(_BaseCinemaButton):
    """Ajoute le film du jour dans Radarr."""

    _attr_name = "Ajouter à Radarr"
    _attr_icon = "mdi:download-box"

    def __init__(
        self, coordinator: CinemaNostalgiaCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_add_radarr"

    async def async_press(self) -> None:
        await self.coordinator.async_add_today_to_radarr()