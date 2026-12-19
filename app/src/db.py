import asyncio
import sys

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from config import settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

pool = None


async def start():
    global pool
    pool = AsyncConnectionPool(
        settings().database_url,
        kwargs={"row_factory": dict_row, "autocommit": True},
        min_size=1,
        max_size=12,
        open=False,
    )
    await pool.open(wait=True)


async def stop():
    await pool.close()


async def one(conn, statement, params=()):
    return await (await conn.execute(statement, params)).fetchone()


async def many(conn, statement, params=()):
    return await (await conn.execute(statement, params)).fetchall()
