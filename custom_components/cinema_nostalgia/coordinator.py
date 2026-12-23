"""Coordinator principal : gestion SQLite, tirage hebdomadaire, films vus et API Radarr."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import gzip
import json
import logging
from pathlib import Path
import random
import shutil
import sqlite3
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
        self._unsub_midnight: Any = None

    def async_setup_midnight_listener(self) -> None:
        """Force un rafraîchissement chaque nuit à 00:00:05 pour changer de film."""
        self._unsub_midnight = async_track_time_change(
            self.hass,
            self._handle_midnight,
            hour=0,
            minute=0,
            second=5,
        )

    def async_shutdown_listeners(self) -> None:
        if self._unsub_midnight:
            self._unsub_midnight()
            self._unsub_midnight = None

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
        await self.hass.async_add_executor_job(
            lambda: self.storage_dir.mkdir(parents=True, exist_ok=True)
        )

        session = async_get_clientsession(self.hass)
        need_download = not self.db_path.exists()
        latest_tag = state.get("db_release_tag")
        download_url = DEFAULT_DB_URL

        last_check_str = state.get("last_release_check")
        should_check_remote = need_download
        if not should_check_remote and last_check_str:
            try:
                last_check = date.fromisoformat(last_check_str)
                should_check_remote = (dt_util.now().date() - last_check).days >= 7
            except ValueError:
                should_check_remote = True
        elif not last_check_str:
            should_check_remote = True

        if should_check_remote:
            try:
                async with session.get(
                    GITHUB_LATEST_RELEASE_API, timeout=aiohttp.ClientTimeout(total=15)
                ) as resp:
                    if resp.status == 200:
                        rel = await resp.json()
                        remote_tag = rel.get("tag_name")
                        for asset in rel.get("assets", []):
                            if asset.get("name") == "movies.db.gz":
                                download_url = asset.get(
                                    "browser_download_url", DEFAULT_DB_URL
                                )
                                break
                        if remote_tag and remote_tag != latest_tag:
                            need_download = True
                            latest_tag = remote_tag
                        state["last_release_check"] = dt_util.now().date().isoformat()
            except aiohttp.ClientError as err:
                _LOGGER.warning("Impossible de vérifier la release GitHub : %s", err)

        if not need_download:
            return

        _LOGGER.info("Téléchargement de la base Cinema Nostalgia depuis %s", download_url)
        gz_tmp = self.storage_dir / "movies.db.gz.tmp"
        try:
            async with session.get(
                download_url, timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status != 200:
                    raise UpdateFailed(
                        f"Échec téléchargement movies.db.gz (HTTP {resp.status})"
                    )
                payload = await resp.read()

            def _write_and_extract() -> None:
                gz_tmp.write_bytes(payload)
                db_tmp = self.storage_dir / "movies.db.tmp"
                with gzip.open(gz_tmp, "rb") as f_in, db_tmp.open("wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
                db_tmp.replace(self.db_path)
                gz_tmp.unlink(missing_ok=True)

            await self.hass.async_add_executor_job(_write_and_extract)
            if latest_tag:
                state["db_release_tag"] = latest_tag
            await self._async_save_state(state)
        except Exception as err:
            if not self.db_path.exists():
                raise UpdateFailed(f"Base SQLite indisponible : {err}") from err
            _LOGGER.warning("Conservation de la base locale existante suite à erreur : %s", err)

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
                return {**default_state, **loaded}
            except (json.JSONDecodeError, OSError):
                return dict(default_state)

        return await self.hass.async_add_executor_job(_read)

    async def _async_save_state(self, state: dict[str, Any]) -> None:
        def _write() -> None:
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
            )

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
                safe_dd = min(dd, 28) if mm == 2 else dd
                d = date(y, mm, safe_dd)
                wed_y = d - timedelta(days=(d.weekday() - 2) % 7)
                target_wednesdays.append(wed_y.isoformat())

            placeholders = ",".join("?" for _ in target_wednesdays)

            for threshold in (min_score, 11.5, 0.0):
                rows = conn.execute(
                    f"""
                    SELECT * FROM movies
                    WHERE cinema_wednesday IN ({placeholders})
                      AND hybrid_score >= ?
                    ORDER BY hybrid_score DESC
                    """,
                    (*target_wednesdays, threshold),
                ).fetchall()

                pool = [
                    self._format_movie_row(dict(r))
                    for r in rows
                    if r["imdb_id"] not in excluded_imdb
                ]
                if len(pool) >= 7:
                    return pool

            # Dernier recours si l'utilisateur a marqué tous les films de la semaine comme vus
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
            "tmdb_id": row["tmdb_id"],
            "imdb_id": imdb_id,
            "imdb_url": f"{IMDB_TITLE_BASE}{imdb_id}/",
            "title": title,
            "original_title": orig_title,
            "original_language": row.get("original_language") or "",
            "year": row["release_year"],
            "fr_release_date": row["fr_release_date"],
            "cinema_wednesday": row["cinema_wednesday"],
            "rating": row.get("rating") or 0.0,
            "vote_count": row.get("vote_count") or 0,
            "hybrid_score": round(float(row.get("hybrid_score") or 0.0), 2),
            "runtime": row.get("runtime") or 0,
            "genres": genres,
            "overview": overview,
            "poster_url": f"{TMDB_POSTER_BASE}{poster_path}" if poster_path else None,
            "backdrop_url": f"{TMDB_BACKDROP_BASE}{backdrop_path}" if backdrop_path else None,
        }

    @staticmethod
    def _pick_varied_movies(pool: list[dict[str, Any]], count: int = 7) -> list[dict[str, Any]]:
        """Tire `count` films sans doublon en privilégiant des années différentes."""
        if len(pool) <= count:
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

    async def _async_generate_week(
        self, state: dict[str, Any], ref_wed: date
    ) -> None:
        """Génère les 7 films de la semaine en excluant uniquement ceux marqués 'vus'."""
        min_score = float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE))
        seen_movies: set[str] = set(state.get("seen_movies", []))

        pool = await self.hass.async_add_executor_job(
            self._query_candidates_sync, ref_wed, min_score, seen_movies
        )
        if not pool:
            raise UpdateFailed(
                "Aucun film disponible cette semaine (pensez à réinitialiser les films vus)."
            )

        picks = self._pick_varied_movies(pool, count=7)
        days_map: dict[str, dict[str, Any]] = {}
        for idx in range(7):
            day_iso = (ref_wed + timedelta(days=idx)).isoformat()
            days_map[day_iso] = picks[idx % len(picks)]

        state["current_week"] = ref_wed.isoformat()
        state["week_skipped"] = []  # Remis à zéro chaque nouvelle semaine cinéma
        state["min_score_used"] = min_score
        state["pool_size"] = len(pool)
        state["days"] = days_map
        await self._async_save_state(state)

    async def async_repick_today(self) -> None:
        """Change le film d'aujourd'hui sans le marquer définitivement comme vu."""
        state = await self._async_load_state()
        today = dt_util.now().date()
        today_iso = today.isoformat()
        ref_wed = get_reference_wednesday(today)
        min_score = float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE))

        current_movie = state.get("days", {}).get(today_iso)
        if current_movie:
            skipped = state.setdefault("week_skipped", [])
            if current_movie["imdb_id"] not in skipped:
                skipped.append(current_movie["imdb_id"])

        seen = set(state.get("seen_movies", []))
        week_ids = {m["imdb_id"] for m in state.get("days", {}).values()}
        skipped_ids = set(state.get("week_skipped", []))
        excluded = seen | week_ids | skipped_ids

        pool = await self.hass.async_add_executor_job(
            self._query_candidates_sync, ref_wed, min_score, excluded
        )
        if not pool:
            raise HomeAssistantError("Plus aucun autre film disponible pour cette semaine.")

        state.setdefault("days", {})[today_iso] = random.choice(pool)
        await self._async_save_state(state)
        await self.async_request_refresh()

    async def async_mark_today_as_seen(self) -> None:
        """Marque explicitement le film du jour comme 'vu' et en pioche un nouveau."""
        state = await self._async_load_state()
        today = dt_util.now().date()
        today_iso = today.isoformat()
        current_movie = state.get("days", {}).get(today_iso)

        if not current_movie:
            raise HomeAssistantError("Aucun film du jour à marquer comme vu.")

        seen_list: list[str] = state.setdefault("seen_movies", [])
        imdb_id = current_movie["imdb_id"]
        if imdb_id not in seen_list:
            seen_list.append(imdb_id)
            await self._async_save_state(state)

        # Tire automatiquement un autre film pour remplacer celui qui vient d'être marqué vu
        await self.async_repick_today()

    async def async_reset_seen_movies(self) -> None:
        """Vide complètement la liste des films marqués comme vus."""
        state = await self._async_load_state()
        state["seen_movies"] = []
        state["week_skipped"] = []
        await self._async_save_state(state)
        await self.async_request_refresh()

    async def _async_check_in_radarr(self, tmdb_id: int) -> bool | None:
        if not self.radarr_enabled:
            return None
        base_url = str(self.cfg[CONF_RADARR_URL]).rstrip("/")
        api_key = str(self.cfg[CONF_RADARR_API_KEY])
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{base_url}/api/v3/movie",
                params={"tmdbId": tmdb_id},
                headers={"X-Api-Key": api_key},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    items = await resp.json()
                    return isinstance(items, list) and len(items) > 0
        except aiohttp.ClientError as err:
            _LOGGER.debug("Radarr injoignable pour la vérification : %s", err)
        return None

    async def async_add_today_to_radarr(self) -> None:
        if not self.radarr_enabled:
            raise HomeAssistantError("Radarr n'est pas configuré dans Cinema Nostalgia.")
        if not self.data or not self.data.get("today"):
            raise HomeAssistantError("Aucun film du jour disponible.")

        movie = self.data["today"]
        tmdb_id = movie["tmdb_id"]
        base_url = str(self.cfg[CONF_RADARR_URL]).rstrip("/")
        api_key = str(self.cfg[CONF_RADARR_API_KEY])
        root_folder = self.cfg.get(CONF_RADARR_ROOT_FOLDER)
        quality_id = int(self.cfg.get(CONF_RADARR_QUALITY_PROFILE_ID, 1))
        search_now = bool(self.cfg.get(CONF_RADARR_SEARCH_ON_ADD, DEFAULT_SEARCH_ON_ADD))

        if await self._async_check_in_radarr(tmdb_id):
            await self.async_request_refresh()
            return

        payload = {
            "tmdbId": tmdb_id,
            "title": movie["title"],
            "year": movie["year"],
            "qualityProfileId": quality_id,
            "rootFolderPath": root_folder,
            "monitored": True,
            "addOptions": {"searchForMovie": search_now},
        }

        session = async_get_clientsession(self.hass)
        async with session.post(
            f"{base_url}/api/v3/movie",
            json=payload,
            headers={"X-Api-Key": api_key},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status not in (200, 201):
                body = await resp.text()
                raise HomeAssistantError(
                    f"Erreur Radarr (HTTP {resp.status}) : {body[:200]}"
                )

        await self.async_request_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        state = await self._async_load_state()
        await self._async_ensure_database(state)

        today = dt_util.now().date()
        today_iso = today.isoformat()
        ref_wed = get_reference_wednesday(today)
        min_score = float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE))

        if (
            state.get("current_week") != ref_wed.isoformat()
            or today_iso not in state.get("days", {})
            or state.get("min_score_used") != min_score
        ):
            await self._async_generate_week(state, ref_wed)

        seen_set = set(state.get("seen_movies", []))
        today_movie = dict(state["days"][today_iso])
        today_movie["is_seen"] = today_movie["imdb_id"] in seen_set
        today_movie["seen_count"] = len(seen_set)
        today_movie["in_radarr"] = await self._async_check_in_radarr(
            today_movie["tmdb_id"]
        )

        return {
            "today_date": today_iso,
            "reference_wednesday": ref_wed.isoformat(),
            "pool_size": state.get("pool_size", 0),
            "db_release_tag": state.get("db_release_tag"),
            "today": today_movie,
            "week_schedule": state["days"],
        }