import time
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id      INTEGER PRIMARY KEY,
    username   TEXT,
    full_name  TEXT,
    status     TEXT NOT NULL DEFAULT 'pending',   -- pending | active | blocked
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS keys (
    tg_id       INTEGER NOT NULL,
    server_code TEXT NOT NULL,
    uuid        TEXT NOT NULL,
    email       TEXT NOT NULL,
    sub_id      TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    PRIMARY KEY (tg_id, server_code)
);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def init(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

    async def _one(self, sql: str, *args) -> dict | None:
        async with self.conn.execute(sql, args) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def _all(self, sql: str, *args) -> list[dict]:
        async with self.conn.execute(sql, args) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # ---- пользователи ----
    async def get_user(self, tg_id: int) -> dict | None:
        return await self._one("SELECT * FROM users WHERE tg_id = ?", tg_id)

    async def upsert_user(self, tg_id: int, username: str | None, full_name: str,
                          default_status: str) -> tuple[dict, bool]:
        existing = await self.get_user(tg_id)
        if existing:
            await self.conn.execute(
                "UPDATE users SET username = ?, full_name = ? WHERE tg_id = ?",
                (username, full_name, tg_id))
            await self.conn.commit()
            return await self.get_user(tg_id), False
        await self.conn.execute(
            "INSERT INTO users (tg_id, username, full_name, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (tg_id, username, full_name, default_status, int(time.time())))
        await self.conn.commit()
        return await self.get_user(tg_id), True

    async def set_status(self, tg_id: int, status: str) -> None:
        await self.conn.execute("UPDATE users SET status = ? WHERE tg_id = ?", (status, tg_id))
        await self.conn.commit()

    async def list_users(self) -> list[dict]:
        return await self._all("""
            SELECT u.*, (SELECT COUNT(*) FROM keys k WHERE k.tg_id = u.tg_id) AS keys_count
            FROM users u
            ORDER BY CASE u.status WHEN 'pending' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, u.created_at DESC
        """)

    # ---- ключи ----
    async def get_key(self, tg_id: int, code: str) -> dict | None:
        return await self._one("SELECT * FROM keys WHERE tg_id = ? AND server_code = ?", tg_id, code)

    async def list_keys(self, tg_id: int) -> list[dict]:
        return await self._all("SELECT * FROM keys WHERE tg_id = ?", tg_id)

    async def add_key(self, tg_id: int, code: str, uuid: str, email: str, sub_id: str) -> None:
        await self.conn.execute(
            "INSERT OR REPLACE INTO keys (tg_id, server_code, uuid, email, sub_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (tg_id, code, uuid, email, sub_id, int(time.time())))
        await self.conn.commit()
