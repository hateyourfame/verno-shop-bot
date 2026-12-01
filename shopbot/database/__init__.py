from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from shopbot.config import settings
from shopbot.models import Base

engine = create_async_engine(settings.database_url)
Session = async_sessionmaker(engine, expire_on_commit=False)

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
