import html

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from .core import AccessDenied, VPNService
from .keyboards import open_app_kb

STATUS_LABEL = {"pending": "⏳", "active": "✅", "blocked": "⛔"}


def build_router(svc: VPNService) -> Router:
    router = Router()
    url = svc.settings.webapp_url

    @router.message(CommandStart())
    async def start(m: Message):
        u = m.from_user
        user = await svc.register(u.id, u.username, u.full_name)
        name = html.escape(u.first_name or "друг")
        if user["status"] == "active":
            await m.answer(
                f"Привет, {name}! 👋\n\nЖми кнопку ниже: там выбор страны, твой ключ, "
                f"QR-код и инструкция по подключению.",
                reply_markup=open_app_kb(url))
        elif user["status"] == "pending":
            await m.answer(
                f"Привет, {name}! 👋\n\n⏳ Заявка на доступ отправлена администратору. "
                f"Как только он её одобрит, я напишу.")
        else:
            await m.answer("⛔ Доступ к VPN закрыт.")

    @router.message(Command("vpn"))
    async def vpn(m: Message):
        user = await svc.db.get_user(m.from_user.id)
        if user and user["status"] == "active":
            await m.answer("Открыть приложение:", reply_markup=open_app_kb(url))
        else:
            await m.answer("Сначала нажми /start")

    @router.message(Command("users"))
    async def users(m: Message):
        if not svc.is_admin(m.from_user.id):
            return
        rows = await svc.db.list_users()
        if not rows:
            await m.answer("Пользователей пока нет.")
            return
        lines = [f"{STATUS_LABEL.get(r['status'], '')} {html.escape(r['full_name'] or '—')}"
                 f"{' @' + html.escape(r['username']) if r['username'] else ''} "
                 f"<code>{r['tg_id']}</code> · ключей: {r['keys_count']}" for r in rows[:50]]
        await m.answer("👥 <b>Пользователи</b>\n\n" + "\n".join(lines) +
                       "\n\nУправлять удобнее во вкладке «Админка» в приложении.",
                       reply_markup=open_app_kb(url))

    @router.callback_query(F.data.startswith("adm:"))
    async def admin_action(cb: CallbackQuery):
        if not svc.is_admin(cb.from_user.id):
            await cb.answer("Нет доступа", show_alert=True)
            return
        _, action, raw_id = cb.data.split(":")
        status = "active" if action == "approve" else "blocked"
        try:
            user = await svc.set_status(int(raw_id), status)
        except AccessDenied as e:
            await cb.answer(str(e), show_alert=True)
            return
        if not user:
            await cb.answer("Пользователь не найден", show_alert=True)
            return
        mark = "✅ Одобрено" if status == "active" else "⛔ Отклонено"
        await cb.message.edit_text(f"{cb.message.html_text}\n\n<b>{mark}</b>", reply_markup=None)
        await cb.answer(mark)

    return router
