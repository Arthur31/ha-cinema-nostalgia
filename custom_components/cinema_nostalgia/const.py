"""Constantes pour l'intégration Cinema Nostalgia."""

DOMAIN = "cinema_nostalgia"

GITHUB_REPO = "Arthur31/ha-cinema-nostalgia"
GITHUB_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
DEFAULT_DB_URL = f"https://github.com/{GITHUB_REPO}/releases/latest/download/movies.db.gz"

TMDB_POSTER_BASE = "https://image.tmdb.org/t/p/w500"
TMDB_BACKDROP_BASE = "https://image.tmdb.org/t/p/w1280"
IMDB_TITLE_BASE = "https://www.imdb.com/title/"

# Clés de configuration
CONF_MIN_SCORE = "min_score"
CONF_RADARR_URL = "radarr_url"
CONF_RADARR_API_KEY = "radarr_api_key"
CONF_RADARR_ROOT_FOLDER = "radarr_root_folder"
CONF_RADARR_QUALITY_PROFILE_ID = "radarr_quality_profile_id"
CONF_RADARR_SEARCH_ON_ADD = "radarr_search_on_add"

DEFAULT_MIN_SCORE = 13.0
DEFAULT_SEARCH_ON_ADD = True