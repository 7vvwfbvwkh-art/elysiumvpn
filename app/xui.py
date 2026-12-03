"""Клиент для API панели 3x-ui (MHSanaei/3x-ui)."""
import asyncio
import json
import logging
import time
from urllib.parse import quote, urlencode

import aiohttp

from .config import Server

log = logging.getLogger(__name__)


class XUIError(Exception):
    pass


def build_vless_link(inbound: dict, host: str, uuid: str, flow: str, remark: str) -> str:
    """Собирает ссылку vless://… по настройкам inbound из панели."""
    stream = inbound["_stream"]
    network = stream.get("network", "tcp")
    security = stream.get("security", "none")
    params: dict[str, str] = {"type": network, "security": security, "encryption": "none"}

    if security == "reality":
        rs = stream.get("realitySettings", {})
        rset = rs.get("settings", {})
        params["pbk"] = rset.get("publicKey", "")
        params["fp"] = rset.get("fingerprint") or "chrome"
        if rs.get("serverNames"):
            params["sni"] = rs["serverNames"][0]
        if rs.get("shortIds"):
            params["sid"] = rs["shortIds"][0]
        if rset.get("spiderX"):
            params["spx"] = rset["spiderX"]
    elif security == "tls":
        ts = stream.get("tlsSettings", {})
        if ts.get("serverName"):
            params["sni"] = ts["serverName"]
        fp = ts.get("settings", {}).get("fingerprint")
        if fp:
            params["fp"] = fp
        if ts.get("alpn"):
            params["alpn"] = ",".join(ts["alpn"])

    if network == "ws":
        ws = stream.get("wsSettings", {})
        params["path"] = ws.get("path", "/")
        ws_host = ws.get("host") or ws.get("headers", {}).get("Host")
        if ws_host:
            params["host"] = ws_host
    elif network == "grpc":
        params["serviceName"] = stream.get("grpcSettings", {}).get("serviceName", "")
    elif network in ("xhttp", "httpupgrade"):
        xs = stream.get(f"{network}Settings", {})
        params["path"] = xs.get("path", "/")
        if xs.get("host"):
            params["host"] = xs["host"]
    elif network == "tcp":
        if stream.get("tcpSettings", {}).get("header", {}).get("type") == "http":
            params["headerType"] = "http"

    if flow:
        params["flow"] = flow

    query = urlencode(params, quote_via=quote, safe="")
    return f"vless://{uuid}@{host}:{inbound['port']}?{query}#{quote(remark)}"


class XUIClient:
    INBOUND_TTL = 300  # сек, кэш настроек inbound

    def __init__(self, server: Server):
        self.server = server
        self._session: aiohttp.ClientSession | None = None
        self._lock = asyncio.Lock()
        self._logged_in = False
        self._inbound: dict | None = None
        self._inbound_at = 0.0

    @property
    def _ssl(self):
        return None if self.server.verify_ssl else False

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(unsafe=True),  # нужно, если панель открыта по IP
                timeout=aiohttp.ClientTimeout(total=15),
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _login(self) -> None:
        url = f"{self.server.panel_url}/login"
        try:
            async with self._get_session().post(
                url, data={"username": self.server.username, "password": self.server.password},
                ssl=self._ssl,
            ) as r:
                data = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            raise XUIError(f"[{self.server.code}] панель недоступна: {e}") from e
        if not data.get("success"):
            raise XUIError(f"[{self.server.code}] панель не приняла логин/пароль")
        self._logged_in = True

    async def _call(self, method: str, path: str, **kwargs):
        url = f"{self.server.panel_url}{path}"
        for attempt in (1, 2):
            if not self._logged_in:
                async with self._lock:
                    if not self._logged_in:
                        await self._login()
            try:
                async with self._get_session().request(
                    method, url, ssl=self._ssl, allow_redirects=False, **kwargs
                ) as r:
                    status = r.status
                    text = await r.text()
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                raise XUIError(f"[{self.server.code}] панель недоступна: {e}") from e

            # Сессия протухла: панель отвечает редиректом/404/HTML вместо JSON
            if status in (301, 302, 307, 401, 403, 404) and attempt == 1:
                self._logged_in = False
                continue
            try:
                data = json.loads(text)
            except ValueError:
                if attempt == 1:
                    self._logged_in = False
                    continue
                raise XUIError(f"[{self.server.code}] неожиданный ответ панели (HTTP {status})")
            if not data.get("success"):
                raise XUIError(f"[{self.server.code}] {data.get('msg') or 'ошибка панели'}")
            return data.get("obj")
        raise XUIError(f"[{self.server.code}] не удалось авторизоваться в панели")

    # ---- inbound ----
    async def get_inbound(self, force: bool = False) -> dict:
        if not force and self._inbound and time.monotonic() - self._inbound_at < self.INBOUND_TTL:
            return self._inbound
        obj = await self._call("GET", f"/panel/api/inbounds/get/{self.server.inbound_id}")
        if not obj:
            raise XUIError(f"[{self.server.code}] inbound {self.server.inbound_id} не найден")
        if obj.get("protocol") != "vless":
            raise XUIError(f"[{self.server.code}] inbound {self.server.inbound_id} должен быть VLESS")
        obj["_stream"] = json.loads(obj.get("streamSettings") or "{}")
        self._inbound, self._inbound_at = obj, time.monotonic()
        return obj

    async def flow(self) -> str:
        stream = (await self.get_inbound())["_stream"]
        if stream.get("network", "tcp") == "tcp" and stream.get("security") in ("reality", "tls"):
            return "xtls-rprx-vision"
        return ""

    async def build_link(self, uuid: str, remark: str) -> str:
        inbound = await self.get_inbound()
        return build_vless_link(inbound, self.server.host, uuid, await self.flow(), remark)

    # ---- клиенты ----
    def _settings(self, client: dict) -> dict:
        return {"id": self.server.inbound_id, "settings": json.dumps({"clients": [client]})}

    async def add_client(self, client: dict) -> None:
        await self._call("POST", "/panel/api/inbounds/addClient", json=self._settings(client))

    async def update_client(self, client: dict) -> None:
        await self._call("POST", f"/panel/api/inbounds/updateClient/{client['id']}",
                         json=self._settings(client))

    async def get_traffic(self, email: str) -> dict | None:
        return await self._call("GET", f"/panel/api/inbounds/getClientTraffics/{quote(email)}")

    async def is_online(self) -> bool:
        try:
            await asyncio.wait_for(self.get_inbound(force=True), timeout=8)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("Сервер %s недоступен: %s", self.server.code, e)
            return False
