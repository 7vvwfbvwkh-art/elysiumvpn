import time
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id      INTEGER PRIMARY KEY,
    username   TEXT,
    full_name  TEXT,
    status     TEXT NOT NULL DEFAULT 'pending',   -- pending | active | expired | blocked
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
CREATE TABLE IF NOT EXISTS invites (
    code       TEXT PRIMARY KEY,
    days       INTEGER NOT NULL,
    created_by INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,      -- до когда ссылкой можно воспользоваться
    used_by    INTEGER,
    used_at    INTEGER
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
        # миграции: подписка Premium
        async with self.conn.execute("PRAGMA table_info(users)") as cur:
            cols = {r[1] for r in await cur.fetchall()}
        if "expires_at" not in cols:   # NULL = бессрочно
            await self.conn.execute("ALTER TABLE users ADD COLUMN expires_at INTEGER")
        if "source" not in cols:       # откуда доступ: admin (выдал админ/оплата здесь) | club (Premium+ в клубе)
            await self.conn.execute("ALTER TABLE users ADD COLUMN source TEXT NOT NULL DEFAULT 'admin'")
        if "reminded" not in cols:
            await self.conn.execute("ALTER TABLE users ADD COLUMN reminded INTEGER NOT NULL DEFAULT 0")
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

    async def set_expiry(self, tg_id: int, expires_at: int | None) -> None:
        await self.conn.execute("UPDATE users SET expires_at = ?, reminded = 0 WHERE tg_id = ?",
                                (expires_at, tg_id))
        await self.conn.commit()

    async def set_source(self, tg_id: int, source: str) -> None:
        await self.conn.execute("UPDATE users SET source = ? WHERE tg_id = ?", (source, tg_id))
        await self.conn.commit()

    async def set_reminded(self, tg_id: int) -> None:
        await self.conn.execute("UPDATE users SET reminded = 1 WHERE tg_id = ?", (tg_id,))
        await self.conn.commit()

    async def active_with_expiry(self) -> list[dict]:
        return await self._all(
            "SELECT * FROM users WHERE status = 'active' AND expires_at IS NOT NULL")

    async def list_users(self) -> list[dict]:
        return await self._all("""
            SELECT u.*, (SELECT COUNT(*) FROM keys k WHERE k.tg_id = u.tg_id) AS keys_count
            FROM users u
            ORDER BY CASE u.status WHEN 'pending' THEN 0 WHEN 'expired' THEN 1 WHEN 'active' THEN 2 ELSE 3 END, u.created_at DESC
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

    # ---- приглашения ----
    async def add_invite(self, code: str, days: int, created_by: int, valid_until: int) -> None:
        await self.conn.execute(
            "INSERT INTO invites (code, days, created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (code, days, created_by, int(time.time()), valid_until))
        await self.conn.commit()

    async def get_invite(self, code: str) -> dict | None:
        return await self._one("SELECT * FROM invites WHERE code = ?", code)

    async def claim_invite(self, code: str, tg_id: int) -> bool:
        """Атомарно занять приглашение. True — если оно было свободно и не просрочено."""
        now = int(time.time())
        cur = await self.conn.execute(
            "UPDATE invites SET used_by = ?, used_at = ? WHERE code = ? AND used_by IS NULL AND expires_at > ?",
            (tg_id, now, code, now))
        await self.conn.commit()
        return cur.rowcount == 1

    async def list_invites(self, limit: int = 20) -> list[dict]:
        return await self._all("""
            SELECT i.*, u.full_name AS used_name, u.username AS used_username
            FROM invites i LEFT JOIN users u ON u.tg_id = i.used_by
            ORDER BY i.created_at DESC LIMIT ?""", limit)
