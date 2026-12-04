"""Тексты бота в стиле Elysium Premium."""
import html
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.getenv("TZ_NAME", "Europe/Moscow"))
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]

HEADER = "<b>E L Y S I U M</b>   ✦   <b>P R E M I U M</b>\n<i>楽園 · 金継ぎ</i>"
LINE = "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄"


def esc(s: str | None) -> str:
    return html.escape(s or "")


def plural_days(n: int) -> str:
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        w = "день"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = "дня"
    else:
        w = "дней"
    return f"{n} {w}"


def fmt_date(ts: int) -> str:
    d = datetime.fromtimestamp(ts, TZ)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def days_left(ts: int) -> int:
    return max(0, int((ts - time.time() + 86399) // 86400))


def plan_title(days: int) -> str:
    return {0: "навсегда", 30: "30 дней", 365: "1 год"}.get(days, plural_days(days))


def premium_block(user: dict) -> str:
    exp = user.get("expires_at")
    if user.get("status") == "expired":
        return (f"<blockquote>Статус: <b>Premium закончился</b>\n"
                f"Действовал до: {fmt_date(exp) if exp else '—'}</blockquote>")
    if exp is None:
        return "<blockquote>Статус: <b>Premium ✦ бессрочно</b></blockquote>"
    return (f"<blockquote>Статус: <b>Premium ✦ активен</b>\n"
            f"Действует до: <b>{fmt_date(exp)}</b>\n"
            f"Осталось: {plural_days(days_left(exp))}</blockquote>")


# ---------- приветствия ----------
def welcome_active(name: str, user: dict) -> str:
    return (f"{HEADER}\n\n"
            f"Добро пожаловать, <b>{esc(name)}</b>.\n"
            f"{premium_block(user)}\n"
            f"Нажмите «Открыть Elysium»: там страны, ваш ключ, QR-код и инструкция.")


def welcome_pending(name: str, club: bool = False) -> str:
    return (f"{HEADER}\n\n"
            f"Здравствуйте, <b>{esc(name)}</b>.\n"
            f"<blockquote>Elysium — закрытый клуб. Ваша заявка на Premium-доступ "
            f"передана администратору.</blockquote>\n"
            f"Как только её одобрят, я пришлю приглашение."
            + ("\n\n<i>Участникам клуба Elysium с Premium+ доступ открывается автоматически.</i>" if club else ""))


def welcome_expired(name: str, user: dict, can_buy: bool) -> str:
    tail = ("Продлите Premium кнопкой ниже: доступ вернётся сразу после оплаты."
            if can_buy else "Чтобы продлить Premium, напишите администратору.")
    return f"{HEADER}\n\n<b>{esc(name)}</b>, ваш Premium закончился.\n{premium_block(user)}\n{tail}"


def club_granted(user: dict) -> str:
    return (f"{HEADER}\n\n✦ <b>Elysium VPN входит в ваш Premium+</b>\n"
            f"{premium_block(user)}\n"
            f"Доступ продлевается вместе с подпиской в клубе. Выберите страну и подключайтесь.")


def club_expired() -> str:
    return (f"{HEADER}\n\n<b>Premium+ в клубе закончился</b> — ключи приостановлены.\n"
            f"Продлите Premium+ в клубе Elysium, и VPN включится сам.")


def welcome_blocked() -> str:
    return f"{HEADER}\n\n<blockquote>Доступ к Elysium закрыт администратором.</blockquote>"


# ---------- уведомления ----------
def granted(user: dict, days: int) -> str:
    what = "бессрочный Premium" if user.get("expires_at") is None else f"Premium на {plan_title(days)}"
    return (f"{HEADER}\n\n✦ <b>Вам открыт {what}</b>\n"
            f"{premium_block(user)}\n"
            f"Выберите страну и подключайтесь.")


def reminder(user: dict, can_buy: bool) -> str:
    exp = user["expires_at"]
    tail = "Продлите заранее, чтобы VPN не отключился." if can_buy else "Чтобы продлить, напишите администратору."
    return (f"{HEADER}\n\n⏳ Premium закончится через <b>{plural_days(days_left(exp))}</b> "
            f"({fmt_date(exp)}).\n{tail}")


def expired_notice(can_buy: bool) -> str:
    tail = "Продлите Premium, и доступ вернётся сразу." if can_buy else "Чтобы продлить, напишите администратору."
    return f"{HEADER}\n\n<b>Premium закончился</b>: ключи на всех серверах приостановлены.\n{tail}"


def blocked_notice() -> str:
    return f"{HEADER}\n\n<blockquote>Доступ к Elysium отключён администратором.</blockquote>"


def admin_new_request(user: dict) -> str:
    uname = f" · @{esc(user['username'])}" if user.get("username") else ""
    return (f"✦ <b>Новая заявка в Elysium</b>\n{LINE}\n"
            f"<b>{esc(user['full_name'] or 'Без имени')}</b>{uname}\n"
            f"ID: <code>{user['tg_id']}</code>\n\n"
            f"На какой срок открыть Premium?")


def premium_status(user: dict, can_buy: bool, month: int, year: int) -> str:
    text = f"{HEADER}\n\n{premium_block(user)}"
    if can_buy:
        prices = []
        if month:
            prices.append(f"• 30 дней — <b>{month} ⭐</b>")
        if year:
            prices.append(f"• 1 год — <b>{year} ⭐</b>")
        text += "\n<b>Продление</b>\n" + "\n".join(prices)
    return text


# ---------- приглашения ----------
def invite_created(link: str, days: int, valid_text: str) -> str:
    return (f"{HEADER}\n\n✦ <b>Приглашение на {plan_title(days)}</b>\n"
            f"<blockquote>{esc(link)}</blockquote>\n"
            f"Отправьте ссылку человеку. Ссылка одноразовая и работает до {valid_text}.\n"
            f"Как только он нажмёт «Start», доступ откроется сам, без вашего подтверждения.")


def invite_welcome(name: str, user: dict) -> str:
    return (f"{HEADER}\n\n"
            f"<b>{esc(name)}</b>, вас пригласили в Elysium.\n"
            f"{premium_block(user)}\n"
            f"Откройте приложение, выберите страну и подключайтесь.")


INVITE_ERRORS = {
    "used": "Это приглашение уже использовано. Попросите у администратора новое.",
    "expired": "Срок действия приглашения истёк. Попросите у администратора новое.",
    "invalid": "Приглашение не найдено. Проверьте ссылку.",
}
