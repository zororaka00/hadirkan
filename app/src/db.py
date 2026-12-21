import asyncio
import sys

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from config import settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

pool = None
ready = False


async def start():
    global pool, ready
    ready = False
    pool = AsyncConnectionPool(
        settings().database_url,
        kwargs={"row_factory": dict_row, "autocommit": True},
        min_size=1,
        max_size=12,
        open=False,
    )
    await pool.open(wait=True)
    await check_schema()


async def check_schema():
    # A new installation can apply migrations while the app is running.
    global ready
    import psycopg

    from services.setup_service import MIGRATIONS

    try:
        async with pool.connection(timeout=3) as conn:
            rows = await many(conn, "SELECT version FROM schema_migrations ORDER BY version")
            ready = [r["version"] for r in rows] == MIGRATIONS
    except psycopg.errors.UndefinedTable:
        ready = False
    return ready


async def stop():
    await pool.close()


async def one(conn, statement, params=()):
    return await (await conn.execute(statement, params)).fetchone()


async def many(conn, statement, params=()):
    return await (await conn.execute(statement, params)).fetchall()
