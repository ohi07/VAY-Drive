"""PostgreSQL schema and atomic, one-time import of the original SQLite catalog."""

import sqlite3
from contextlib import closing

import psycopg
from psycopg.rows import dict_row

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
    username text PRIMARY KEY,
    digest text,
    enabled boolean NOT NULL DEFAULT true,
    generation bigint NOT NULL DEFAULT 1,
    CHECK ((username='owner') = (digest IS NULL))
);
CREATE TABLE IF NOT EXISTS folders(
    id text PRIMARY KEY,
    username text NOT NULL REFERENCES accounts,
    name text NOT NULL,
    parent text,
    UNIQUE(username,id),
    FOREIGN KEY(username,parent) REFERENCES folders(username,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS sibling_names
    ON folders(username,parent,lower(name)) NULLS NOT DISTINCT;
CREATE TABLE IF NOT EXISTS files(
    id text PRIMARY KEY,
    username text NOT NULL REFERENCES accounts,
    name text NOT NULL,
    size bigint NOT NULL CHECK(size>=0),
    created timestamptz NOT NULL,
    folder text,
    starred boolean NOT NULL DEFAULT false,
    trashed boolean NOT NULL DEFAULT false,
    FOREIGN KEY(username,folder) REFERENCES folders(username,id)
);
CREATE INDEX IF NOT EXISTS files_by_user ON files(username,created DESC);
CREATE TABLE IF NOT EXISTS migrations(version int PRIMARY KEY);
"""


class Database:
    def __init__(self, settings):
        self.url = settings.database_url
        self.capacity = settings.capacity
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(70861542)")
            db.execute(SCHEMA)
            db.execute(
                "INSERT INTO accounts(username) VALUES ('owner') ON CONFLICT DO NOTHING"
            )
            if db.execute("SELECT 1 FROM migrations WHERE version=2").fetchone():
                return
            path = settings.legacy_path
            if path and path.is_file():
                self.import_legacy(db, path)
            db.execute("INSERT INTO migrations VALUES (2)")

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    @staticmethod
    def import_legacy(db, path):
        # Keep original keys, including those in Trash. Do not touch the object store.
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as old:
            old.execute("BEGIN")
            with db.cursor() as cur:
                cur.executemany(
                    "INSERT INTO folders(username,id,name) VALUES ('owner',%s,%s)",
                    old.execute("SELECT id,name FROM folders"),
                )
                rows = old.execute(
                    "SELECT id,name,size,created,folder,starred,trashed FROM files"
                )
                cur.executemany(
                    """INSERT INTO files(username,id,name,size,created,folder,starred,trashed)
                    VALUES ('owner',%s,%s,%s,%s,%s,%s,%s)""",
                    ((*row[:5], bool(row[5]), bool(row[6])) for row in rows),
                )
