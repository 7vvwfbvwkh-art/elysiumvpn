from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo


def open_app_kb(url: str, extra: list[list[InlineKeyboardButton]] | None = None) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="✦ Открыть Elysium", web_app=WebAppInfo(url=url))]]
    return InlineKeyboardMarkup(inline_keyboard=rows + (extra or []))


def buy_rows(month: int, year: int) -> list[list[InlineKeyboardButton]]:
    row = []
    if month:
        row.append(InlineKeyboardButton(text=f"⭐ 30 дней · {month}", callback_data="buy:30"))
    if year:
        row.append(InlineKeyboardButton(text=f"⭐ 1 год · {year}", callback_data="buy:365"))
    return [row] if row else []


def buy_kb(month: int, year: int) -> InlineKeyboardMarkup | None:
    rows = buy_rows(month, year)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def club_kb(club_bot: str) -> InlineKeyboardMarkup | None:
    if not club_bot:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✦ Premium+ в клубе Elysium", url=f"https://t.me/{club_bot}"),
    ]])


def admin_request_kb(tg_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✦ 30 дней", callback_data=f"adm:grant:{tg_id}:30"),
         InlineKeyboardButton(text="✦ 1 год", callback_data=f"adm:grant:{tg_id}:365"),
         InlineKeyboardButton(text="✦ Навсегда", callback_data=f"adm:grant:{tg_id}:0")],
        [InlineKeyboardButton(text="Отклонить", callback_data=f"adm:block:{tg_id}:0")],
    ])


def invite_kb(link: str) -> InlineKeyboardMarkup:
    from urllib.parse import quote
    text = quote("Приглашаю тебя в Elysium VPN ✦ доступ на месяц")
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✦ Отправить приглашение",
                             url=f"https://t.me/share/url?url={quote(link, safe='')}&text={text}"),
    ]])
