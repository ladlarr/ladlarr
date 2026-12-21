"""SQLite storage. Plain SQL, numbered migrations, WAL mode.

The app is single-process and every request handler is async, so one
connection is shared on the event loop. Writes that span several statements
go through :func:`tx`.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

MIGRATIONS: list[str] = [
    # 1 — initial schema
    """
    CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT NOT NULL);

    CREATE TABLE user (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE indexer (
        id INTEGER PRIMARY KEY,
        definition TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        rate_limit_seconds REAL,
        state TEXT NOT NULL DEFAULT '{}',
        last_sync_at TEXT,
        last_error TEXT,
        added_at TEXT NOT NULL
    );

    -- Recipe links discovered from a site's sitemap, before (or without)
    -- fetching the recipe itself. slug_text is the recipe name as it
    -- appears in the URL, which is what catalog search matches on.
    CREATE TABLE catalog_url (
        id INTEGER PRIMARY KEY,
        indexer_id INTEGER NOT NULL REFERENCES indexer(id) ON DELETE CASCADE,
        url TEXT NOT NULL,
        slug_text TEXT NOT NULL,
        lastmod TEXT,
        discovered_at TEXT NOT NULL,
        UNIQUE (indexer_id, url)
    );
    CREATE VIRTUAL TABLE catalog_url_fts USING fts5(slug_text, content='catalog_url', content_rowid='id');
    CREATE TRIGGER catalog_url_ai AFTER INSERT ON catalog_url BEGIN
        INSERT INTO catalog_url_fts(rowid, slug_text) VALUES (new.id, new.slug_text);
    END;
    CREATE TRIGGER catalog_url_ad AFTER DELETE ON catalog_url BEGIN
        INSERT INTO catalog_url_fts(catalog_url_fts, rowid, slug_text) VALUES ('delete', old.id, old.slug_text);
    END;
    CREATE TRIGGER catalog_url_au AFTER UPDATE ON catalog_url BEGIN
        INSERT INTO catalog_url_fts(catalog_url_fts, rowid, slug_text) VALUES ('delete', old.id, old.slug_text);
        INSERT INTO catalog_url_fts(rowid, slug_text) VALUES (new.id, new.slug_text);
    END;

    -- Structured recipe data only: never a copy of the page. A NULL column
    -- means the site did not supply that field; nothing is computed to
    -- fill it in. JSON columns hold lists/objects.
    CREATE TABLE recipe (
        id INTEGER PRIMARY KEY,
        indexer_id INTEGER REFERENCES indexer(id) ON DELETE SET NULL,
        url TEXT NOT NULL,
        -- url normalised (no tracking params, fragment or trailing slash):
        -- the identity that stops the same recipe being stored twice.
        url_key TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        description TEXT,
        author TEXT,
        image_url TEXT,
        prep_minutes INTEGER,
        cook_minutes INTEGER,
        total_minutes INTEGER,
        time_text TEXT NOT NULL DEFAULT '{}',
        yield_text TEXT,
        servings INTEGER,
        cuisine TEXT NOT NULL DEFAULT '[]',
        category TEXT NOT NULL DEFAULT '[]',
        diet TEXT NOT NULL DEFAULT '[]',
        keywords TEXT NOT NULL DEFAULT '[]',
        nutrition TEXT,
        rating REAL,
        rating_count INTEGER,
        ingredients TEXT NOT NULL DEFAULT '[]',
        instructions TEXT NOT NULL DEFAULT '[]',
        extras TEXT NOT NULL DEFAULT '{}',
        published_at TEXT,
        paywalled INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL,
        jsonld TEXT,
        fetched_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX recipe_indexer ON recipe(indexer_id);
    -- Other URLs a stored recipe was reached by (a search link that
    -- redirects or whose canonical differs), so it is not fetched again.
    CREATE TABLE recipe_alias (
        url_key TEXT PRIMARY KEY,
        recipe_id INTEGER NOT NULL REFERENCES recipe(id) ON DELETE CASCADE
    );
    CREATE INDEX recipe_total ON recipe(total_minutes);
    CREATE VIRTUAL TABLE recipe_fts USING fts5(
        title, description, author, ingredients, keywords, cuisine, category,
        content='recipe', content_rowid='id'
    );
    CREATE TRIGGER recipe_ai AFTER INSERT ON recipe BEGIN
        INSERT INTO recipe_fts(rowid, title, description, author, ingredients, keywords, cuisine, category)
        VALUES (new.id, new.title, new.description, new.author, new.ingredients, new.keywords, new.cuisine, new.category);
    END;
    CREATE TRIGGER recipe_ad AFTER DELETE ON recipe BEGIN
        INSERT INTO recipe_fts(recipe_fts, rowid, title, description, author, ingredients, keywords, cuisine, category)
        VALUES ('delete', old.id, old.title, old.description, old.author, old.ingredients, old.keywords, old.cuisine, old.category);
    END;
    CREATE TRIGGER recipe_au AFTER UPDATE ON recipe BEGIN
        INSERT INTO recipe_fts(recipe_fts, rowid, title, description, author, ingredients, keywords, cuisine, category)
        VALUES ('delete', old.id, old.title, old.description, old.author, old.ingredients, old.keywords, old.cuisine, old.category);
        INSERT INTO recipe_fts(rowid, title, description, author, ingredients, keywords, cuisine, category)
        VALUES (new.id, new.title, new.description, new.author, new.ingredients, new.keywords, new.cuisine, new.category);
    END;

    -- Equipment a recipe uses. source = listed (the site said so) or
    -- detected (matched in the title/instructions). equipment_id is NULL
    -- for a listed item that is not in Ladlarr's vocabulary. Items in the
    -- same alt_group are alternatives ("a food processor or blender").
    CREATE TABLE recipe_equipment (
        recipe_id INTEGER NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        equipment_id TEXT,
        source TEXT NOT NULL,
        optional INTEGER NOT NULL DEFAULT 0,
        alt_group INTEGER,
        evidence TEXT,
        PRIMARY KEY (recipe_id, name)
    );
    CREATE INDEX recipe_equipment_id ON recipe_equipment(equipment_id);

    CREATE TABLE kitchen (equipment_id TEXT PRIMARY KEY);

    CREATE TABLE host (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        settings TEXT NOT NULL DEFAULT '{}',
        added_at TEXT NOT NULL
    );

    -- One row per (recipe, host): the record that stops double imports.
    CREATE TABLE import (
        id INTEGER PRIMARY KEY,
        recipe_id INTEGER NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
        host_id INTEGER NOT NULL REFERENCES host(id) ON DELETE CASCADE,
        status TEXT NOT NULL,
        remote_id TEXT,
        remote_url TEXT,
        error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (recipe_id, host_id)
    );

    -- Conditional-GET validators and the last outcome per URL. No bodies.
    CREATE TABLE fetch_log (
        url TEXT PRIMARY KEY,
        status INTEGER,
        etag TEXT,
        last_modified TEXT,
        fetched_at TEXT NOT NULL,
        error TEXT
    );

    CREATE TABLE robots_cache (
        host TEXT PRIMARY KEY,
        status INTEGER NOT NULL,
        body TEXT NOT NULL,
        fetched_at TEXT NOT NULL
    );

    CREATE TABLE history (
        id INTEGER PRIMARY KEY,
        date TEXT NOT NULL,
        event_type TEXT NOT NULL,
        level TEXT NOT NULL DEFAULT 'info',
        message TEXT NOT NULL,
        recipe_id INTEGER,
        indexer_id INTEGER,
        host_id INTEGER,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX history_date ON history(date DESC);
    """,
    # 2 — the search index also holds each recipe's step text, so a site
    # result can be checked against the recipe itself (WordPress search
    # matches comments and related-post blurbs on the page). It stores its own
    # text rather than reading the recipe row, because steps are JSON objects
    # and only their text should be searchable. The update trigger is limited
    # to indexed columns so a freshness touch does not rewrite the index.
    """
    DROP TRIGGER recipe_ai;
    DROP TRIGGER recipe_ad;
    DROP TRIGGER recipe_au;
    DROP TABLE recipe_fts;
    CREATE VIRTUAL TABLE recipe_fts USING fts5(
        title, description, author, ingredients, keywords, cuisine, category, instructions
    );
    CREATE TRIGGER recipe_ai AFTER INSERT ON recipe BEGIN
        INSERT INTO recipe_fts(rowid, title, description, author, ingredients, keywords, cuisine, category, instructions)
        VALUES (new.id, new.title, new.description, new.author, new.ingredients, new.keywords, new.cuisine, new.category,
                (SELECT group_concat(json_extract(value, '$.text'), ' ') FROM json_each(new.instructions)));
    END;
    CREATE TRIGGER recipe_ad AFTER DELETE ON recipe BEGIN
        DELETE FROM recipe_fts WHERE rowid = old.id;
    END;
    CREATE TRIGGER recipe_au AFTER UPDATE OF title, description, author, ingredients, keywords, cuisine, category, instructions
    ON recipe BEGIN
        DELETE FROM recipe_fts WHERE rowid = old.id;
        INSERT INTO recipe_fts(rowid, title, description, author, ingredients, keywords, cuisine, category, instructions)
        VALUES (new.id, new.title, new.description, new.author, new.ingredients, new.keywords, new.cuisine, new.category,
                (SELECT group_concat(json_extract(value, '$.text'), ' ') FROM json_each(new.instructions)));
    END;
    INSERT INTO recipe_fts(rowid, title, description, author, ingredients, keywords, cuisine, category, instructions)
    SELECT id, title, description, author, ingredients, keywords, cuisine, category,
           (SELECT group_concat(json_extract(value, '$.text'), ' ') FROM json_each(recipe.instructions))
    FROM recipe;
    """,
    # 3 — components: the parts of a recipe that can be made on their own
    # (the ragù in a lasagna). Derived from the stored recipe, so the table
    # can be rebuilt at any time. ingredient_groups holds the site's own
    # ingredient headings, which JSON-LD flattens away; NULL means the page
    # was stored before Ladlarr read them.
    """
    ALTER TABLE recipe ADD COLUMN ingredient_groups TEXT;

    CREATE TABLE component (
        id INTEGER PRIMARY KEY,
        recipe_id INTEGER NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
        -- stable within a recipe ("sweet-cookie-dough"); survives re-derivation
        key TEXT NOT NULL,
        position INTEGER NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,                 -- section | recipe
        headings TEXT NOT NULL DEFAULT '[]',
        steps TEXT NOT NULL DEFAULT '[]',
        ingredients TEXT NOT NULL DEFAULT '[]',
        ingredients_source TEXT NOT NULL,   -- site | detected | none
        times TEXT NOT NULL DEFAULT '[]',
        est_minutes INTEGER,
        time_source TEXT,                   -- site | estimated
        UNIQUE (recipe_id, key)
    );
    CREATE INDEX component_est ON component(est_minutes);

    CREATE TABLE component_equipment (
        component_id INTEGER NOT NULL REFERENCES component(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        equipment_id TEXT,
        optional INTEGER NOT NULL DEFAULT 0,
        alt_group INTEGER,
        evidence TEXT,
        PRIMARY KEY (component_id, name)
    );
    CREATE INDEX component_equipment_id ON component_equipment(equipment_id);

    -- Searchable text: what the part is called and what goes in it. Steps
    -- are left out on purpose: "dough" in a step that says "chill the
    -- dough" would make every component of a pie match.
    CREATE VIRTUAL TABLE component_fts USING fts5(name, headings, ingredients);
    CREATE TRIGGER component_ai AFTER INSERT ON component BEGIN
        INSERT INTO component_fts(rowid, name, headings, ingredients) VALUES (new.id, new.name, new.headings, new.ingredients);
    END;
    CREATE TRIGGER component_ad AFTER DELETE ON component BEGIN
        DELETE FROM component_fts WHERE rowid = old.id;
    END;
    CREATE TRIGGER component_au AFTER UPDATE OF name, headings, ingredients ON component BEGIN
        DELETE FROM component_fts WHERE rowid = old.id;
        INSERT INTO component_fts(rowid, name, headings, ingredients) VALUES (new.id, new.name, new.headings, new.ingredients);
    END;

    -- A component sent to a host, keyed by (recipe, component key) so the
    -- record outlives a re-derivation that renumbers component ids.
    CREATE TABLE component_import (
        id INTEGER PRIMARY KEY,
        recipe_id INTEGER NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
        component_key TEXT NOT NULL,
        host_id INTEGER NOT NULL REFERENCES host(id) ON DELETE CASCADE,
        status TEXT NOT NULL,
        remote_id TEXT,
        remote_url TEXT,
        error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (recipe_id, component_key, host_id)
    );
    """,
]


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_time(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def jdump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def jload(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS, start=1):
        if number <= version:
            continue
        conn.executescript("BEGIN;\n" + script + f"\nPRAGMA user_version = {number};\nCOMMIT;")


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    if conn.in_transaction:  # nested: join the outer transaction
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def get_config(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    return jload(row["value"], default) if row else default


def set_config(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO config(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, jdump(value)),
    )
