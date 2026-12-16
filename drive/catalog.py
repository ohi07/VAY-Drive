"""SQLite metadata for a single personal drive. Object keys never contain user input."""

import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException


def clean_name(value: str) -> str:
    value = value.strip()
    if (
        not value
        or value in {".", ".."}
        or len(value.encode("utf-8")) > 240
        or any(c in "/\\" or not c.isprintable() for c in value)
    ):
        raise HTTPException(
            422, "Use a printable name up to 240 bytes without slashes."
        )
    return value


class Catalog:
    def __init__(self, path, capacity):
        self.path = path
        self.capacity = capacity
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS folders(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE
                );
                CREATE TABLE IF NOT EXISTS files(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL,
                    created TEXT NOT NULL, folder TEXT REFERENCES folders(id),
                    starred INTEGER NOT NULL DEFAULT 0, trashed INTEGER NOT NULL DEFAULT 0
                );
            """)

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def snapshot(self):
        with self.connection() as db:
            items = [
                dict(row)
                for row in db.execute("SELECT * FROM files ORDER BY created DESC")
            ]
            folders = [
                dict(row) for row in db.execute("SELECT * FROM folders ORDER BY name")
            ]
            return {
                "files": items,
                "folders": folders,
                "used": sum(f["size"] for f in items),
                "capacity": self.capacity,
            }

    def new_folder(self, name):
        folder = {"id": uuid4().hex, "name": clean_name(name)}
        try:
            with self.connection(True) as db:
                db.execute("INSERT INTO folders VALUES (:id, :name)", folder)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That folder already exists.") from None
        return folder

    def remove_folder(self, key):
        with self.connection(True) as db:
            if db.execute("SELECT 1 FROM files WHERE folder=?", (key,)).fetchone():
                raise HTTPException(
                    409, "Empty this folder first, including items in Trash."
                )
            if not db.execute("DELETE FROM folders WHERE id=?", (key,)).rowcount:
                raise HTTPException(404, "Folder not found.")

    @staticmethod
    def check_folder(db, folder):
        if (
            folder is not None
            and not db.execute("SELECT 1 FROM folders WHERE id=?", (folder,)).fetchone()
        ):
            raise HTTPException(404, "Folder not found.")

    def check_space(self, db, size, folder):
        self.check_folder(db, folder)
        used = db.execute("SELECT COALESCE(SUM(size), 0) FROM files").fetchone()[0]
        if used + size > self.capacity:
            raise HTTPException(
                413, "Drive full. Empty items from Trash to free up space."
            )

    def add(self, key, name, size, folder):
        with self.connection(True) as db:
            # Recheck under a write lock in case another upload just completed.
            self.check_space(db, size, folder)
            db.execute(
                "INSERT INTO files(id,name,size,created,folder) VALUES(?,?,?,?,?)",
                (key, name, size, datetime.now(UTC).isoformat(), folder),
            )
            return self.get(db, key)

    @staticmethod
    def get(db, key):
        row = db.execute("SELECT * FROM files WHERE id=?", (key,)).fetchone()
        if row is None:
            raise HTTPException(404, "File not found.")
        return dict(row)

    def update(self, key, changes):
        with self.connection(True) as db:
            item = self.get(db, key)
            if item["trashed"] and changes != {"trashed": False}:
                raise HTTPException(409, "Restore this file before editing.")
            if "name" in changes:
                changes["name"] = clean_name(changes["name"])
            if "folder" in changes:
                self.check_folder(db, changes["folder"])
            item.update(changes)
            db.execute(
                """UPDATE files SET name=:name, folder=:folder, starred=:starred,
                          trashed=:trashed WHERE id=:id""",
                item,
            )
            return self.get(db, key)
