"""Бизнес-логика: пользователи, ключи, статусы серверов."""
import asyncio
import html
import logging
import secrets
import uuid as uuidlib

from aiogram import Bot

from .config import Settings
from .db import Database
from .keyboards import admin_request_kb, open_app_kb
from .xui import XUIClient, XUIError

log = logging.getLogger(__name__)


class AccessDenied(Exception):
    pass


class UnknownServer(Exception):
    pass


class VPNService:
    def __init__(self, settings: Settings, db: Database, clients: dict[str, XUIClient],
                 bot: Bot | None = None):
        self.settings = settings
        self.db = db
        self.clients = clients
        self.bot = bot
        self.servers = {s.code: s for s in settings.servers}

    def is_admin(self, tg_id: int) -> bool:
        return tg_id in self.settings.admin_ids

    # ---------- пользователи ----------
    async def register(self, tg_id: int, username: str | None, full_name: str) -> dict:
        default = "active" if self.is_admin(tg_id) else "pending"
        user, created = await self.db.upsert_user(tg_id, username, full_name, default)
        if self.is_admin(tg_id) and user["status"] != "active":
            await self.db.set_status(tg_id, "active")
            user["status"] = "active"
        if created and user["status"] == "pending":
            await self._notify_admins_new(user)
        return user

    async def _notify_admins_new(self, user: dict) -> None:
        if not self.bot:
            return
        uname = f" (@{user['username']})" if user.get("username") else ""
        text = (f"🆕 Новая заявка на доступ\n\n"
                f"<b>{html.escape(user['full_name'] or 'Без имени')}</b>{html.escape(uname)}\n"
                f"ID: <code>{user['tg_id']}</code>")
        for admin_id in self.settings.admin_ids:
            try:
                await self.bot.send_message(admin_id, text, reply_markup=admin_request_kb(user["tg_id"]))
            except Exception as e:  # noqa: BLE001
                log.warning("Не удалось уведомить админа %s: %s", admin_id, e)

    async def set_status(self, tg_id: int, status: str) -> dict | None:
        user = await self.db.get_user(tg_id)
        if not user:
            return None
        if self.is_admin(tg_id) and status != "active":
            raise AccessDenied("Нельзя заблокировать администратора")
        await self.db.set_status(tg_id, status)
        enable = status == "active"

        # включаем/выключаем ключи на всех серверах
        for key in await self.db.list_keys(tg_id):
            client = self.clients.get(key["server_code"])
            if not client:
                continue
            try:
                await client.set_enabled(key["email"], enable)
            except XUIError as e:
                log.warning("Не удалось обновить ключ %s: %s", key["email"], e)

        if self.bot and user["status"] != status:
            try:
                if status == "active":
                    await self.bot.send_message(
                        tg_id, "✅ Доступ открыт! Жми кнопку — выбирай страну и подключайся.",
                        reply_markup=open_app_kb(self.settings.webapp_url))
                elif status == "blocked":
                    await self.bot.send_message(tg_id, "⛔ Доступ к VPN отключён администратором.")
            except Exception as e:  # noqa: BLE001
                log.warning("Не удалось написать пользователю %s: %s", tg_id, e)
        user["status"] = status
        return user

    # ---------- ключи ----------
    def _client_payload(self, key: dict, flow: str, enable: bool) -> dict:
        return {
            "id": key["uuid"],
            "flow": flow,
            "email": key["email"],
            "limitIp": self.settings.ip_limit,
            "totalGB": self.settings.traffic_limit_gb * 1024 ** 3,
            "expiryTime": 0,
            "enable": enable,
            "tgId": int(key["email"].split("_")[0][2:]),
            "subId": key["sub_id"],
            "comment": "elysiumvpn",
            "reset": 0,
        }

    async def get_key(self, tg_id: int, code: str, create: bool = False) -> dict | None:
        server = self.servers.get(code)
        if not server:
            raise UnknownServer(code)
        user = await self.db.get_user(tg_id)
        if not user or user["status"] != "active":
            raise AccessDenied("Доступ ещё не одобрен")

        client = self.clients[code]
        key = await self.db.get_key(tg_id, code)
        if key is None:
            if not create:
                return None
            key = {
                "uuid": str(uuidlib.uuid4()),
                "email": f"tg{tg_id}_{code}_{secrets.token_hex(2)}",
                "sub_id": secrets.token_hex(8),
            }
            await client.add_client(self._client_payload(key, await client.flow(), True))
            await self.db.add_key(tg_id, code, key["uuid"], key["email"], key["sub_id"])

        traffic = await client.get_traffic(key["email"])
        if traffic is None:
            # клиента удалили в панели вручную — восстанавливаем с тем же UUID
            await client.add_client(self._client_payload(key, await client.flow(), True))
            traffic = await client.get_traffic(key["email"]) or {}

        link = await client.build_link(key["uuid"], f"{server.flag} {server.name}".strip())
        return {
            "server": code,
            "link": link,
            "up": traffic.get("up", 0),
            "down": traffic.get("down", 0),
            "total": traffic.get("total", 0),
            "enable": traffic.get("enable", True),
        }

    # ---------- серверы ----------
    async def servers_status(self) -> dict[str, bool]:
        codes = list(self.clients)
        results = await asyncio.gather(*(self.clients[c].is_online() for c in codes))
        return dict(zip(codes, results))
