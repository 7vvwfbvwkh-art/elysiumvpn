from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo


def open_app_kb(url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🌐 Открыть VPN", web_app=WebAppInfo(url=url)),
    ]])


def admin_request_kb(tg_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Одобрить", callback_data=f"adm:approve:{tg_id}"),
        InlineKeyboardButton(text="⛔ Отклонить", callback_data=f"adm:block:{tg_id}"),
    ]])
