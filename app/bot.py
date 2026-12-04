import html
import logging
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, Message, PreCheckoutQuery

from . import texts
from .core import AccessDenied, VPNService
from .keyboards import buy_kb, buy_rows, club_kb, invite_kb, open_app_kb

log = logging.getLogger(__name__)
WELCOME_IMG = Path(__file__).parent / "assets" / "welcome.jpg"
STATUS_LABEL = {"pending": "⏳", "active": "✦", "expired": "⌛", "blocked": "⛔"}


def build_router(svc: VPNService) -> Router:
    router = Router()
    url = svc.settings.webapp_url
    st = svc.settings
    welcome_file_id: dict[str, str] = {}   # кэш загруженной картинки

    async def send_card(m: Message, text: str, markup=None):
        """Картинка Elysium + подпись. Если картинки нет — просто текст."""
        if WELCOME_IMG.exists():
            photo = welcome_file_id.get("id") or FSInputFile(WELCOME_IMG)
            try:
                sent = await m.answer_photo(photo, caption=text, reply_markup=markup)
                if sent.photo:
                    welcome_file_id["id"] = sent.photo[-1].file_id
                return
            except Exception as e:  # noqa: BLE001
                log.warning("Не удалось отправить картинку: %s", e)
        await m.answer(text, reply_markup=markup)

    @router.message(CommandStart())
    async def start(m: Message, command: CommandObject):
        u = m.from_user
        arg = (command.args or "").strip()
        if arg.startswith("inv_"):
            result, user = await svc.use_invite(arg[4:], u.id, u.username, u.full_name)
            if result == "ok":
                await send_card(m, texts.invite_welcome(u.first_name or "друг", user), open_app_kb(url))
                return
            if result in texts.INVITE_ERRORS:
                await m.answer(texts.INVITE_ERRORS[result])
        user = await svc.register(u.id, u.username, u.full_name)
        name = u.first_name or "друг"
        if user["status"] == "active":
            await send_card(m, texts.welcome_active(name, user), open_app_kb(url))
        elif user["status"] == "pending":
            await send_card(m, texts.welcome_pending(name, svc.club_on),
                            club_kb(st.club_bot) if svc.club_on else None)
        elif user["status"] == "expired" and user.get("source") == "club":
            await send_card(m, texts.club_expired(), club_kb(st.club_bot))
        elif user["status"] == "expired":
            await send_card(m, texts.welcome_expired(name, user, svc.can_buy),
                            buy_kb(st.stars_month, st.stars_year))
        else:
            await send_card(m, texts.welcome_blocked())

    @router.message(Command("vpn"))
    async def vpn(m: Message):
        user = await svc.db.get_user(m.from_user.id)
        if user and user["status"] == "active":
            await m.answer(f"{texts.HEADER}\n\nВаш Elysium:", reply_markup=open_app_kb(url))
        else:
            await m.answer("Сначала нажмите /start")

    @router.message(Command("premium"))
    async def premium(m: Message):
        user = await svc.db.get_user(m.from_user.id)
        if not user or user["status"] in ("pending", "blocked"):
            await m.answer("Сначала нажмите /start")
            return
        user = await svc.check_expiry(user)
        rows = buy_rows(st.stars_month, st.stars_year) if svc.can_buy and not svc.is_admin(user["tg_id"]) else []
        markup = open_app_kb(url, rows) if user["status"] == "active" else (buy_kb(st.stars_month, st.stars_year))
        await m.answer(texts.premium_status(user, bool(rows), st.stars_month, st.stars_year), reply_markup=markup)

    @router.message(Command("users"))
    async def users(m: Message):
        if not svc.is_admin(m.from_user.id):
            return
        rows = await svc.db.list_users()
        if not rows:
            await m.answer("Пользователей пока нет.")
            return
        lines = []
        for r in rows[:50]:
            exp = ("∞" if r["expires_at"] is None else f"до {texts.fmt_date(r['expires_at'])}") \
                if r["status"] in ("active", "expired") else ""
            lines.append(f"{STATUS_LABEL.get(r['status'], '')} {html.escape(r['full_name'] or '—')}"
                         f"{' @' + html.escape(r['username']) if r['username'] else ''} · {exp}")
        await m.answer("✦ <b>Участники Elysium</b>\n" + texts.LINE + "\n" + "\n".join(lines) +
                       "\n\nСроки удобнее менять во вкладке «Админка».", reply_markup=open_app_kb(url))

    @router.message(Command("invite"))
    async def invite(m: Message, command: CommandObject):
        if not svc.is_admin(m.from_user.id):
            return
        arg = (command.args or "").strip()
        days = int(arg) if arg.isdigit() and 0 < int(arg) <= 3650 else 30
        inv = await svc.create_invite(m.from_user.id, days)
        await m.answer(texts.invite_created(inv["link"], days, inv["valid_text"]),
                       reply_markup=invite_kb(inv["link"]), disable_web_page_preview=True)

    # ---------- админ: заявки ----------
    @router.callback_query(F.data.startswith("adm:"))
    async def admin_action(cb: CallbackQuery):
        if not svc.is_admin(cb.from_user.id):
            await cb.answer("Нет доступа", show_alert=True)
            return
        parts = cb.data.split(":")
        action, uid = parts[1], int(parts[2])
        days = int(parts[3]) if len(parts) > 3 else st.default_days
        try:
            if action in ("grant", "approve"):
                user = await svc.grant(uid, days)
                mark = f"✦ Открыт Premium: {texts.plan_title(days)}"
            else:
                user = await svc.block(uid)
                mark = "Отклонено"
        except AccessDenied as e:
            await cb.answer(str(e), show_alert=True)
            return
        if not user:
            await cb.answer("Пользователь не найден", show_alert=True)
            return
        await cb.message.edit_text(f"{cb.message.html_text}\n\n<b>{mark}</b>", reply_markup=None)
        await cb.answer(mark)

    # ---------- оплата Telegram Stars ----------
    @router.callback_query(F.data.startswith("buy:"))
    async def buy(cb: CallbackQuery):
        days = int(cb.data.split(":")[1])
        user = await svc.db.get_user(cb.from_user.id)
        if not svc.can_buy or not user or user["status"] in ("pending", "blocked") or not svc.plan_price(days):
            await cb.answer("Оплата сейчас недоступна", show_alert=True)
            return
        await svc.send_invoice(cb.from_user.id, days)
        await cb.answer()

    @router.pre_checkout_query()
    async def pre_checkout(q: PreCheckoutQuery):
        ok = svc.check_payload(q.invoice_payload, q.from_user.id) is not None and q.currency == "XTR"
        await q.answer(ok=ok, error_message=None if ok else "Счёт устарел, откройте оплату заново")

    @router.message(F.successful_payment)
    async def paid(m: Message):
        p = m.successful_payment
        days = svc.check_payload(p.invoice_payload, m.from_user.id)
        if days is None:
            log.error("Странный платёж от %s: %s", m.from_user.id, p.invoice_payload)
            return
        log.info("Оплата Stars: %s, %s дней, %s ⭐, id=%s", m.from_user.id, days,
                 p.total_amount, p.telegram_payment_charge_id)
        await svc.grant(m.from_user.id, days)

    return router
