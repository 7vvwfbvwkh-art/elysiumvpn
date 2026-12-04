import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeChat, MenuButtonWebApp, WebAppInfo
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
            BotCommand(command="start", description="Главная"),
            BotCommand(command="vpn", description="Открыть Elysium"),
            BotCommand(command="premium", description="Мой Premium"),
        ])
        for admin_id in settings.admin_ids:   # админу — ещё и /invite в меню
            try:
                await bot.set_my_commands([
                    BotCommand(command="start", description="Главная"),
                    BotCommand(command="vpn", description="Открыть Elysium"),
                    BotCommand(command="invite", description="Пригласить человека на месяц"),
                    BotCommand(command="users", description="Участники"),
                ], scope=BotCommandScopeChat(chat_id=admin_id))
            except Exception as e:  # noqa: BLE001
                logging.warning("Команды админа: %s", e)
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Elysium", web_app=WebAppInfo(url=settings.webapp_url)))
        await bot.set_my_short_description(
            "Elysium Premium · 楽園\nЗакрытый VPN-клуб: несколько стран, ключ в одно касание.")
        await bot.set_my_description(
            "E L Y S I U M  ✦  P R E M I U M\n楽園 · 金継ぎ\n\n"
            "Приватный VPN для своих.\n"
            "• Несколько стран, протокол VLESS Reality\n"
            "• Ключ и QR-код в одно касание\n"
            "• Доступ по приглашению\n\n"
            "Нажмите «Старт», чтобы подать заявку.")
    except Exception as e:  # noqa: BLE001
        log.warning("Не удалось настроить меню бота: %s", e)

    for code, ok in (await svc.servers_status()).items():
        log.info("Сервер %s: %s", code, "OK" if ok else "НЕДОСТУПЕН — проверьте servers.json")

    async def expiry_loop():
        while True:
            try:
                await svc.process_expiry()
            except Exception as e:  # noqa: BLE001
                log.warning("Проверка подписок: %s", e)
            await asyncio.sleep(300)

    expiry_task = asyncio.create_task(expiry_loop())
    try:
        await dp.start_polling(bot)
    finally:
        expiry_task.cancel()
        await runner.cleanup()
        for c in clients.values():
            await c.close()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
