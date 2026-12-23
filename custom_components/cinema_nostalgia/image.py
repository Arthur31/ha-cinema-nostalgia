"""Entités Image : Affiche du jour + Affiches 1 à 7 (mercredi -> mardi)."""

from __future__ import annotations

from datetime import timedelta
import aiohttp

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import CinemaNostalgiaCoordinator, get_reference_wednesday


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CinemaNostalgiaCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[ImageEntity] = [DailyMoviePosterImage(hass, coordinator, entry)]
    for slot in range(1, 8):
        entities.append(WeekSlotPosterImage(hass, coordinator, entry, slot))
    async_add_entities(entities)


class _BasePosterImage(CoordinatorEntity[CinemaNostalgiaCoordinator], ImageEntity):
    _attr_has_entity_name = True
    _attr_content_type = "image/jpeg"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: CinemaNostalgiaCoordinator,
        entry: ConfigEntry,
    ) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        ImageEntity.__init__(self, hass)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Cinema Nostalgia",
            manufacturer="UMAC Company",
            model="Box-Office FR (1990-2025+)",
            entry_type=DeviceEntryType.SERVICE,
        )
        self._last_url: str | None = None
        self._cached_bytes: bytes | None = None
        self._attr_image_last_updated = dt_util.utcnow()

    def _movie_for_entity(self) -> tuple[str | None, dict]:
        raise NotImplementedError

    @property
    def image_url(self) -> str | None:
        url, _ = self._movie_for_entity()
        return url

    @callback
    def _handle_coordinator_update(self) -> None:
        current_url = self.image_url
        if current_url != self._last_url:
            self._cached_bytes = None
            self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        url = self.image_url
        if not url:
            return None
        if self._cached_bytes and self._last_url == url:
            return self._cached_bytes

        session = async_get_clientsession(self.hass)
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    self._cached_bytes = await resp.read()
                    self._last_url = url
                    return self._cached_bytes
        except aiohttp.ClientError:
            return None
        return None


class DailyMoviePosterImage(_BasePosterImage):
    """Affiche HD du film du jour (alias dynamique vers le créneau actif)."""

    _attr_name = "Affiche du jour"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: CinemaNostalgiaCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(hass, coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_daily_poster"

    def _movie_for_entity(self) -> tuple[str | None, dict]:
        if not self.coordinator.data:
            return None, {}
        movie = self.coordinator.data.get("today") or {}
        return movie.get("poster_url"), movie


class WeekSlotPosterImage(_BasePosterImage):
    """Affiche HD pour l'un des 7 créneaux de la semaine (1=Mercredi .. 7=Mardi)."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: CinemaNostalgiaCoordinator,
        entry: ConfigEntry,
        slot: int,
    ) -> None:
        super().__init__(hass, coordinator, entry)
        self._slot = slot
        self._attr_name = f"Affiche {slot}"
        self._attr_unique_id = f"{entry.entry_id}_poster_slot_{slot}"

    def _movie_for_entity(self) -> tuple[str | None, dict]:
        if not self.coordinator.data:
            return None, {}
        today_iso = dt_util.now().date().isoformat()
        ref_wed_str = self.coordinator.data.get("reference_wednesday")
        if not ref_wed_str:
            return None, {}
        day_iso = (
            __import__("datetime").date.fromisoformat(ref_wed_str)
            + timedelta(days=self._slot - 1)
        ).isoformat()
        schedule = self.coordinator.data.get("week_schedule") or {}
        movie = dict(schedule.get(day_iso) or {})
        movie["date"] = day_iso
        movie["slot"] = self._slot
        movie["is_today"] = day_iso == today_iso
        return movie.get("poster_url"), movie

    @property
    def extra_state_attributes(self) -> dict:
        _, movie = self._movie_for_entity()
        return {
            k: v
            for k, v in movie.items()
            if k in ("date", "slot", "is_today", "title", "year", "imdb_id", "rating")
        }