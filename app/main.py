import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo
from aiohttp import web

from .bot import build_router
from .config import load_settings
from .core import VPNService
from .db import Database
from .web import create_web_app
from .xui import XUIClient

log = logging.getLogger("vpn-bot")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()

    db = Database(settings.db_path)
    await db.init()
    clients = {s.code: XUIClient(s) for s in settings.servers}
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    svc = VPNService(settings, db, clients, bot)

    dp = Dispatcher()
    dp.include_router(build_router(svc))

    runner = web.AppRunner(create_web_app(svc))
    await runner.setup()
    await web.TCPSite(runner, settings.web_host, settings.web_port).start()
    log.info("Мини-приложение слушает %s:%s", settings.web_host, settings.web_port)

    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Начать"),
            BotCommand(command="vpn", description="Открыть VPN"),
        ])
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="VPN", web_app=WebAppInfo(url=settings.webapp_url)))
    except Exception as e:  # noqa: BLE001
        log.warning("Не удалось настроить меню бота: %s", e)

    for code, ok in (await svc.servers_status()).items():
        log.info("Сервер %s: %s", code, "OK" if ok else "НЕДОСТУПЕН — проверьте servers.json")

    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        for c in clients.values():
            await c.close()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
