import asyncio
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from shopbot.config import settings
from shopbot.database import init_db
from shopbot.handlers import router

async def main():
    if not settings.bot_token or settings.bot_token == 'replace_with_telegram_token': raise SystemExit('Заполните BOT_TOKEN в .env')
    await init_db()
    bot=Bot(settings.bot_token,default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp=Dispatcher(); dp.include_router(router)
    try: await dp.start_polling(bot)
    finally: await bot.session.close()

if __name__=='__main__': asyncio.run(main())
