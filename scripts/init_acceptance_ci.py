"""Create scoped ORM tables in a disposable CI database; NOT a migration test.

Never drops databases or tables. Refuses non-CI or non-dedicated targets.
"""
import asyncio
import os

from backend.common.model import MappedBase
from backend.core.conf import settings
from backend.database.db import async_engine
from backend.utils.dynamic_import import get_all_models


def schema_tables():
    get_all_models()
    metadata = MappedBase.metadata
    names = {'mes_material', 'mes_material_category', 'mes_unit', 'mes_warehouse', 'mes_area', 'mes_location',
             'mes_bom', 'mes_bom_item', 'mes_routing', 'mes_routing_operation', 'mes_operation', 'mes_work_center',
             'erp_customer', 'erp_customer_category', 'erp_customer_contact', 'erp_customer_address',
             'erp_supplier', 'erp_supplier_category', 'erp_supplier_contact', 'erp_supplier_material',
             'erp_supplier_operation_log'}
    names |= {'mes_engineering_policy', 'mes_engineering_change', 'mes_engineering_action', 'mes_engineering_impact'}
    selected = {metadata.tables[name] for name in names}
    pending = list(selected)
    while pending:
        for fk in pending.pop().foreign_keys:
            if fk.column.table not in selected:
                selected.add(fk.column.table)
                pending.append(fk.column.table)
    return selected


async def main():
    if not (
        os.environ.get('GITHUB_ACTIONS') == 'true'
        and settings.DATABASE_SCHEMA == 'fba_acceptance_ci'
        and settings.DATABASE_TYPE == 'mysql'
        and settings.DATABASE_HOST == '127.0.0.1'
    ):
        raise SystemExit('CI_SCHEMA_INIT_REFUSED: disposable GitHub Actions MySQL only')
    selected = schema_tables()
    try:
        async with async_engine.begin() as connection:
            await connection.run_sync(lambda conn: MappedBase.metadata.create_all(conn, tables=list(selected)))
        print(f'CI_ORM_SCHEMA_OK tables={len(selected)} migration_validation=False')
    finally:
        await async_engine.dispose()


if __name__ == '__main__':
    asyncio.run(main())
