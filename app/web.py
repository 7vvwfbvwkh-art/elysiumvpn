"""HTTP-сервер: отдаёт мини-приложение и его API."""
import logging
import time

from aiohttp import web

from . import texts
from .auth import validate_init_data
from .config import BASE_DIR
from .core import AccessDenied, UnknownServer, VPNService
from .xui import XUIError

log = logging.getLogger(__name__)
WEBAPP_DIR = BASE_DIR / "webapp"


def _err(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status)


def _full_name(tg: dict) -> str:
    return " ".join(x for x in (tg.get("first_name"), tg.get("last_name")) if x) or "Без имени"


def create_web_app(svc: VPNService) -> web.Application:

    @web.middleware
    async def api_middleware(request: web.Request, handler):
        if not request.path.startswith("/api/"):
            return await handler(request)
        tg_user = validate_init_data(request.headers.get("X-Init-Data", ""), svc.settings.bot_token)
        if not tg_user:
            return _err(401, "Откройте приложение через Telegram")
        request["tg"] = tg_user
        try:
            return await handler(request)
        except AccessDenied as e:
            return _err(403, str(e))
        except UnknownServer:
            return _err(404, "Неизвестный сервер")
        except XUIError as e:
            log.warning("Ошибка панели: %s", e)
            return _err(502, "Сервер временно недоступен, попробуйте позже")

    def require_admin(request: web.Request) -> None:
        if not svc.is_admin(request["tg"]["id"]):
            raise AccessDenied("Только для администратора")

    async def index(_: web.Request):
        return web.FileResponse(WEBAPP_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    async def me(request: web.Request):
        tg = request["tg"]
        user = await svc.register(tg["id"], tg.get("username"), _full_name(tg))
        keys = {k["server_code"] for k in await svc.db.list_keys(tg["id"])}
        st = svc.settings
        return web.json_response({
            "user": svc.public_user(user),
            "is_admin": svc.is_admin(tg["id"]),
            "club_bot": st.club_bot if svc.club_on else None,
            "plans": [{"days": d, "stars": p} for d, p in ((30, st.stars_month), (365, st.stars_year))
                      if p and svc.can_buy and not svc.is_admin(tg["id"])],
            "servers": [{"code": s.code, "name": s.name, "flag": s.flag, "has_key": s.code in keys}
                        for s in svc.settings.servers],
        })

    async def status(_: web.Request):
        return web.json_response(await svc.servers_status())

    async def get_key(request: web.Request):
        info = await svc.get_key(request["tg"]["id"], request.match_info["code"], create=False)
        return web.json_response({"key": info})

    async def create_key(request: web.Request):
        info = await svc.get_key(request["tg"]["id"], request.match_info["code"], create=True)
        return web.json_response({"key": info})

    async def admin_users(request: web.Request):
        require_admin(request)
        users = await svc.db.list_users()
        return web.json_response({"users": [{**svc.public_user(u), "keys": u["keys_count"]} for u in users]})

    async def admin_action(request: web.Request):
        require_admin(request)
        action = request.match_info["action"]
        uid = int(request.match_info["uid"])
        if action == "block":
            user = await svc.block(uid)
        elif action == "approve":
            user = await svc.grant(uid, svc.settings.default_days)
        elif action.startswith("grant-") and action[6:].isdigit():
            user = await svc.grant(uid, int(action[6:]))
        else:
            return _err(400, "Неизвестное действие")
        if not user:
            return _err(404, "Пользователь не найден")
        return web.json_response({"ok": True, "user": svc.public_user(user)})

    async def admin_invite(request: web.Request):
        require_admin(request)
        days = int(request.match_info["days"])
        if not 0 < days <= 3650:
            return _err(400, "Неверный срок")
        return web.json_response(await svc.create_invite(request["tg"]["id"], days))

    async def admin_invites(request: web.Request):
        require_admin(request)
        rows = await svc.db.list_invites()
        now = time.time()
        out = []
        for r in rows:
            state = "used" if r["used_by"] else ("expired" if r["expires_at"] <= now else "free")
            out.append({"code": r["code"], "days": r["days"], "state": state,
                        "who": (r["used_name"] or "") + (f" @{r['used_username']}" if r["used_username"] else ""),
                        "valid_text": texts.fmt_date(r["expires_at"])})
        return web.json_response({"invites": out})

    async def invoice(request: web.Request):
        days = int(request.match_info["days"])
        link = await svc.invoice_link(request["tg"]["id"], days)
        return web.json_response({"link": link})

    async def health(_: web.Request):
        return web.json_response({"ok": True})

    app = web.Application(middlewares=[api_middleware])
    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_static("/static/", WEBAPP_DIR / "static")
    app.router.add_get("/api/me", me)
    app.router.add_get("/api/status", status)
    app.router.add_get("/api/key/{code}", get_key)
    app.router.add_post("/api/key/{code}", create_key)
    app.router.add_get("/api/admin/users", admin_users)
    app.router.add_post(r"/api/admin/users/{uid:\d+}/{action}", admin_action)
    app.router.add_post(r"/api/admin/invite/{days:\d+}", admin_invite)
    app.router.add_get("/api/admin/invites", admin_invites)
    app.router.add_post(r"/api/invoice/{days:\d+}", invoice)
    return app
