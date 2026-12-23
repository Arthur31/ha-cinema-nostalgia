"""Capteurs : Film du jour + Titres 1 à 7 de la semaine cinéma."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import CinemaNostalgiaCoordinator

DAY_LABELS_FR = {
    0: "Lun",
    1: "Mar",
    2: "Mer",
    3: "Jeu",
    4: "Ven",
    5: "Sam",
    6: "Dim",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CinemaNostalgiaCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [DailyMovieSensor(coordinator, entry)]
    for slot in range(1, 8):
        entities.append(WeekSlotTitleSensor(coordinator, entry, slot))
    async_add_entities(entities)


class DailyMovieSensor(CoordinatorEntity[CinemaNostalgiaCoordinator], SensorEntity):
    """Expose le film nostalgique du jour et toutes ses métadonnées."""

    _attr_has_entity_name = True
    _attr_name = "Film du jour"
    _attr_icon = "mdi:filmstrip"

    def __init__(
        self, coordinator: CinemaNostalgiaCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_daily_movie"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Cinema Nostalgia",
            manufacturer="UMAC Company",
            model="Box-Office FR (1990-2025+)",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.data:
            return None
        movie = self.coordinator.data.get("today") or {}
        return f"{movie.get('title')} ({movie.get('year')})"

    @property
    def entity_picture(self) -> str | None:
        if not self.coordinator.data:
            return None
        return (self.coordinator.data.get("today") or {}).get("poster_url")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {}
        data = self.coordinator.data
        movie = data.get("today") or {}
        schedule_summary = {
            day: f"{m['title']} ({m['year']}) - {m['imdb_id']}"
            for day, m in (data.get("week_schedule") or {}).items()
        }
        return {
            **movie,
            "reference_wednesday": data.get("reference_wednesday"),
            "pool_size": data.get("pool_size"),
            "db_release_tag": data.get("db_release_tag"),
            "week_schedule": schedule_summary,
        }


class WeekSlotTitleSensor(CoordinatorEntity[CinemaNostalgiaCoordinator], SensorEntity):
    """Titre et rôle calendaire (Mercredi -> Mardi) pour l'un des 7 créneaux."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:movie-open"

    def __init__(
        self,
        coordinator: CinemaNostalgiaCoordinator,
        entry: ConfigEntry,
        slot: int,
    ) -> None:
        super().__init__(coordinator)
        self._slot = slot
        self._attr_name = f"Titre {slot}"
        self._attr_unique_id = f"{entry.entry_id}_title_slot_{slot}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Cinema Nostalgia",
            manufacturer="UMAC Company",
            model="Box-Office FR (1990-2025+)",
            entry_type=DeviceEntryType.SERVICE,
        )

    def _slot_context(self) -> tuple[str | None, dict[str, Any]]:
        if not self.coordinator.data:
            return None, {}
        ref_wed_str = self.coordinator.data.get("reference_wednesday")
        if not ref_wed_str:
            return None, {}
        slot_date = date.fromisoformat(ref_wed_str) + timedelta(days=self._slot - 1)
        day_iso = slot_date.isoformat()
        today_iso = dt_util.now().date().isoformat()
        schedule = self.coordinator.data.get("week_schedule") or {}
        movie = schedule.get(day_iso) or {}
        return day_iso, {
            "slot": self._slot,
            "date": day_iso,
            "day_label": DAY_LABELS_FR[slot_date.weekday()],
            "is_today": day_iso == today_iso,
            "title": movie.get("title"),
            "year": movie.get("year"),
            "imdb_id": movie.get("imdb_id"),
            "rating": movie.get("rating"),
            "poster_url": movie.get("poster_url"),
        }

    @property
    def native_value(self) -> str | None:
        _, ctx = self._slot_context()
        return ctx.get("title")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        _, ctx = self._slot_context()
        return ctx