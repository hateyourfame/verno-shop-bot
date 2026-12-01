from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=data) for text,data in row] for row in rows])

def menu(admin=False):
    rows=[[('🛍 Каталог','catalog'),('🛒 Корзина','cart')],[('📦 Мои заказы','orders')]]
    if admin: rows.append([('⚙️ Администрирование','admin')])
    return kb(rows)
