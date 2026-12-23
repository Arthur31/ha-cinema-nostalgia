"""Eight movie sensors for the Wednesday–Tuesday cinema week."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CinemaNostalgiaCoordinator

DAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the movie of the day and the seven cinema week slots."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [CinemaMovieSensor(coordinator, entry, slot) for slot in (None, *range(1, 8))]
    )


class CinemaMovieSensor(CoordinatorEntity[CinemaNostalgiaCoordinator], SensorEntity):
    """Expose a movie's title, poster and cinema week metadata."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:filmstrip"

    def __init__(
        self,
        coordinator: CinemaNostalgiaCoordinator,
        entry: ConfigEntry,
        slot: int | None,
    ) -> None:
        super().__init__(coordinator)
        self._slot = slot
        suffix = "daily_movie" if slot is None else f"movie_{slot}"
        self._attr_unique_id = f"{entry.entry_id}_{suffix}"
        self._attr_name = "Daily Movie" if slot is None else f"Movie {slot}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Cinema Nostalgia",
            manufacturer="UMAC Company",
            model="French Box Office",
            entry_type=DeviceEntryType.SERVICE,
        )

    def _movie_date(self) -> date:
        data = self.coordinator.data
        if self._slot is None:
            return date.fromisoformat(data["today_date"])
        return date.fromisoformat(data["reference_wednesday"]) + timedelta(
            days=self._slot - 1
        )

    @property
    def _movie(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data:
            return {}
        return data["week_schedule"].get(self._movie_date().isoformat(), {})

    @property
    def native_value(self) -> str | None:
        movie = self._movie
        if not movie.get("title"):
            return None
        value = movie["title"]
        if self._slot is None and movie.get("year"):
            value = f"{value} ({movie['year']})"
        return value[:255]

    @property
    def entity_picture(self) -> str | None:
        return self._movie.get("poster_url")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data:
            return {}

        movie_date = self._movie_date()
        day_name = DAY_NAMES[movie_date.weekday()]
        slot = (movie_date - date.fromisoformat(data["reference_wednesday"])).days + 1
        attributes = {
            **self._movie,
            "slot": slot,
            "date": movie_date.isoformat(),
            "day_name": day_name,
            "day_label": day_name[:3],
            "is_today": movie_date.isoformat() == data["today_date"],
            "reference_wednesday": data["reference_wednesday"],
            "pool_size": data["pool_size"],
            "db_release_tag": data["db_release_tag"],
        }
        if self._slot is None:
            attributes["week_schedule"] = {
                day: f"{movie['title']} ({movie['year']}) - {movie['imdb_id']}"
                for day, movie in data["week_schedule"].items()
            }
        return attributes
