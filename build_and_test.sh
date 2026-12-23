#!/bin/bash

source .venv/bin/activate
export TMDB_API_KEY="f3240ec9e2407b9cc0e863f9c0f680ad"

echo "Conf DONE ✅"

rm dist/test_movies.db
rm dist/test_movies.db.gz

echo "BD CLEAN ✅"


python builder/fetch_movies.py --db dist/test_movies.db --start-year 1999 --end-year 2000

echo "BD Build DONE ✅"


python -c "
import sqlite3
conn = sqlite3.connect('dist/test_movies.db')
for row in conn.execute('''
    SELECT cinema_wednesday, week_rank, title_fr, imdb_id, rating, round(hybrid_score, 2)
    FROM movies
    WHERE cinema_wednesday LIKE '%-12-%'
    ORDER BY cinema_wednesday, week_rank
'''):
    print(row)
"