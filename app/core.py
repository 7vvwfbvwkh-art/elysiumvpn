"""Бизнес-логика: пользователи, подписка Premium, ключи, статусы серверов."""
import asyncio
import logging
import secrets
import time
import uuid as uuidlib

import aiohttp
from aiogram import Bot
from aiogram.types import LabeledPrice

from . import texts
from .config import Settings
from .db import Database
from .keyboards import admin_request_kb, buy_kb, buy_rows, club_kb, open_app_kb
from .xui import XUIClient, XUIError

log = logging.getLogger(__name__)
DAY = 86400
REMIND_BEFORE = 3 * DAY
INVITE_TTL = 7 * DAY   # сколько живёт неиспользованная ссылка-приглашение
FOREVER = 4102444800   # «без срока» в ответе клуба (владелец)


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

    @property
    def can_buy(self) -> bool:
        return bool(self.bot and (self.settings.stars_month or self.settings.stars_year))

    def plan_price(self, days: int) -> int:
        return {30: self.settings.stars_month, 365: self.settings.stars_year}.get(days, 0)

    async def _send(self, tg_id: int, text: str, markup=None) -> None:
        if not self.bot:
            return
        try:
            await self.bot.send_message(tg_id, text, reply_markup=markup)
        except Exception as e:  # noqa: BLE001
            log.warning("Не удалось написать %s: %s", tg_id, e)

    # ---------- пользователи ----------
    async def register(self, tg_id: int, username: str | None, full_name: str) -> dict:
        default = "active" if self.is_admin(tg_id) else "pending"
        user, created = await self.db.upsert_user(tg_id, username, full_name, default)
        if self.is_admin(tg_id) and (user["status"] != "active" or user.get("expires_at") is not None):
            await self.db.set_status(tg_id, "active")
            await self.db.set_expiry(tg_id, None)
            user = await self.db.get_user(tg_id)
        if user["status"] in ("pending", "expired"):
            user = await self.sync_club(user)
        if created and user["status"] == "pending":
            for admin_id in self.settings.admin_ids:
                await self._send(admin_id, texts.admin_new_request(user), admin_request_kb(tg_id))
        return await self.check_expiry(user)

    # ---------- клуб знакомств Elysium: VPN входит в Premium+ ----------
    @property
    def club_on(self) -> bool:
        return bool(self.settings.club_url and len(self.settings.club_key) >= 24)

    async def club_until(self, tg_id: int) -> int | None:
        """До какого времени у человека Premium+ в клубе. 0 — нет; None — клуб не ответил."""
        if not self.club_on:
            return None
        url = f"{self.settings.club_url}/api/partner/vpn"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as s:
                async with s.get(url, params={"tg_id": str(tg_id)},
                                 headers={"Authorization": f"Bearer {self.settings.club_key}"}) as r:
                    if r.status != 200:
                        log.warning("Клуб ответил %s на запрос о %s", r.status, tg_id)
                        return None
                    return int((await r.json()).get("plus_until") or 0)
        except Exception as e:  # noqa: BLE001
            log.warning("Клуб недоступен: %s", e)
            return None

    async def sync_club(self, user: dict) -> dict:
        """Сверить доступ с подпиской Premium+ в клубе."""
        tg_id = user["tg_id"]
        if not self.club_on or self.is_admin(tg_id) or user["status"] == "blocked":
            return user
        until = await self.club_until(tg_id)
        if until is None:            # клуб не ответил — ничего не меняем
            return user
        now = int(time.time())
        exp = user.get("expires_at")
        if until > now:
            new_exp = None if until >= FOREVER else until
            if user["status"] == "active" and user.get("source") != "club" and (exp is None or (new_exp and exp >= new_exp)):
                return user          # у человека и так доступ дольше (выдал админ)
            was_active = user["status"] == "active"
            await self.db.set_expiry(tg_id, new_exp)
            await self.db.set_source(tg_id, "club")
            if not was_active:
                await self._apply_status(tg_id, "active")
            user = await self.db.get_user(tg_id)
            if not was_active:
                await self._send(tg_id, texts.club_granted(user), open_app_kb(self.settings.webapp_url))
            return user
        if user.get("source") == "club" and user["status"] == "active" and (exp is None or exp > now):
            # Premium+ в клубе закончился или возвращён — доступ до сегодняшнего дня
            await self.db.set_expiry(tg_id, now)
            user = await self.db.get_user(tg_id)
        return user

    async def check_expiry(self, user: dict) -> dict:
        """Если срок вышел — переводит в expired (и отключает ключи)."""
        exp = user.get("expires_at")
        if user["status"] == "active" and exp is not None and exp <= time.time() and user.get("source") == "club":
            user = await self.sync_club(user)          # подписка в клубе могла продлиться
            exp = user.get("expires_at")
        if user["status"] == "active" and exp is not None and exp <= time.time():
            await self._apply_status(user["tg_id"], "expired")
            user = await self.db.get_user(user["tg_id"])
            if user.get("source") == "club":
                await self._send(user["tg_id"], texts.club_expired(), club_kb(self.settings.club_bot))
            else:
                await self._send(user["tg_id"], texts.expired_notice(self.can_buy),
                                 buy_kb(self.settings.stars_month, self.settings.stars_year))
        return user

    async def _apply_status(self, tg_id: int, status: str) -> None:
        """Меняет статус и включает/выключает ключи на всех серверах."""
        await self.db.set_status(tg_id, status)
        enable = status == "active"
        for key in await self.db.list_keys(tg_id):
            client = self.clients.get(key["server_code"])
            if not client:
                continue
            try:
                await client.set_enabled(key["email"], enable)
            except XUIError as e:
                log.warning("Не удалось обновить ключ %s: %s", key["email"], e)

    async def grant(self, tg_id: int, days: int, notify: bool = True) -> dict | None:
        """Открыть или продлить Premium. days=0 — навсегда."""
        user = await self.db.get_user(tg_id)
        if not user:
            return None
        now = int(time.time())
        if days == 0:
            expires = None
        else:
            cur = user.get("expires_at")
            base = cur if (cur and cur > now and user["status"] == "active") else now
            expires = base + days * DAY
        await self.db.set_expiry(tg_id, expires)
        await self.db.set_source(tg_id, "admin")
        if user["status"] != "active":
            await self._apply_status(tg_id, "active")
        user = await self.db.get_user(tg_id)
        if notify:
            await self._send(tg_id, texts.granted(user, days), open_app_kb(self.settings.webapp_url))
        return user

    # ---------- приглашения ----------
    async def bot_username(self) -> str:
        if not getattr(self, "_bot_username", None):
            self._bot_username = (await self.bot.get_me()).username
        return self._bot_username

    async def create_invite(self, admin_id: int, days: int = 30) -> dict:
        if not self.is_admin(admin_id):
            raise AccessDenied("Только для администратора")
        code = secrets.token_urlsafe(9).replace("-", "x").replace("_", "y")
        valid_until = int(time.time()) + INVITE_TTL
        await self.db.add_invite(code, days, admin_id, valid_until)
        link = f"https://t.me/{await self.bot_username()}?start=inv_{code}"
        return {"code": code, "days": days, "link": link, "valid_until": valid_until,
                "valid_text": texts.fmt_date(valid_until)}

    async def use_invite(self, code: str, tg_id: int, username: str | None, full_name: str) -> tuple[str, dict | None]:
        """Активировать приглашение. Возвращает (результат, пользователь):
        ok | used | expired | invalid | blocked | admin"""
        inv = await self.db.get_invite(code)
        if not inv:
            return "invalid", None
        if self.is_admin(tg_id):
            return "admin", None
        if inv["used_by"] is not None:
            return ("ok_again" if inv["used_by"] == tg_id else "used"), None
        if inv["expires_at"] <= time.time():
            return "expired", None
        user, _ = await self.db.upsert_user(tg_id, username, full_name, "pending")
        if user["status"] == "blocked":
            return "blocked", None
        if not await self.db.claim_invite(code, tg_id):
            return "used", None
        user = await self.grant(tg_id, inv["days"], notify=False)
        who = f"{texts.esc(full_name)}" + (f" @{texts.esc(username)}" if username else "")
        await self._send(inv["created_by"],
                         f"✦ По вашему приглашению вошёл <b>{who}</b>\n"
                         f"Premium до {texts.fmt_date(user['expires_at']) if user['expires_at'] else '∞'}")
        return "ok", user

    async def block(self, tg_id: int) -> dict | None:
        user = await self.db.get_user(tg_id)
        if not user:
            return None
        if self.is_admin(tg_id):
            raise AccessDenied("Нельзя заблокировать администратора")
        await self._apply_status(tg_id, "blocked")
        if user["status"] != "blocked":
            await self._send(tg_id, texts.blocked_notice())
        return await self.db.get_user(tg_id)

    async def process_expiry(self) -> None:
        """Фоновая проверка: напоминания и окончание Premium."""
        now = time.time()
        for user in await self.db.active_with_expiry():
            exp = user["expires_at"]
            if exp <= now:
                await self.check_expiry(user)
            elif exp - now <= REMIND_BEFORE and not user["reminded"] and user.get("source") != "club":
                await self.db.set_reminded(user["tg_id"])
                await self._send(user["tg_id"], texts.reminder(user, self.can_buy),
                                 buy_kb(self.settings.stars_month, self.settings.stars_year))

    def public_user(self, user: dict) -> dict:
        exp = user.get("expires_at")
        return {
            "id": user["tg_id"], "name": user["full_name"], "username": user.get("username"),
            "status": user["status"], "expires_at": exp,
            "expires_text": texts.fmt_date(exp) if exp else None,
            "days_left": texts.days_left(exp) if exp else None,
            "is_admin": self.is_admin(user["tg_id"]),
            "source": user.get("source") or "admin",
        }

    # ---------- оплата Telegram Stars ----------
    def _invoice(self, tg_id: int, days: int) -> dict:
        price = self.plan_price(days)
        if not price:
            raise AccessDenied("Этот тариф недоступен")
        title = f"Elysium Premium · {texts.plan_title(days)}"
        return dict(title=title, description="Приватный VPN Elysium: все страны, без ограничений скорости.",
                    payload=f"premium:{tg_id}:{days}", currency="XTR",
                    prices=[LabeledPrice(label=title, amount=price)])

    async def invoice_link(self, tg_id: int, days: int) -> str:
        user = await self.db.get_user(tg_id)
        if not self.can_buy or not user or user["status"] in ("pending", "blocked"):
            raise AccessDenied("Оплата недоступна")
        return await self.bot.create_invoice_link(**self._invoice(tg_id, days))

    async def send_invoice(self, tg_id: int, days: int) -> None:
        await self.bot.send_invoice(chat_id=tg_id, **self._invoice(tg_id, days))

    def check_payload(self, payload: str, payer_id: int) -> int | None:
        """Возвращает число дней, если счёт корректный."""
        try:
            kind, uid, days = payload.split(":")
            uid, days = int(uid), int(days)
        except ValueError:
            return None
        if kind != "premium" or uid != payer_id or not self.plan_price(days):
            return None
        return days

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
        if user:
            user = await self.check_expiry(user)
        if not user or user["status"] != "active":
            if user and user["status"] == "expired":
                raise AccessDenied("Premium закончился — продлите подписку")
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
        elif not traffic.get("enable", True):
            # подписка активна, а ключ выключен (например, после продления при недоступной панели)
            try:
                await client.set_enabled(key["email"], True)
                traffic["enable"] = True
            except XUIError as e:
                log.warning("Не удалось включить ключ %s: %s", key["email"], e)

        link = await client.build_link(key["uuid"], f"Elysium · {server.name}")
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


__all__ = ["VPNService", "AccessDenied", "UnknownServer", "buy_rows"]
