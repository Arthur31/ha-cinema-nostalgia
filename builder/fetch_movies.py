#!/usr/bin/env python3
"""
Builder SQLite pour Cinema Nostalgia (1990-2025+).
Interroge l'API TMDB par semaine cinéma française (mercredi -> mardi),
calcule un score hybride (Votes + Box-Office + Bonus FR) et conserve le Top 5.
"""

import argparse
import asyncio
import gzip
import json
import math
import os
import shutil
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiohttp

TMDB_BASE_URL = "https://api.themoviedb.org/3"
SCHEMA_PATH = Path(__file__).parent / "schema.sql"

# Seuils de filtrage pour garantir des films connus et trouvables
# MIN_VOTE_COUNT = 80
# MIN_RUNTIME_MINUTES = 60
# TOP_N_PER_WEEK = 5
# CANDIDATES_TO_INSPECT = 10  # On inspecte les 10 premiers avant de garder le Top 5

MIN_VOTES_INTL = 500
MIN_VOTES_FR = 200
MIN_RATING_INTL = 6.0
MIN_RATING_FR = 5.7
MIN_RUNTIME_MINUTES = 65
TOP_N_PER_WEEK = 5
CANDIDATES_TO_INSPECT = 15
MIN_HYBRID_SCORE = 10


def iter_wednesdays(year: int) -> list[date]:
    """Retourne tous les mercredis d'une année donnée."""
    d = date(year, 1, 1)
    # weekday(): Lundi=0, Mardi=1, Mercredi=2
    offset = (2 - d.weekday()) % 7
    current = d + timedelta(days=offset)
    wednesdays = []
    while current.year == year:
        wednesdays.append(current)
        current += timedelta(days=7)
    return wednesdays


def compute_hybrid_score(
    vote_count: int, revenue: int, rating: float, original_lang: str
) -> float:
    """
    Score hybride V2 : Popularité (votes + box-office) pondérée par la Note
    et un bonus pour les films francophones.
    """
    votes_part = math.log1p(max(vote_count, 0)) * 1.4
    revenue_millions = max(revenue, 0) / 1_000_000.0
    box_office_part = math.log1p(revenue_millions)

    # Facteur qualité centré sur 6.5/10 (boost au-dessus, pénalité en dessous)
    quality_factor = (max(rating, 1.0) / 6.5) ** 1.8
    lang_multiplier = 1.35 if original_lang == "fr" else 1.0

    return round((votes_part + box_office_part) * quality_factor * lang_multiplier, 4)


def extract_fr_theatrical_date(
    release_dates_payload: dict[str, Any], window_start: date, window_end: date
) -> str | None:
    """
    Extrait la vraie date de sortie cinéma (type 3, ou avant-première type 2) en France
    comprise dans la semaine cible (évite les ressorties tardives mal classées).
    """
    results = release_dates_payload.get("results", [])
    fallback_fr_date: str | None = None

    for country in results:
        if country.get("iso_3166_1") != "FR":
            continue
        # On trie par date croissante pour privilégier la première sortie salle FR
        releases = sorted(
            country.get("release_dates", []),
            key=lambda r: r.get("release_date", ""),
        )
        for rel in releases:
            if rel.get("type") not in (2, 3):  # 2 = Limited theatrical, 3 = Theatrical
                continue
            raw_date = (rel.get("release_date") or "")[:10]
            if not raw_date:
                continue
            try:
                parsed = date.fromisoformat(raw_date)
            except ValueError:
                continue

            if fallback_fr_date is None:
                fallback_fr_date = raw_date

            # Si la toute première sortie salle FR est bien antérieure à cette semaine,
            # c'est une ressortie au cinéma : on l'ignore !
            if parsed < window_start - timedelta(days=30):
                return None

            if window_start <= parsed <= window_end:
                return raw_date

    return fallback_fr_date


class TMDBClient:
    def __init__(self, api_key: str, max_concurrency: int = 18) -> None:
        self.api_key = api_key
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "TMDBClient":
        timeout = aiohttp.ClientTimeout(total=30)
        self.session = aiohttp.ClientSession(timeout=timeout)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self.session:
            await self.session.close()

    async def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self.session is not None
        query = {"api_key": self.api_key, **(params or {})}
        url = f"{TMDB_BASE_URL}{endpoint}"

        for attempt in range(4):
            async with self.semaphore:
                try:
                    async with self.session.get(url, params=query) as resp:
                        if resp.status == 429:
                            retry_after = int(resp.headers.get("Retry-After", "2"))
                            await asyncio.sleep(retry_after + 0.5)
                            continue
                        resp.raise_for_status()
                        return await resp.json()
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    if attempt == 3:
                        raise
                    await asyncio.sleep(1.5 * (attempt + 1))
        return {}


async def process_cinema_week(client: TMDBClient, wednesday: date) -> list[tuple[Any, ...]]:
    """Récupère, filtre et classe le Top 5 qualitatif d'une semaine cinéma (mercredi -> mardi)."""
    tuesday = wednesday + timedelta(days=6)
    params = {
        "language": "fr-FR",
        "region": "FR",
        "with_release_type": "2|3",  # Sortie salle (3) OU avant-première/sortie limitée (2) en FR
        "release_date.gte": wednesday.isoformat(),
        "release_date.lte": tuesday.isoformat(),
        "include_adult": "false",
        "vote_count.gte": MIN_VOTES_FR,  # Plancher bas (affiné ensuite selon la langue)
        "vote_average.gte": MIN_RATING_FR,
        "sort_by": "vote_count.desc",
        "page": 1,
    }

    discover_data = await client.get("/discover/movie", params)
    raw_candidates = discover_data.get("results", [])[:CANDIDATES_TO_INSPECT]
    if not raw_candidates:
        return []

    detail_tasks = [
        client.get(
            f"/movie/{item['id']}",
            {"language": "fr-FR", "append_to_response": "external_ids,release_dates"},
        )
        for item in raw_candidates
    ]
    details_list = await asyncio.gather(*detail_tasks, return_exceptions=True)

    enriched: list[dict[str, Any]] = []
    for detail in details_list:
        if isinstance(detail, Exception) or not isinstance(detail, dict) or not detail.get("id"):
            continue

        imdb_id = (detail.get("external_ids") or {}).get("imdb_id")
        if not imdb_id:
            continue

        runtime = detail.get("runtime") or 0
        if runtime < MIN_RUNTIME_MINUTES:
            continue

        orig_lang = detail.get("original_language") or ""
        vote_count = int(detail.get("vote_count") or 0)
        rating = round(float(detail.get("vote_average") or 0.0), 1)

        # Filtrage qualitatif différencié FR vs International
        min_votes = MIN_VOTES_FR if orig_lang == "fr" else MIN_VOTES_INTL
        min_rating = MIN_RATING_FR if orig_lang == "fr" else MIN_RATING_INTL
        if vote_count < min_votes or rating < min_rating:
            continue

        fr_date = extract_fr_theatrical_date(
            detail.get("release_dates") or {}, wednesday, tuesday
        )
        if not fr_date:
            continue

        revenue = int(detail.get("revenue") or 0)
        score = compute_hybrid_score(vote_count, revenue, rating, orig_lang)
        if score < MIN_HYBRID_SCORE:
            continue
        genres = [g["name"] for g in detail.get("genres", []) if g.get("name")]

        enriched.append(
            {
                "tmdb_id": int(detail["id"]),
                "imdb_id": imdb_id,
                "title_fr": detail.get("title") or detail.get("original_title") or "Sans titre",
                "original_title": detail.get("original_title") or "",
                "original_language": orig_lang,
                "fr_release_date": fr_date,
                "release_year": wednesday.year,
                "cinema_wednesday": wednesday.isoformat(),
                "hybrid_score": score,
                "revenue": revenue,
                "rating": rating,
                "vote_count": vote_count,
                "runtime": runtime,
                "genres": json.dumps(genres, ensure_ascii=False),
                "overview": detail.get("overview") or "",
                "poster_path": detail.get("poster_path") or "",
                "backdrop_path": detail.get("backdrop_path") or "",
            }
        )

    enriched.sort(key=lambda m: m["hybrid_score"], reverse=True)
    top_movies = enriched[:TOP_N_PER_WEEK]

    return [
        (
            m["tmdb_id"],
            m["imdb_id"],
            m["title_fr"],
            m["original_title"],
            m["original_language"],
            m["fr_release_date"],
            m["release_year"],
            m["cinema_wednesday"],
            rank,
            m["hybrid_score"],
            m["revenue"],
            m["rating"],
            m["vote_count"],
            m["runtime"],
            m["genres"],
            m["overview"],
            m["poster_path"],
            m["backdrop_path"],
        )
        for rank, m in enumerate(top_movies, start=1)
    ]


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    return conn


async def build_database(api_key: str, db_path: Path, start_year: int, end_year: int) -> None:
    conn = init_db(db_path)

    async with TMDBClient(api_key=api_key) as client:
        for year in range(start_year, end_year + 1):
            wednesdays = iter_wednesdays(year)
            print(f"[{year}] Analyse de {len(wednesdays)} semaines cinéma...")

            week_results = await asyncio.gather(
                *(process_cinema_week(client, w) for w in wednesdays)
            )

            year_rows = [row for week in week_results for row in week]

            # Nettoyage des entrées de cette année avant réinsertion propre
            conn.execute("DELETE FROM movies WHERE release_year = ?", (year,))
            conn.executemany(
                """
                INSERT OR REPLACE INTO movies (
                    tmdb_id, imdb_id, title_fr, original_title, original_language,
                    fr_release_date, release_year, cinema_wednesday, week_rank,
                    hybrid_score, revenue, rating, vote_count, runtime,
                    genres, overview, poster_path, backdrop_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                year_rows,
            )
            conn.commit()
            print(f"[{year}] {len(year_rows)} films enregistrés.")

    now_iso = datetime.now(timezone.utc).isoformat()
    total_count = conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
    min_y, max_y = conn.execute(
        "SELECT MIN(release_year), MAX(release_year) FROM movies"
    ).fetchone()

    conn.executemany(
        "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
        [
            ("updated_at", now_iso),
            ("total_movies", str(total_count)),
            ("min_year", str(min_y or start_year)),
            ("max_year", str(max_y or end_year)),
        ],
    )
    conn.commit()
    conn.execute("VACUUM")
    conn.close()

    # Création de l'archive compressée pour GitHub Releases
    gz_path = db_path.with_suffix(db_path.suffix + ".gz")
    with db_path.open("rb") as f_in, gzip.open(gz_path, "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)

    size_mb = db_path.stat().st_size / (1024 * 1024)
    gz_mb = gz_path.stat().st_size / (1024 * 1024)
    print(f"Terminé ! Total: {total_count} films | DB: {size_mb:.2f} Mo | GZ: {gz_mb:.2f} Mo")


def main() -> None:
    default_end_year = date.today().year - 1
    parser = argparse.ArgumentParser(description="Construit la base SQLite Cinema Nostalgia.")
    parser.add_argument("--db", default="dist/movies.db", help="Chemin du fichier SQLite")
    parser.add_argument("--start-year", type=int, default=1990, help="Année de début")
    parser.add_argument("--end-year", type=int, default=default_end_year, help="Année de fin")
    args = parser.parse_args()

    api_key = os.environ.get("TMDB_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Erreur : la variable d'environnement TMDB_API_KEY est manquante.")

    asyncio.run(build_database(api_key, Path(args.db), args.start_year, args.end_year))


if __name__ == "__main__":
    main()