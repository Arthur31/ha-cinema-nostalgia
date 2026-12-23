CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS movies (
    tmdb_id INTEGER PRIMARY KEY,
    imdb_id TEXT NOT NULL,
    title_fr TEXT NOT NULL,
    original_title TEXT,
    original_language TEXT,
    fr_release_date TEXT NOT NULL,   -- 'YYYY-MM-DD' (vraie date de sortie salle FR)
    release_year INTEGER NOT NULL,   -- ex: 1999
    cinema_wednesday TEXT NOT NULL,  -- 'YYYY-MM-DD' (mercredi d'ouverture de cette semaine)
    week_rank INTEGER NOT NULL,      -- Rang 1 à 5 sur cette semaine cinéma
    hybrid_score REAL NOT NULL,      -- Score calculé (votes + box-office + bonus FR)
    revenue INTEGER DEFAULT 0,
    rating REAL DEFAULT 0,
    vote_count INTEGER DEFAULT 0,
    runtime INTEGER DEFAULT 0,
    genres TEXT,                     -- JSON array: '["Action", "Science-Fiction"]'
    overview TEXT,
    poster_path TEXT,                -- Chemin TMDB ex: '/abc123.jpg'
    backdrop_path TEXT
);

CREATE INDEX IF NOT EXISTS idx_wednesday ON movies(cinema_wednesday);
CREATE INDEX IF NOT EXISTS idx_year ON movies(release_year);