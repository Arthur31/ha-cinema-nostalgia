#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
: "${TMDB_API_KEY:?Set TMDB_API_KEY before running this script}"
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT

python_cmd=python3
if [[ -x .venv/bin/python ]]; then
    python_cmd=.venv/bin/python
fi

db_path="$work_dir/test_movies.db"
"$python_cmd" builder/fetch_movies.py --db "$db_path" --start-year 1999 --end-year 2000

"$python_cmd" - "$db_path" <<'PYTHON'
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as conn:
    if conn.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise SystemExit("SQLite integrity check failed")
    if not conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0]:
        raise SystemExit("The test database contains no movies")
    for row in conn.execute("""
        SELECT cinema_wednesday, week_rank, title_fr, imdb_id, rating, round(hybrid_score, 2)
        FROM movies
        WHERE cinema_wednesday LIKE '%-12-%'
        ORDER BY cinema_wednesday, week_rank
    """):
        print(row)
PYTHON
