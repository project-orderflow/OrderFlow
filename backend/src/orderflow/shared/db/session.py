import os

from sqlalchemy.ext.asyncio import (
  AsyncSession,
  async_sessionmaker,
  create_async_engine,
)
from sqlalchemy.pool import NullPool

from collections.abc import AsyncGenerator


from orderflow.shared.config import get_settings

settings = get_settings()

if os.environ.get("ORDERFLOW_TEST_MODE") == "1":
  engine = create_async_engine(
    settings.database_url,
    echo=False,
    poolclass=NullPool,
  )
else:
  engine = create_async_engine(
    settings.database_url,
    echo=False,
  )

SessionFactory = async_sessionmaker(
  bind=engine,
  class_=AsyncSession,
  expire_on_commit=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
  async with SessionFactory() as session:
    yield session
    

