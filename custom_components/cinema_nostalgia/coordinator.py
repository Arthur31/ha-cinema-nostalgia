"""Coordinator principal : gestion SQLite, tirage hebdomadaire, films vus et API Radarr."""

from __future__ import annotations

import gzip
import json
import logging
import random
import shutil
import sqlite3
from asyncio import Lock
from calendar import monthrange
from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_MIN_SCORE,
    CONF_RADARR_API_KEY,
    CONF_RADARR_QUALITY_PROFILE_ID,
    CONF_RADARR_ROOT_FOLDER,
    CONF_RADARR_SEARCH_ON_ADD,
    CONF_RADARR_URL,
    DEFAULT_DB_URL,
    DEFAULT_MIN_SCORE,
    DEFAULT_SEARCH_ON_ADD,
    DOMAIN,
    GITHUB_LATEST_RELEASE_API,
    IMDB_TITLE_BASE,
    TMDB_BACKDROP_BASE,
    TMDB_POSTER_BASE,
)

_LOGGER = logging.getLogger(__name__)


def get_reference_wednesday(target: date) -> date:
    """Retourne le mercredi ouvrant la semaine cinéma française de `target`."""
    return target - timedelta(days=(target.weekday() - 2) % 7)


class CinemaNostalgiaCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Gère la base SQLite locale, le planning des 7 films, les vus et le statut Radarr."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(hours=6),
        )
        self.entry = entry
        self.storage_dir = Path(hass.config.path(".storage", DOMAIN))
        self.db_path = self.storage_dir / "movies.db"
        self.state_path = self.storage_dir / "state.json"
        self._state_lock = Lock()
        self._radarr_lock = Lock()
        self._radarr_ids: set[int] | None = None

    def async_track_daily_refresh(self) -> Callable[[], None]:
        """Refresh after midnight in Home Assistant's local time zone."""
        return async_track_time_change(
            self.hass, self._handle_midnight, hour=0, minute=0, second=5
        )

    async def _handle_midnight(self, _now: datetime) -> None:
        await self.async_request_refresh()

    @property
    def cfg(self) -> dict[str, Any]:
        """Fusionne data et options de la ConfigEntry."""
        return {**self.entry.data, **self.entry.options}

    @property
    def radarr_enabled(self) -> bool:
        return bool(self.cfg.get(CONF_RADARR_URL) and self.cfg.get(CONF_RADARR_API_KEY))

    async def _async_ensure_database(self, state: dict[str, Any]) -> None:
        """Télécharge movies.db.gz depuis GitHub Releases si absent ou si nouvelle release."""
        has_database = await self.hass.async_add_executor_job(self.db_path.is_file)
        today = dt_util.now().date()
        if has_database:
            try:
                last_check = date.fromisoformat(state.get("last_release_check", ""))
            except (TypeError, ValueError):
                pass
            else:
                if timedelta(0) <= today - last_check < timedelta(days=7):
                    return

        session = async_get_clientsession(self.hass)
        remote_tag = None
        download_url = DEFAULT_DB_URL
        try:
            async with session.get(
                GITHUB_LATEST_RELEASE_API, timeout=aiohttp.ClientTimeout(total=15)
            ) as response:
                response.raise_for_status()
                release = await response.json()
                remote_tag = release["tag_name"]
                asset = next(
                    item for item in release["assets"] if item["name"] == "movies.db.gz"
                )
                download_url = asset["browser_download_url"]
        except (
            aiohttp.ClientError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
            StopIteration,
        ):
            if has_database:
                _LOGGER.debug("Could not check the Cinema Nostalgia release")
                return

        if has_database and remote_tag == state.get("db_release_tag"):
            state["last_release_check"] = today.isoformat()
            await self._async_save_state(state)
            return

        try:
            async with session.get(
                download_url, timeout=aiohttp.ClientTimeout(total=60)
            ) as response:
                response.raise_for_status()
                payload = await response.read()
            await self.hass.async_add_executor_job(self._replace_database_sync, payload)
        except (
            aiohttp.ClientError,
            TimeoutError,
            OSError,
            EOFError,
            sqlite3.Error,
        ) as err:
            if not has_database:
                raise UpdateFailed(
                    f"Could not download the movie database: {err}"
                ) from err
            _LOGGER.warning("Could not update the movie database: %s", err)
            return

        state["db_release_tag"] = remote_tag
        if remote_tag:
            state["last_release_check"] = today.isoformat()
        await self._async_save_state(state)

    def _replace_database_sync(self, payload: bytes) -> None:
        """Validate a downloaded database before replacing the local copy."""
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        db_tmp = self.db_path.with_suffix(".db.tmp")
        try:
            with (
                gzip.GzipFile(fileobj=BytesIO(payload)) as compressed,
                db_tmp.open("wb") as target,
            ):
                shutil.copyfileobj(compressed, target)
            with closing(sqlite3.connect(db_tmp)) as conn:
                if conn.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError("Database integrity check failed")
                if not conn.execute("SELECT tmdb_id FROM movies LIMIT 1").fetchone():
                    raise sqlite3.DatabaseError("Database contains no movies")
            db_tmp.replace(self.db_path)
        finally:
            db_tmp.unlink(missing_ok=True)

    async def _async_load_state(self) -> dict[str, Any]:
        default_state: dict[str, Any] = {
            "seen_movies": [],
            "week_skipped": [],
            "current_week": None,
            "days": {},
        }

        def _read() -> dict[str, Any]:
            if not self.state_path.exists():
                return dict(default_state)
            try:
                loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return {**default_state, **loaded}
                return default_state
            except (json.JSONDecodeError, OSError):
                return dict(default_state)

        return await self.hass.async_add_executor_job(_read)

    async def _async_save_state(self, state: dict[str, Any]) -> None:
        def _write() -> None:
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            temporary = self.state_path.with_suffix(".json.tmp")
            temporary.write_text(
                json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary.replace(self.state_path)

        await self.hass.async_add_executor_job(_write)

    def _query_candidates_sync(
        self, ref_wed: date, min_score: float, excluded_imdb: set[str]
    ) -> list[dict[str, Any]]:
        """Exécute la requête SQLite pour le mercredi de référence en excluant les films vus."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            row_bounds = conn.execute(
                "SELECT MIN(release_year), MAX(release_year) FROM movies"
            ).fetchone()
            if not row_bounds or row_bounds[0] is None:
                return []
            min_y, max_y = int(row_bounds[0]), int(row_bounds[1])

            mm, dd = ref_wed.month, ref_wed.day
            target_wednesdays: list[str] = []
            for y in range(min_y, max_y + 1):
                safe_dd = min(dd, monthrange(y, mm)[1])
                d = date(y, mm, safe_dd)
                wed_y = d - timedelta(days=(d.weekday() - 2) % 7)
                target_wednesdays.append(wed_y.isoformat())

            placeholders = ",".join("?" for _ in target_wednesdays)
            pool: list[dict[str, Any]] = []

            for threshold in dict.fromkeys((min_score, min(min_score, 11.5), 0.0)):
                rows = conn.execute(
                    f"""
                    SELECT * FROM movies
                    WHERE cinema_wednesday IN ({placeholders})
                      AND hybrid_score >= ?
                    ORDER BY hybrid_score DESC
                    """,
                    (*target_wednesdays, threshold),
                ).fetchall()

                used_imdb = set(excluded_imdb)
                pool = []
                for row in rows:
                    if row["imdb_id"] in used_imdb:
                        continue
                    used_imdb.add(row["imdb_id"])
                    pool.append(self._format_movie_row(dict(row)))
                if len(pool) >= 7:
                    return pool

            return pool
        finally:
            conn.close()

    @staticmethod
    def _format_movie_row(row: dict[str, Any]) -> dict[str, Any]:
        title = (row.get("title_fr") or "").replace("\xa0", " ").strip()
        orig_title = (row.get("original_title") or "").replace("\xa0", " ").strip()
        overview = (row.get("overview") or "").replace("\xa0", " ").strip()
        poster_path = row.get("poster_path") or ""
        backdrop_path = row.get("backdrop_path") or ""
        imdb_id = row["imdb_id"]

        try:
            genres = json.loads(row.get("genres") or "[]")
        except json.JSONDecodeError:
            genres = []

        return {
            "tmdb_id": int(row["tmdb_id"]),
            "imdb_id": imdb_id,
            "imdb_url": f"{IMDB_TITLE_BASE}{imdb_id}/",
            "title": title,
            "original_title": orig_title,
            "original_language": row.get("original_language") or "",
            "year": int(row["release_year"]),
            "fr_release_date": row["fr_release_date"],
            "cinema_wednesday": row["cinema_wednesday"],
            "rating": row.get("rating") or 0.0,
            "vote_count": row.get("vote_count") or 0,
            "hybrid_score": round(float(row.get("hybrid_score") or 0.0), 2),
            "runtime": row.get("runtime") or 0,
            "genres": genres,
            "overview": overview,
            "poster_url": f"{TMDB_POSTER_BASE}{poster_path}" if poster_path else None,
            "backdrop_url": f"{TMDB_BACKDROP_BASE}{backdrop_path}"
            if backdrop_path
            else None,
        }

    @staticmethod
    def _pick_varied_movies(
        pool: list[dict[str, Any]], count: int = 7
    ) -> list[dict[str, Any]]:
        """Tire `count` films sans doublon en privilégiant des années différentes."""
        if len(pool) < count:
            shuffled = list(pool)
            random.shuffle(shuffled)
            return shuffled

        by_year: dict[int, list[dict[str, Any]]] = {}
        for m in pool:
            by_year.setdefault(m["year"], []).append(m)

        years = list(by_year.keys())
        random.shuffle(years)

        selected: list[dict[str, Any]] = []
        selected_ids: set[str] = set()

        for y in years[:count]:
            choice = random.choice(by_year[y])
            selected.append(choice)
            selected_ids.add(choice["imdb_id"])

        if len(selected) < count:
            remaining = [m for m in pool if m["imdb_id"] not in selected_ids]
            random.shuffle(remaining)
            selected.extend(remaining[: count - len(selected)])

        random.shuffle(selected)
        return selected

    async def _async_generate_week(self, state: dict[str, Any], ref_wed: date) -> None:
        """Génère les 7 films de la semaine en excluant uniquement ceux marqués 'vus'."""
        min_score = float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE))
        seen_movies: set[str] = set(state.get("seen_movies", []))

        pool = await self.hass.async_add_executor_job(
            self._query_candidates_sync, ref_wed, min_score, seen_movies
        )
        picks = self._pick_varied_movies(pool, count=7)
        days_map: dict[str, dict[str, Any]] = {}
        if picks:
            for idx in range(7):
                day_iso = (ref_wed + timedelta(days=idx)).isoformat()
                days_map[day_iso] = picks[idx % len(picks)]

        state["current_week"] = ref_wed.isoformat()
        state["week_skipped"] = []
        state["min_score_used"] = min_score
        state["pool_size"] = len(pool)
        state["days"] = days_map
        await self._async_save_state(state)

    async def _async_change_today(self, *, mark_seen: bool) -> None:
        """Replace today's movie and optionally record it as seen."""
        async with self._state_lock:
            state = await self._async_load_state()
            today = dt_util.now().date()
            today_iso = today.isoformat()
            current_movie = state["days"].get(today_iso)
            if not current_movie:
                raise HomeAssistantError("No movie is scheduled for today.")

            if mark_seen and current_movie["imdb_id"] not in state["seen_movies"]:
                state["seen_movies"].append(current_movie["imdb_id"])

            excluded = (
                set(state["seen_movies"])
                | set(state["week_skipped"])
                | {movie["imdb_id"] for movie in state["days"].values()}
            )
            pool = await self.hass.async_add_executor_job(
                self._query_candidates_sync,
                get_reference_wednesday(today),
                float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE)),
                excluded,
            )
            if pool:
                if current_movie["imdb_id"] not in state["week_skipped"]:
                    state["week_skipped"].append(current_movie["imdb_id"])
                state["days"][today_iso] = random.choice(pool)
            elif not mark_seen:
                raise HomeAssistantError("No replacement movie is available this week.")

            await self._async_save_state(state)
        await self.async_request_refresh()

    async def async_repick_today(self) -> None:
        """Pick a different film for today."""
        await self._async_change_today(mark_seen=False)

    async def async_mark_today_as_seen(self) -> None:
        """Mark today's film as seen and pick a replacement when available."""
        await self._async_change_today(mark_seen=True)

    async def async_reset_seen_movies(self) -> None:
        """Clear seen movies and movies skipped in the current week."""
        async with self._state_lock:
            state = await self._async_load_state()
            state["seen_movies"] = []
            state["week_skipped"] = []
            if not state["days"]:
                state["current_week"] = None
            await self._async_save_state(state)
        await self.async_request_refresh()

    async def _async_fetch_radarr_ids(self, tmdb_id: int | None = None) -> set[int]:
        """Read the TMDB identifiers from Radarr's movie library."""
        cfg = self.cfg
        base_url = cfg[CONF_RADARR_URL].rstrip("/")
        async with async_get_clientsession(self.hass).get(
            f"{base_url}/api/v3/movie",
            params={"tmdbId": tmdb_id} if tmdb_id is not None else None,
            headers={"X-Api-Key": cfg[CONF_RADARR_API_KEY]},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            response.raise_for_status()
            items = await response.json()
            if not isinstance(items, list):
                raise TypeError("Unexpected Radarr movie response")
            return {int(item["tmdbId"]) for item in items}

    async def async_add_movie_to_radarr(
        self, tmdb_id: int, title: str | None = None, year: int | None = None
    ) -> None:
        """Request a TMDB movie from Radarr, regardless of the current schedule."""
        cfg = self.cfg
        if (
            not self.radarr_enabled
            or not cfg.get(CONF_RADARR_ROOT_FOLDER)
            or not cfg.get(CONF_RADARR_QUALITY_PROFILE_ID)
        ):
            raise HomeAssistantError(
                "Configure Radarr in the Cinema Nostalgia options first."
            )

        base_url = cfg[CONF_RADARR_URL].rstrip("/")
        payload = {
            "tmdbId": tmdb_id,
            "qualityProfileId": int(cfg[CONF_RADARR_QUALITY_PROFILE_ID]),
            "rootFolderPath": cfg[CONF_RADARR_ROOT_FOLDER],
            "monitored": True,
            "addOptions": {
                "searchForMovie": cfg.get(
                    CONF_RADARR_SEARCH_ON_ADD, DEFAULT_SEARCH_ON_ADD
                )
            },
        }
        if title:
            payload["title"] = title
        if year:
            payload["year"] = year

        async with self._radarr_lock:
            try:
                if tmdb_id not in await self._async_fetch_radarr_ids(tmdb_id):
                    async with async_get_clientsession(self.hass).post(
                        f"{base_url}/api/v3/movie",
                        json=payload,
                        headers={"X-Api-Key": cfg[CONF_RADARR_API_KEY]},
                        timeout=aiohttp.ClientTimeout(total=20),
                    ) as response:
                        response.raise_for_status()
            except aiohttp.ClientResponseError as err:
                raise HomeAssistantError(
                    f"Radarr request failed (HTTP {err.status})."
                ) from err
            except (
                aiohttp.ClientError,
                TimeoutError,
                ValueError,
                KeyError,
                TypeError,
            ) as err:
                raise HomeAssistantError(
                    "Could not complete the request to Radarr."
                ) from err

            if self._radarr_ids is not None:
                self._radarr_ids.add(tmdb_id)

        await self.async_request_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        async with self._state_lock:
            state = await self._async_load_state()
            previous_tag = state.get("db_release_tag")
            await self._async_ensure_database(state)
            today = dt_util.now().date()
            today_iso = today.isoformat()
            ref_wed = get_reference_wednesday(today)
            min_score = float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE))
            expected_dates = {
                (ref_wed + timedelta(days=offset)).isoformat() for offset in range(7)
            }
            if (
                state["current_week"] != ref_wed.isoformat()
                or state.get("min_score_used") != min_score
                or (state["days"] and state["days"].keys() != expected_dates)
                or (not state["days"] and state.get("db_release_tag") != previous_tag)
            ):
                await self._async_generate_week(state, ref_wed)

        if self.radarr_enabled:
            async with self._radarr_lock:
                try:
                    self._radarr_ids = await self._async_fetch_radarr_ids()
                except (
                    aiohttp.ClientError,
                    TimeoutError,
                    ValueError,
                    KeyError,
                    TypeError,
                ):
                    _LOGGER.debug("Could not refresh the Radarr library")
        else:
            self._radarr_ids = None

        seen = set(state["seen_movies"])
        schedule = {
            day: {
                **movie,
                "in_radarr": (
                    int(movie["tmdb_id"]) in self._radarr_ids
                    if self._radarr_ids is not None
                    else None
                ),
                "is_seen": movie["imdb_id"] in seen,
                "seen_count": len(seen),
            }
            for day, movie in state["days"].items()
        }
        return {
            "today_date": today_iso,
            "reference_wednesday": ref_wed.isoformat(),
            "pool_size": state.get("pool_size", 0),
            "db_release_tag": state.get("db_release_tag"),
            "week_schedule": schedule,
        }
