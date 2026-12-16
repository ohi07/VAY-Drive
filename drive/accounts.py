"""Only the installation owner can provision or suspend accounts."""

import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException
from psycopg.errors import UniqueViolation

hasher = PasswordHasher()


class Accounts:
    def __init__(self, database, owner_password):
        self.database = database
        self.owner_password = owner_password
        self.dummy = hasher.hash(secrets.token_hex(32))

    def authenticate(self, username, password):
        username = username.strip().lower()
        with self.database.connect() as db:
            row = db.execute(
                "SELECT digest,enabled,generation FROM accounts WHERE username=%s",
                (username,),
            ).fetchone()
        if username == "owner":
            valid = secrets.compare_digest(
                password.encode(), self.owner_password.encode()
            )
        else:
            try:
                valid = hasher.verify(row["digest"] if row else self.dummy, password)
            except VerifyMismatchError:
                valid = False
        if not row or not valid or not row["enabled"]:
            raise HTTPException(401, "Incorrect username or password.")
        return f"{username}:{row['generation']}"

    def list_members(self):
        with self.database.connect() as db:
            return db.execute("""SELECT username,enabled FROM accounts
                WHERE username <> 'owner' ORDER BY username""").fetchall()

    def create(self, username, password):
        username = username.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", username):
            raise HTTPException(
                422, "Use 3–32 letters, numbers, underscores, dots or hyphens."
            )
        digest = self.password_digest(password)
        try:
            with self.database.connect() as db:
                db.execute(
                    "INSERT INTO accounts(username,digest) VALUES (%s,%s)",
                    (username, digest),
                )
        except UniqueViolation:
            raise HTTPException(409, "Username is taken.") from None
        return {"username": username, "enabled": True}

    def set_enabled(self, username, enabled):
        with self.database.connect() as db:
            # Invalidates existing sessions even if the account is later re-enabled.
            row = db.execute(
                """UPDATE accounts SET enabled=%s, generation=generation+1
                WHERE username=%s AND username <> 'owner' RETURNING username,enabled""",
                (enabled, username),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Member not found.")
            return row

    @staticmethod
    def password_digest(password):
        if len(password.strip()) < 12 or len(password) > 256:
            raise HTTPException(422, "Use a password with 12–256 characters.")
        return hasher.hash(password)

    def change_password(self, catalog, current, password):
        if catalog.user == "owner":
            raise HTTPException(403, "Change the owner password in .env.")
        self.authenticate(catalog.user, current)
        if current == password:
            raise HTTPException(422, "Choose a different password.")
        digest = self.password_digest(password)
        with catalog.connection(True) as db:
            db.execute(
                "UPDATE accounts SET digest=%s,generation=generation+1 WHERE username=%s",
                (digest, catalog.user),
            )
