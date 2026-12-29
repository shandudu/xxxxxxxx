"""Real MySQL carton shipping + two-connection contention in an isolated schema.

Creates only a random fba_hu_acceptance_<uuid> database, then drops that exact
database in finally. Does not alter or delete configured business data.
"""
import asyncio
import importlib.util
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from starlette_context import request_cycle_context

from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.core.conf import settings
from backend.database.db import create_database_async_session, get_database_url
from backend.plugin.demo.service.demo_service import demo_service
from backend.plugin.inventory.enums import StockTransactionType
from backend.plugin.inventory.model import InventoryBalance, StockTransaction
from backend.plugin.inventory.service import inventory_service
from backend.plugin.production.model import PackagingHandlingUnit
from backend.plugin.production.schema.packaging import (
    CreateHandlingUnit, CreatePackagingSpecification, CreatePackagingTask, InspectHandlingUnit,
    ScanPackagingItem, SealHandlingUnit,
)
from backend.plugin.production.schema.production import CreateProductionReport, CreateWorkOrder
from backend.plugin.production.service import packaging_service, production_service
from backend.plugin.sales.model import HuPick, SalesOrderLine, Shipment
from backend.plugin.sales.schema.hu_shipping import CancelHuPick, CreateHuPick, HuPolicyInput, PostHuPick, ScanHuPick
from backend.plugin.sales.schema.sales import CreateSalesOrder, CreateSalesOrderLine, CreateShipment, CreateShipmentLine
from backend.plugin.sales.service import sales_service
from backend.plugin.sales.service.hu_shipping_service import hu_shipping_service as service
from backend.plugin.trace.model import MaterialLot, MaterialSerial
from backend.utils.dynamic_import import get_all_models
from backend.utils.timezone import timezone


def migration(conn):
    for filename in ('2026-09-30_01-00-00-u1h4s6p8q0r2_add_hu_picking_shipping.py',
                     '2026-09-30_02-00-00-v2p5a7l9t1m3_add_pallet_delivery.py'):
        path = Path(__file__).resolve().parents[1] / 'backend/alembic/versions' / filename
        spec = importlib.util.spec_from_file_location('hu_shipping_migration', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()  # actual cold DDL, not ORM create_all for these tables
            module.upgrade()  # matching existing-schema validation


async def seed(db, prefix='HU', order_quantities=(10, 5, 5)):
    data = await demo_service._ensure_master_data(db)
    bom, routing = await demo_service._ensure_definition(db, data)
    material, customer = data['finished'], data['customer']
    spec = await packaging_service.create_specification(db, CreatePackagingSpecification(
        spec_code=f'{prefix}-SHIP-SPEC', spec_name='Five piece cartons', material_id=material.id,
        units_per_carton=Decimal('5'), require_weight_check=False, require_quality_release=True,
    ))
    cartons, lots, serial_ids = [], [], []
    for no, quantity in enumerate((10, 5, 5)):
        order = await production_service.create_order(db, CreateWorkOrder(
            work_order_no=f'{prefix}-WO-{no}', product_material_id=material.id, bom_id=bom.id,
            routing_id=routing.id, planned_quantity=Decimal(quantity),
        ))
        await production_service.release_order(db, order.id)
        await production_service.start_order(db, order.id)
        report = await production_service.report_completion(db, CreateProductionReport(
            report_no=f'{prefix}-RPT-{no}', work_order_id=order.id, good_quantity=Decimal(quantity),
            warehouse_id=data['warehouse'].id, location_id=data['location'].id, lot_no=f'{prefix}-LOT-{no}',
        ))
        lot = await db.get(MaterialLot, report.lot_id)
        lot.quality_status = 'PASS'
        await db.flush()
        task = await packaging_service.create_task(db, CreatePackagingTask(
            production_report_id=report.id, specification_id=spec.id,
            planned_quantity=Decimal(quantity), idempotency_key=f'{prefix}-TASK-{no}',
        ))
        await packaging_service.release_task(db, task.id)
        for box in range(quantity // 5):
            hu = await packaging_service.create_handling_unit(db, task.id, CreateHandlingUnit(capacity=Decimal('5')))
            if no == 0 and box == 1:
                # Valid individual identities from this production lot; fixture
                # creation is confined to the disposable acceptance database.
                for sn in range(5):
                    serial = MaterialSerial(serial_no=f'{prefix}-SERIAL-{sn}', material_id=material.id,
                        lot_id=lot.id, source_type='WORK_ORDER', source_ref_id=order.id, quality_status='PASS')
                    db.add(serial); await db.flush(); serial_ids.append(serial.id)
                    await packaging_service.scan_item(db, hu.id, ScanPackagingItem(
                        code=serial.serial_no, idempotency_key=f'{prefix}-SCAN-SERIAL-{sn}'))
            else:
                await packaging_service.scan_item(db, hu.id, ScanPackagingItem(
                    code=lot.lot_no, quantity=Decimal('5'), idempotency_key=f'{prefix}-SCAN-{no}-{box}',
                ))
            await packaging_service.seal_handling_unit(db, hu.id, SealHandlingUnit())
            await packaging_service.inspect_handling_unit(db, hu.id, InspectHandlingUnit(
                result='PASS', idempotency_key=f'{prefix}-PASS-{no}-{box}',
            ))
            cartons.append(hu.hu_code)
        await packaging_service.release_to_stock(db, task.id)
        lots.append(lot.id)
    orders = []
    for no, quantity in enumerate(order_quantities):
        order = await sales_service.create_order(db, CreateSalesOrder(
            sales_order_no=f'{prefix}-SO-{no}', customer_id=customer.id,
            lines=[CreateSalesOrderLine(material_id=material.id, ordered_quantity=Decimal(quantity))],
        ))
        await sales_service.transition(db, order.id, 'confirm')
        orders.append((order.id, order.lines[0].id))
    await service.set_policy(db, material.id, HuPolicyInput(required=True))
    return dict(material=material.id, customer=customer.id, warehouse=data['warehouse'].id,
                location=data['location'].id, cartons=cartons, lots=lots, orders=orders, serials=serial_ids)


async def rejects(session, expected, operation):
    try:
        async with session.begin() as db:
            await operation(db)
    except errors.BaseExceptionError as exc:
        assert exc.msg == expected, (expected, exc.msg)
    else:
        raise AssertionError(f'Guard missing: {expected}')


async def validate(session):
    async with session.begin() as db:
        data = await seed(db)
    async with session.begin() as db:
        cached = await db.scalar(select(InventoryBalance).where(InventoryBalance.lot_id == data['lots'][0]))
        assert cached.quantity == 10
        async with session.begin() as writer:
            await inventory_service.post_transaction(writer, idempotency_key='HU-STALE-IN',
                transaction_type=StockTransactionType.ADJUSTMENT, material_id=data['material'],
                lot_id=data['lots'][0], warehouse_id=data['warehouse'], location_id=data['location'],
                quantity_delta=Decimal('1'))
        tx = await inventory_service.post_transaction(db, idempotency_key='HU-STALE-OUT',
            transaction_type=StockTransactionType.ADJUSTMENT, material_id=data['material'],
            lot_id=data['lots'][0], warehouse_id=data['warehouse'], location_id=data['location'],
            quantity_delta=Decimal('-1'))
        assert tx.balance_after == 10
    print('HU_CURRENT_STOCK_READ_OK stale_orm_cache_refreshed=True')
    a, b, extra, contested = data['cartons']
    order, line = data['orders'][0]
    request = CreateHuPick(sales_order_id=order, sales_order_line_id=line,
                          hu_codes=[a.lower(), f'  {b} '], idempotency_key='HU-CREATE-MAIN')
    async with session.begin() as db:
        pick = await service.create(db, request)
        assert (await service.create(db, request)).id == pick.id
        page = await service.list(db, 1, 1)
        assert page.total == 1 and len(page.items) == 1
    await rejects(session, 'HU_PICK_IDEMPOTENCY_CONFLICT', lambda db: service.create(db, request.model_copy(update={'hu_codes': [a]})))
    await rejects(session, 'HU_PICK_NOT_FULLY_VERIFIED', lambda db: service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-MAIN')))
    await rejects(session, 'HU_NOT_IN_PICK', lambda db: service.scan(db, pick.id, ScanHuPick(hu_code=extra)))
    await rejects(session, 'HU_ALREADY_ALLOCATED', lambda db: service.create(db, request.model_copy(update={'hu_codes': [a], 'idempotency_key': 'HU-DUPLICATE-BOX'})))
    await rejects(session, 'HU_PICK_QUANTITY_EXCEEDS_REMAINING', lambda db: service.create(db, request.model_copy(update={'hu_codes': [extra], 'idempotency_key': 'HU-OVER-REMAINING'})))
    await rejects(session, 'HU_POLICY_HAS_UNSHIPPED_CARTONS', lambda db: service.set_policy(db, data['material'], HuPolicyInput(required=False)))
    await rejects(session, 'HU_SHIPMENT_REQUIRED', lambda db: sales_service.create_shipment(db, CreateShipment(
        sales_order_id=order, lines=[CreateShipmentLine(sales_order_line_id=line, quantity=Decimal('1'),
        warehouse_id=data['warehouse'], location_id=data['location'], lot_id=data['lots'][0])],
    )))
    await rejects(session, 'HU_STOCK_PROTECTED', lambda db: inventory_service.post_transaction(db,
        idempotency_key='HU-NEGATIVE', transaction_type=StockTransactionType.ADJUSTMENT,
        material_id=data['material'], lot_id=data['lots'][0], warehouse_id=data['warehouse'],
        location_id=data['location'], quantity_delta=Decimal('-1')))
    async with session.begin() as db:
        first = await service.scan(db, pick.id, ScanHuPick(hu_code=a))
        retry = await service.scan(db, pick.id, ScanHuPick(hu_code=a))
        assert first.lines[0].verified_at == retry.lines[0].verified_at
        await service.scan(db, pick.id, ScanHuPick(hu_code=b))
        lot = await db.get(MaterialLot, data['lots'][0]); lot.quality_status = 'HOLD'
    await rejects(session, 'LOT_QUALITY_NOT_PASSED', lambda db: service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-MAIN')))
    async with session.begin() as db:
        lot = await db.get(MaterialLot, data['lots'][0]); lot.quality_status = 'PASS'; lot.expiry_date = timezone.now() - timedelta(days=1)
    await rejects(session, 'LOT_EXPIRED', lambda db: service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-MAIN')))
    async with session.begin() as db:
        lot = await db.get(MaterialLot, data['lots'][0]); lot.expiry_date = None
        hu = await db.scalar(select(PackagingHandlingUnit).where(PackagingHandlingUnit.hu_code == a)); hu.version += 1
    await rejects(session, 'HU_PICK_SNAPSHOT_CHANGED', lambda db: service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-MAIN')))
    async with session.begin() as db:
        hu = await db.scalar(select(PackagingHandlingUnit).where(PackagingHandlingUnit.hu_code == a)); hu.version -= 1

    original = inventory_service.post_transaction
    calls = 0
    async def fail_second(db, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise errors.ConflictError(msg='SIMULATED_SECOND_CARTON_FAILURE')
        return await original(db, **kwargs)
    inventory_service.post_transaction = fail_second
    try:
        await rejects(session, 'SIMULATED_SECOND_CARTON_FAILURE', lambda db: service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-MAIN')))
    finally:
        inventory_service.post_transaction = original
    async with session.begin() as db:
        assert await db.scalar(select(func.count()).select_from(Shipment)) == 0
        assert (await db.get(SalesOrderLine, line)).shipped_quantity == 0
        assert (await db.get(HuPick, pick.id)).status == 'OPEN'
        assert (await db.scalar(select(InventoryBalance.quantity).where(InventoryBalance.lot_id == data['lots'][0]))) == 10
        assert set((await db.scalars(select(PackagingHandlingUnit.status).where(PackagingHandlingUnit.hu_code.in_([a,b])))).all()) == {'STORED'}
        assert set((await db.scalars(select(MaterialSerial.status).where(MaterialSerial.id.in_(data['serials'])))).all()) == {'ACTIVE'}
    print('HU_ATOMIC_ROLLBACK_OK second_carton_failure=True')

    async def post_once():
        async with session.begin() as db:
            return await service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-MAIN'))
    posted = await asyncio.wait_for(asyncio.gather(post_once(), post_once()), timeout=30)
    assert posted[0].shipment_id == posted[1].shipment_id
    async with session.begin() as db:
        again = await service.post(db, pick.id, PostHuPick(idempotency_key='HU-POST-NEW-KEY'))
        assert again.shipment_id == posted[0].shipment_id
        assert await db.scalar(select(func.count()).select_from(Shipment)) == 1
        assert await db.scalar(select(func.sum(StockTransaction.quantity_delta)).where(StockTransaction.reference_type == 'SHIPMENT')) == -10
        assert (await db.get(SalesOrderLine, line)).shipped_quantity == 10
        assert len({row.shipment_line_id for row in again.lines}) == 2
        assert set((await db.scalars(select(MaterialSerial.status).where(MaterialSerial.id.in_(data['serials'])))).all()) == {'SHIPPED'}
        await sales_service.deliver_shipment(db, again.shipment_id)
        trace = await service.trace(db, a.lower())
        assert trace.hu_status == 'SHIPPED' and trace.items[0]['delivered_at'] and trace.items[0]['customer_name']
    print('HU_SHIPMENT_ONCE_OK cartons=2 quantity=10 parallel_posts=2 trace_delivered=True')

    async def claim(target, token, code):
        try:
            async with session.begin() as db:
                return await service.create(db, CreateHuPick(sales_order_id=target[0], sales_order_line_id=target[1], hu_codes=[code], idempotency_key=token))
        except errors.ConflictError as exc:
            return exc.msg
    race = await asyncio.wait_for(asyncio.gather(
        claim(data['orders'][1], 'HU-RACE-ONE', contested),
        claim(data['orders'][2], 'HU-RACE-TWO', contested)), timeout=30)
    winners = [value for value in race if not isinstance(value, str)]
    assert len(winners) == 1 and 'HU_ALREADY_ALLOCATED' in race, race
    winner = winners[0]
    async with session.begin() as db:
        await service.cancel(db, winner.id, CancelHuPick(reason='Different dispatch order'))
        replacement = await service.create(db, CreateHuPick(sales_order_id=winner.sales_order_id,
            sales_order_line_id=winner.sales_order_line_id, hu_codes=[contested], idempotency_key='HU-RACE-REPLACEMENT'))
        assert replacement.id != winner.id
        trace = await service.trace(db, contested)
        assert {item['pick_status'] for item in trace.items} == {'OPEN', 'CANCELLED'}
    print('HU_TWO_CONNECTION_CLAIM_OK one_winner=True cancellation_preserves_history=True')


async def main():
    if settings.DATABASE_TYPE != 'mysql':
        raise SystemExit('HU_ACCEPTANCE_REQUIRES_MYSQL')
    schema = 'fba_hu_acceptance_' + uuid4().hex
    if not re.fullmatch(r'fba_hu_acceptance_[0-9a-f]{32}', schema) or schema == settings.DATABASE_SCHEMA:
        raise SystemExit('HU_ACCEPTANCE_UNSAFE_SCHEMA')
    admin = create_async_engine(get_database_url(with_database=False), isolation_level='AUTOCOMMIT')
    engine = create_async_engine(get_database_url().set(database=schema))
    created = False
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE `{schema}` CHARACTER SET utf8mb4'))
            created = True
        get_all_models()
        new_tables = {'erp_hu_shipping_policy','erp_hu_pick','erp_hu_pick_line','mes_packaging_pallet_operation'}
        async with engine.begin() as conn:
            await conn.run_sync(lambda sync: MappedBase.metadata.create_all(sync, tables=[table for name, table in MappedBase.metadata.tables.items() if name not in new_tables]))
            await conn.run_sync(migration)
        print('HU_COLD_MIGRATION_OK existing_schema_check=True')
        with request_cycle_context({'user_id': None}):
            session = create_database_async_session(engine)
            await validate(session)
            from validate_pallet_delivery_mysql import validate_pallet
            await validate_pallet(session)
        print('HU_SHIPPING_MYSQL_OK business_data_untouched=True')
    finally:
        await engine.dispose()
        if created:
            async with admin.connect() as conn:
                # Only the exact disposable schema generated by this invocation.
                await conn.execute(text(f'DROP DATABASE `{schema}`'))
            print('HU_DISPOSABLE_SCHEMA_REMOVED')
        await admin.dispose()


if __name__ == '__main__':
    asyncio.run(main())
