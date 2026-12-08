from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

COOKIE = "qa_session"
SESSION_SECONDS = 12 * 60 * 60


def enabled() -> bool:
    production = os.getenv("QUANTAGENT_ENV", "").strip().lower() in {"prod", "production", "staging"}
    return production or os.getenv("QUANTAGENT_TOKEN_LOGIN", "").strip().lower() in {"1", "true", "yes", "on"}


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class TokenStore:
    def __init__(self, path: Path | None = None):
        self.path = path or Path(os.getenv("QUANTAGENT_AUTH_DB", "data/auth/state.sqlite3"))

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS login_token (id INTEGER PRIMARY KEY CHECK (id=1), digest TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL)")
            if db.execute("SELECT id FROM login_token WHERE id=1").fetchone() is None:
                db.execute("INSERT OR IGNORE INTO login_token VALUES (1, ?)", (_digest(secrets.token_urlsafe(32)),))

    def login(self, token: str) -> str | None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            (current,) = db.execute("SELECT digest FROM login_token WHERE id=1").fetchone()
            if not hmac.compare_digest(current, _digest(token)):
                return None
            now = int(time.time())
            session = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?)", (_digest(session), now + SESSION_SECONDS))
            return session

    @staticmethod
    def _valid(db, session: str) -> bool:
        return bool(session and len(session) == 43 and db.execute(
            "SELECT 1 FROM sessions WHERE digest=? AND expires>?", (_digest(session), int(time.time()))
        ).fetchone())

    def valid(self, session: str) -> bool:
        if not session:
            return False
        with self._connect() as db:
            return self._valid(db, session)

    def logout(self, session: str):
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (_digest(session),))

    def rotate(self, session: str | None = None) -> str | None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if session is not None and not self._valid(db, session):
                return None
            token = secrets.token_urlsafe(32)
            db.execute("UPDATE login_token SET digest=? WHERE id=1", (_digest(token),))
            db.execute("DELETE FROM sessions")
            return token


def main():
    store = TokenStore()
    store.initialize()
    print(store.rotate())


if __name__ == "__main__":
    main()
