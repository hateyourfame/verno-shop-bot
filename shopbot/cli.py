import asyncio
import sys
from shopbot.database import init_db, Session
from shopbot.services.shop import seed

async def main():
    if len(sys.argv) != 2 or sys.argv[1] != 'init':
        print('Использование: python -m shopbot.cli init'); return
    await init_db()
    async with Session() as session: await seed(session)
    print('База подготовлена. Демо-каталог добавляется только в пустую базу.')

if __name__ == '__main__': asyncio.run(main())
