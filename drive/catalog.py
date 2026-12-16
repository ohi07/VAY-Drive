"""Every query runs in the authenticated user's private namespace."""

from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from psycopg.errors import UniqueViolation


def clean_name(value: str) -> str:
    value = value.strip()
    if (
        not value
        or value in {".", ".."}
        or any(c in "/\\" or not c.isprintable() for c in value)
        or len(value.encode("utf-8")) > 240
    ):
        raise HTTPException(
            422, "Use a printable name up to 240 bytes without slashes."
        )
    return value


class Catalog:
    def __init__(self, database, username, generation):
        self.database = database
        self.user = username
        self.generation = generation

    @contextmanager
    def connection(self, write=False):
        with self.database.connect() as db:
            # Serialize writes per account, including competing uploads and folder moves.
            check = (
                "SELECT 1 FROM accounts WHERE username=%s AND generation=%s AND enabled"
            )
            if write:
                check += " FOR UPDATE"
            else:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            if not db.execute(check, (self.user, self.generation)).fetchone():
                raise HTTPException(401, "Sign in to continue.")
            yield db

    def snapshot(self):
        with self.connection() as db:
            items = db.execute(
                """SELECT id,name,size,created,folder,starred,trashed FROM files
                WHERE username=%s ORDER BY created DESC""",
                (self.user,),
            ).fetchall()
            folders = db.execute(
                "SELECT id,name,parent FROM folders WHERE username=%s ORDER BY name",
                (self.user,),
            ).fetchall()
            return {
                "username": self.user,
                "files": items,
                "folders": folders,
                "used": sum(f["size"] for f in items),
                "capacity": self.database.capacity,
            }

    def check_folder(self, db, key):
        if key is None:
            return None
        row = db.execute(
            "SELECT id,name,parent FROM folders WHERE username=%s AND id=%s",
            (self.user, key),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Folder not found.")
        return row

    def save_folder(self, name, parent, key=None):
        name = clean_name(name)
        try:
            with self.connection(True) as db:
                self.check_folder(db, parent)
                if key is None:
                    key = uuid4().hex
                    db.execute(
                        "INSERT INTO folders(username,id,name,parent) VALUES (%s,%s,%s,%s)",
                        (self.user, key, name, parent),
                    )
                else:
                    self.check_folder(db, key)
                    if (
                        parent is not None
                        and db.execute(
                            """
                        WITH RECURSIVE ancestors AS (
                            SELECT id,parent FROM folders WHERE username=%s AND id=%s
                            UNION
                            SELECT f.id,f.parent FROM folders f JOIN ancestors a ON f.id=a.parent
                            WHERE f.username=%s
                        ) SELECT 1 FROM ancestors WHERE id=%s
                        """,
                            (self.user, parent, self.user, key),
                        ).fetchone()
                    ):
                        raise HTTPException(
                            409, "Choose a location outside this folder."
                        )
                    db.execute(
                        "UPDATE folders SET name=%s,parent=%s WHERE username=%s AND id=%s",
                        (name, parent, self.user, key),
                    )
                return self.check_folder(db, key)
        except UniqueViolation:
            raise HTTPException(409, "That folder already exists here.") from None

    def remove_folder(self, key):
        with self.connection(True) as db:
            self.check_folder(db, key)
            if db.execute(
                """SELECT 1 FROM files WHERE username=%s AND folder=%s
                UNION ALL SELECT 1 FROM folders WHERE username=%s AND parent=%s LIMIT 1""",
                (self.user, key, self.user, key),
            ).fetchone():
                raise HTTPException(
                    409,
                    "Empty this folder first, including subfolders and items in Trash.",
                )
            db.execute(
                "DELETE FROM folders WHERE username=%s AND id=%s", (self.user, key)
            )

    def check_space(self, db, size, folder):
        self.check_folder(db, folder)
        used = db.execute(
            "SELECT COALESCE(SUM(size),0) AS used FROM files WHERE username=%s",
            (self.user,),
        ).fetchone()["used"]
        if used + size > self.database.capacity:
            raise HTTPException(
                413, "Drive full. Empty items from Trash to free up space."
            )

    def add(self, key, name, size, folder):
        with self.connection(True) as db:
            self.check_space(db, size, folder)
            db.execute(
                """INSERT INTO files(username,id,name,size,created,folder)
                VALUES (%s,%s,%s,%s,%s,%s)""",
                (self.user, key, name, size, datetime.now(UTC), folder),
            )
            return self.get(db, key)

    def get(self, db, key):
        row = db.execute(
            """SELECT id,name,size,created,folder,starred,trashed FROM files
            WHERE username=%s AND id=%s""",
            (self.user, key),
        ).fetchone()
        if not row:
            raise HTTPException(404, "File not found.")
        return row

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
                """UPDATE files SET name=%(name)s,folder=%(folder)s,starred=%(starred)s,
                trashed=%(trashed)s WHERE username=%(user)s AND id=%(id)s""",
                {**item, "user": self.user},
            )
            return self.get(db, key)
