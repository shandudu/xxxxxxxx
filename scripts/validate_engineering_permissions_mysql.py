"""Validate the manual ECO menu SQL only in generated disposable MySQL schemas."""

import asyncio
import re
from pathlib import Path
from uuid import uuid4

import asyncmy
from asyncmy.constants import CLIENT
from sqlalchemy import MetaData, func, insert, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from backend.app.admin.model.menu import Menu
from backend.core.conf import settings
from backend.database.db import get_database_url
from backend.utils.timezone import timezone


async def execute_sql(connection, source):
    final = None
    async with connection.cursor() as cursor:
        await cursor.execute(source)
        while True:
            if cursor.description:
                rows = await cursor.fetchall()
                if cursor.description[0][0] == 'result':
                    final = rows[0]
            if not await cursor.nextset():
                break
    return final


async def check(auto_id):
    schema = 'fba_eco_menu_acceptance_' + uuid4().hex
    if not re.fullmatch(r'fba_eco_menu_acceptance_[0-9a-f]{32}', schema) or schema == settings.DATABASE_SCHEMA:
        raise SystemExit('ECO_MENU_UNSAFE_SCHEMA')
    admin = create_async_engine(get_database_url(with_database=False), isolation_level='AUTOCOMMIT')
    engine = create_async_engine(get_database_url().set(database=schema))
    created, connection = False, None
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE `{schema}` CHARACTER SET utf8mb4'))
            created = True
        table = Menu.__table__.to_metadata(MetaData())
        table.c.id.autoincrement = auto_id
        parent = dict(title='production.menu', name='MesProduction', path='/mes/production',
            component='/plugins/production/views/index', perms='mes:production:view', type=1)
        async with engine.begin() as conn:
            await conn.run_sync(lambda sync: table.create(sync))
            await conn.execute(insert(table).values(id=1, created_time=timezone.now(), **parent))
        connection = await asyncmy.connect(host=settings.DATABASE_HOST, port=settings.DATABASE_PORT,
            user=settings.DATABASE_USER, password=settings.DATABASE_PASSWORD, db=schema,
            charset='utf8mb4', client_flag=CLIENT.MULTI_STATEMENTS)
        sql = (Path(__file__).resolve().parents[1] / 'docs/sql/engineering_change_permissions.sql').read_text(encoding='utf-8')
        for expected in (7, 0):
            final = await execute_sql(connection, sql)
            assert final and final[:3] == ('COMMITTED', expected, 7), final
        async with engine.begin() as conn:
            assert await conn.scalar(select(func.count()).select_from(table)) == 8
            await conn.execute(insert(table).values(id=100, created_time=timezone.now(), **parent))
        try:
            await execute_sql(connection, sql)
        except asyncmy.errors.OperationalError as exc:
            assert exc.args[0] == 3141, exc.args
            await connection.rollback()
        else:
            raise AssertionError('Duplicate production parent was not rejected')
        async with engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(table)) == 9
        print(f'ECO_MENU_SQL_OK auto_id={auto_id} insert=7 replay_insert=0 duplicate_parent_rejected=True')
    finally:
        if connection is not None:
            await connection.ensure_closed()
        await engine.dispose()
        if created:
            async with admin.connect() as conn:
                await conn.execute(text(f'DROP DATABASE `{schema}`'))
            print('ECO_MENU_EXACT_TEMP_SCHEMA_REMOVED')
        await admin.dispose()


async def main():
    if settings.DATABASE_TYPE != 'mysql':
        raise SystemExit('ECO_MENU_ACCEPTANCE_REQUIRES_MYSQL')
    await check(True)
    await check(False)


if __name__ == '__main__':
    asyncio.run(main())
