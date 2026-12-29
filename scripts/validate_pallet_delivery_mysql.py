"""Pallet scenarios executed inside validate_hu_shipping_mysql's disposable schema."""
import asyncio
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select

from backend.common.exception import errors
from backend.plugin.inventory.enums import StockTransactionType
from backend.plugin.inventory.model import InventoryBalance, StockTransaction
from backend.plugin.inventory.service import inventory_service
from backend.plugin.inventory.service.hu_stock_guard import HuStockGuard
from backend.plugin.production.model import PackagingHandlingUnit, PackagingPalletOperation, PackagingSpecification, PackagingTask
from backend.plugin.production.schema.packaging import CreateHandlingUnit
from backend.plugin.production.service import packaging_service
from backend.plugin.sales.model import HuPick, SalesOrderLine, Shipment
from backend.plugin.sales.schema.hu_shipping import CancelHuPick, CreateHuPick, PostHuPick, ScanHuPick
from backend.plugin.sales.schema.pallet import GroupPallet, UngroupPallet
from backend.plugin.sales.service import sales_service
from backend.plugin.sales.service.hu_shipping_service import hu_shipping_service as shipping
from backend.plugin.sales.service.pallet_service import pallet_service as pallets
from backend.plugin.trace.model import MaterialLot, MaterialSerial
from backend.utils.timezone import timezone
from validate_hu_shipping_mysql import rejects, seed


async def validate_pallet(session):
    async with session.begin() as db:
        data = await seed(db, prefix='PALLET', order_quantities=(10, 10, 10))
        a, b, extra, _ = data['cartons']
        box = await db.scalar(select(PackagingHandlingUnit).where(PackagingHandlingUnit.hu_code == a))
        task_id = box.task_id
        task = await db.get(PackagingTask, task_id)
        spec_id = task.specification_id
        original_packed = task.packed_quantity
    group = GroupPallet(hu_codes=[a, b], pallet_code='PALLET-MAIN', idempotency_key='PALLET-GROUP-MAIN')
    await rejects(session, 'PALLET_SOURCE_MISMATCH', lambda db: pallets.group(db,
        group.model_copy(update={'hu_codes': [a, extra]})))
    await rejects(session, 'PALLET_USE_GROUPING_API', lambda db: packaging_service.create_handling_unit(db,
        task_id, CreateHandlingUnit(hu_type='PALLET')))
    await rejects(session, 'PALLET_USE_GROUPING_API', lambda db: packaging_service.create_handling_unit(db,
        task_id, CreateHandlingUnit(parent_hu_id=1)))
    async with session.begin() as db:
        (await db.get(PackagingSpecification, spec_id)).cartons_per_pallet = 1
    await rejects(session, 'PALLET_CAPACITY_EXCEEDED', lambda db: pallets.group(db, group))
    async with session.begin() as db:
        (await db.get(PackagingSpecification, spec_id)).cartons_per_pallet = 2

    async def group_once(request):
        try:
            async with session.begin() as db:
                return await pallets.group(db, request)
        except errors.ConflictError as exc:
            return exc.msg
    race = await asyncio.wait_for(asyncio.gather(group_once(group), group_once(group.model_copy(update={
        'pallet_code': 'PALLET-RIVAL', 'idempotency_key': 'PALLET-GROUP-RIVAL'}))), timeout=30)
    winners = [item for item in race if not isinstance(item, str)]
    assert len(winners) == 1 and 'HU_NOT_SHIPPABLE' in race, race
    first = winners[0]
    original_request = group if first.hu_code == 'PALLET-MAIN' else group.model_copy(update={
        'pallet_code': 'PALLET-RIVAL', 'idempotency_key': 'PALLET-GROUP-RIVAL'})
    async with session.begin() as db:
        replay = await pallets.group(db, original_request)
        assert replay.id == first.id and len(replay.members) == 2
        assert replay.quantity == 10 and len(replay.history) == 1
        assert (await db.get(PackagingTask, task_id)).packed_quantity == original_packed
        positions = await HuStockGuard.positions(db, data['material'])
        assert positions[(data['lots'][0], data['warehouse'], data['location'])] == 10
        assert (await pallets.list(db, 1, 1)).total == 1
        assert (await pallets.get(db, first.hu_code.lower())).id == first.id
    await rejects(session, 'PALLET_IDEMPOTENCY_CONFLICT', lambda db: pallets.group(db,
        original_request.model_copy(update={'pallet_code': 'DIFFERENT-CODE'})))
    print('PALLET_GROUP_RACE_OK one_winner=True aggregate_not_counted_as_stock=True')

    order, line = data['orders'][0]
    request = CreateHuPick(sales_order_id=order, sales_order_line_id=line, hu_codes=[first.hu_code],
        idempotency_key='PALLET-FIRST-PICK')
    await rejects(session, 'PALLET_CHILD_REQUIRES_FULL_PALLET', lambda db: shipping.create(db,
        request.model_copy(update={'hu_codes': [a]})))
    await rejects(session, 'DUPLICATE_HU_CODE', lambda db: shipping.create(db,
        request.model_copy(update={'hu_codes': [first.hu_code, a]})))
    async with session.begin() as db:
        pick = await shipping.create(db, request)
        assert len(pick.lines) == 2 and {row.pallet_id for row in pick.lines} == {first.id}
        assert pick.source_codes == [first.hu_code]
    ungroup = UngroupPallet(expected_version=first.version, reason='Change dispatch grouping',
        idempotency_key='PALLET-UNGROUP-FIRST')
    await rejects(session, 'HU_ALREADY_ALLOCATED', lambda db: pallets.ungroup(db, first.id, ungroup))
    async with session.begin() as db:
        await shipping.cancel(db, pick.id, CancelHuPick(reason='Change dispatch grouping'))
        detached = await pallets.ungroup(db, first.id, ungroup)
        assert detached.status == 'VOIDED' and not detached.members and len(detached.history) == 2
        assert sum(Decimal(member['quantity']) for member in detached.history[0].members) == 10
        assert (await pallets.ungroup(db, first.id, ungroup)).id == first.id
        assert (await pallets.group(db, original_request)).status == 'VOIDED'
        assert (await shipping.create(db, request)).status == 'CANCELLED'
        trace = await shipping.trace(db, first.hu_code)
        assert len(trace.items) == 2 and {item['hu_code'] for item in trace.items} == {a, b}
        assert {item['pallet_code'] for item in trace.items} == {first.hu_code}
    await rejects(session, 'PALLET_CODE_OCCUPIED', lambda db: pallets.group(db,
        original_request.model_copy(update={'idempotency_key': 'PALLET-CODE-REUSE'})))
    async with session.begin() as db:
        pallet = await pallets.group(db, group.model_copy(update={
            'pallet_code': 'PALLET-FINAL', 'idempotency_key': 'PALLET-GROUP-FINAL'}))
    print('PALLET_CANCEL_UNGROUP_HISTORY_OK replay_does_not_regroup=True old_pick_retains_pallet=True')

    async with session.begin() as db:
        competing = await pallets.group(db, GroupPallet(hu_codes=[extra], pallet_code='PALLET-UNGROUP-RACE',
            idempotency_key='PALLET-GROUP-UNGROUP-RACE'))
    async def ungroup_competing():
        try:
            async with session.begin() as db:
                return await pallets.ungroup(db, competing.id, UngroupPallet(expected_version=competing.version,
                    reason='Concurrent ungroup request', idempotency_key='PALLET-UNGROUP-RACE-KEY'))
        except errors.ConflictError as exc:
            return exc.msg
    async def claim_competing():
        try:
            async with session.begin() as db:
                return await shipping.create(db, request.model_copy(update={
                    'hu_codes': [competing.hu_code], 'idempotency_key': 'PALLET-CLAIM-UNGROUP-RACE'}))
        except errors.ConflictError as exc:
            return exc.msg
    race = await asyncio.wait_for(asyncio.gather(ungroup_competing(), claim_competing()), timeout=30)
    assert sum(not isinstance(value, str) for value in race) == 1, race
    async with session.begin() as db:
        if isinstance(race[0], str):
            assert race[0] == 'HU_ALREADY_ALLOCATED' and race[1].status == 'OPEN'
            current = await pallets.get(db, competing.hu_code)
            assert len(current.members) == 1 and current.status == 'STORED'
            await shipping.cancel(db, race[1].id, CancelHuPick(reason='Race fixture cleanup'))
            await pallets.ungroup(db, competing.id, UngroupPallet(expected_version=current.version,
                reason='Race fixture cleanup', idempotency_key='PALLET-UNGROUP-RACE-CLEAN'))
        else:
            assert race[0].status == 'VOIDED' and race[1] == 'PALLET_MEMBERSHIP_CHANGED'
        detached_box = await db.scalar(select(PackagingHandlingUnit).where(PackagingHandlingUnit.hu_code == extra))
        assert detached_box.parent_hu_id is None and detached_box.status == 'STORED'
    print('PALLET_UNGROUP_ALLOCATION_RACE_OK one_winner=True no_partial_membership=True')

    async def claim(target, token):
        try:
            async with session.begin() as db:
                return await shipping.create(db, request.model_copy(update={
                    'sales_order_id': target[0], 'sales_order_line_id': target[1],
                    'hu_codes': [pallet.hu_code], 'idempotency_key': token}))
        except errors.ConflictError as exc:
            return exc.msg
    race = await asyncio.wait_for(asyncio.gather(
        claim(data['orders'][1], 'PALLET-CLAIM-ONE'), claim(data['orders'][2], 'PALLET-CLAIM-TWO')), timeout=30)
    winners = [item for item in race if not isinstance(item, str)]
    assert len(winners) == 1 and 'HU_ALREADY_ALLOCATED' in race, race
    pick = winners[0]
    async with session.begin() as db:
        (await db.get(MaterialSerial, data['serials'][0])).quality_status = 'HOLD'
    await rejects(session, 'HU_SERIAL_NOT_SHIPPABLE', lambda db: shipping.scan(db, pick.id, ScanHuPick(hu_code=pallet.hu_code)))
    async with session.begin() as db:
        current = await shipping.get(db, pick.id)
        assert all(row.verified_at is None for row in current.lines)
        (await db.get(MaterialSerial, data['serials'][0])).quality_status = 'PASS'
        (await db.get(MaterialLot, data['lots'][0])).expiry_date = timezone.now() - timedelta(days=1)
    await rejects(session, 'LOT_EXPIRED', lambda db: shipping.scan(db, pick.id, ScanHuPick(hu_code=pallet.hu_code)))
    async with session.begin() as db:
        (await db.get(MaterialLot, data['lots'][0])).expiry_date = None
        await db.flush()
        partial = await shipping.scan(db, pick.id, ScanHuPick(hu_code=a))
        assert sum(row.verified_at is not None for row in partial.lines) == 1
        verified = await shipping.scan(db, pick.id, ScanHuPick(hu_code=pallet.hu_code))
        retry = await shipping.scan(db, pick.id, ScanHuPick(hu_code=pallet.hu_code))
        assert all(row.verified_at for row in verified.lines)
        assert [row.verified_at for row in verified.lines] == [row.verified_at for row in retry.lines]
        parent = await db.get(PackagingHandlingUnit, pallet.id); parent.version += 1
    post = PostHuPick(idempotency_key='PALLET-POST-FINAL')
    await rejects(session, 'HU_PICK_SNAPSHOT_CHANGED', lambda db: shipping.post(db, pick.id, post))
    async with session.begin() as db:
        (await db.get(PackagingHandlingUnit, pallet.id)).version -= 1
        shipments_before = await db.scalar(select(func.count()).select_from(Shipment))
        ledger_before = await db.scalar(select(func.count()).select_from(StockTransaction))
    await rejects(session, 'HU_STOCK_PROTECTED', lambda db: inventory_service.post_transaction(db,
        idempotency_key='PALLET-STOCK-FLOOR', transaction_type=StockTransactionType.ADJUSTMENT,
        material_id=data['material'], lot_id=data['lots'][0], warehouse_id=data['warehouse'],
        location_id=data['location'], quantity_delta=Decimal('-1')))

    original = inventory_service.post_transaction
    calls = 0
    async def fail_second(db, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise errors.ConflictError(msg='SIMULATED_PALLET_SECOND_BOX_FAILURE')
        return await original(db, **kwargs)
    inventory_service.post_transaction = fail_second
    try:
        await rejects(session, 'SIMULATED_PALLET_SECOND_BOX_FAILURE', lambda db: shipping.post(db, pick.id, post))
    finally:
        inventory_service.post_transaction = original
    async with session.begin() as db:
        assert await db.scalar(select(func.count()).select_from(Shipment)) == shipments_before
        assert await db.scalar(select(func.count()).select_from(StockTransaction)) == ledger_before
        assert (await db.get(HuPick, pick.id)).status == 'OPEN'
        assert (await db.get(SalesOrderLine, pick.sales_order_line_id)).shipped_quantity == 0
        parent = await db.get(PackagingHandlingUnit, pallet.id)
        assert parent.status == 'STORED' and parent.version == pallet.version
        children = (await db.scalars(select(PackagingHandlingUnit).where(PackagingHandlingUnit.parent_hu_id == pallet.id))).all()
        assert len(children) == 2 and all(child.status == 'STORED' for child in children)
        assert set((await db.scalars(select(MaterialSerial.status).where(MaterialSerial.id.in_(data['serials'])))).all()) == {'ACTIVE'}
        assert await db.scalar(select(InventoryBalance.quantity).where(InventoryBalance.lot_id == data['lots'][0])) == 10
    print('PALLET_ATOMIC_ROLLBACK_OK parent_children_serials_stock_order_restored=True')

    async def post_once():
        async with session.begin() as db:
            return await shipping.post(db, pick.id, post)
    posted = await asyncio.wait_for(asyncio.gather(post_once(), post_once()), timeout=30)
    assert posted[0].shipment_id == posted[1].shipment_id
    async with session.begin() as db:
        assert await db.scalar(select(func.count()).select_from(Shipment)) == shipments_before + 1
        assert (await db.get(PackagingHandlingUnit, pallet.id)).status == 'SHIPPED'
        assert await db.scalar(select(func.sum(StockTransaction.quantity_delta)).where(
            StockTransaction.lot_id == data['lots'][0], StockTransaction.reference_type == 'SHIPMENT')) == -10
        assert await db.scalar(select(func.count()).select_from(StockTransaction).where(
            StockTransaction.lot_id == data['lots'][0], StockTransaction.reference_type == 'SHIPMENT')) == 2
        assert set((await db.scalars(select(MaterialSerial.status).where(MaterialSerial.id.in_(data['serials'])))).all()) == {'SHIPPED'}
        await sales_service.deliver_shipment(db, posted[0].shipment_id)
        parent_trace = await shipping.trace(db, pallet.hu_code)
        assert len(parent_trace.items) == 2 and all(item['delivered_at'] and item['customer_name'] for item in parent_trace.items)
        child_trace = await shipping.trace(db, a)
        assert {item['pallet_code'] for item in child_trace.items} == {first.hu_code, pallet.hu_code}
        assert await db.scalar(select(func.count()).select_from(PackagingPalletOperation)) == 5
    print('PALLET_DELIVERY_MYSQL_OK group_race=True order_race=True full_expansion=True no_parent_stock=True trace_delivered=True')
    await validate_http(session, extra, data['orders'][0])


async def validate_http(session, code, order):
    """Real API + services + MySQL; only JWT identity is replaced."""
    from types import SimpleNamespace
    import httpx
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from starlette.authentication import AuthCredentials
    from starlette_context import request_cycle_context
    from backend.common.security.jwt import DependsJwtAuth
    from backend.database.db import get_db, get_db_transaction
    from backend.plugin.sales.api.v1.erp.hu_shipping import router

    app = FastAPI()
    app.include_router(router, prefix='/api/v1/erp/sales')
    async def read_session():
        async with session() as db:
            yield db
    async def write_session():
        async with session.begin() as db:
            yield db
    async def identity():
        return 'disposable-http-test-identity'
    async def business_error(request, exc):
        return JSONResponse({'code': exc.code, 'msg': exc.msg, 'data': None}, status_code=exc.code)
    @app.middleware('http')
    async def context(request, call_next):
        with request_cycle_context({'user_id': None}):
            request.scope['auth'] = AuthCredentials(['authenticated'])
            request.scope['user'] = SimpleNamespace(is_superuser=True)
            return await call_next(request)
    app.dependency_overrides[get_db] = read_session
    app.dependency_overrides[get_db_transaction] = write_session
    app.dependency_overrides[DependsJwtAuth.dependency] = identity
    app.add_exception_handler(errors.BaseExceptionError, business_error)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://isolated') as client:
        base = '/api/v1/erp/sales'
        async def call(method, path, payload=None):
            response = await client.request(method, base+path, json=payload)
            assert response.status_code == 200, response.text
            body = response.json(); assert body['code'] == 200, body
            return body['data']
        payload = dict(hu_codes=[code.lower()], pallet_code='PALLET-HTTP-ONE', idempotency_key='PALLET-HTTP-GROUP-ONE')
        grouped = await call('POST', '/pallets/group', payload)
        assert grouped['quantity'] == '5.000000' and len(grouped['members']) == 1 and len(grouped['history']) == 1
        assert (await call('POST', '/pallets/group', payload))['id'] == grouped['id']
        assert (await call('GET', '/pallets/by-code/pallet-http-one'))['id'] == grouped['id']
        page = await call('GET', '/pallets?page=1&size=1')
        assert len(page['items']) == 1 and page['total'] >= 1
        for query in ('page=0', 'size=101'):
            assert (await client.get(base+'/pallets?'+query)).status_code == 422
        conflict = await client.post(base+'/pallets/group', json={**payload, 'pallet_code': 'DIFFERENT'})
        assert conflict.status_code == 409 and conflict.json()['msg'] == 'PALLET_IDEMPOTENCY_CONFLICT'
        detached = await call('POST', f"/pallets/{grouped['id']}/ungroup", dict(expected_version=grouped['version'],
            reason='HTTP regroup verification', idempotency_key='PALLET-HTTP-UNGROUP'))
        assert detached['status'] == 'VOIDED' and not detached['members'] and len(detached['history']) == 2
        grouped = await call('POST', '/pallets/group', {**payload, 'pallet_code': 'PALLET-HTTP-TWO',
            'idempotency_key': 'PALLET-HTTP-GROUP-TWO'})
        pick = await call('POST', '/hu-picks', dict(sales_order_id=order[0], sales_order_line_id=order[1],
            hu_codes=[grouped['hu_code']], idempotency_key='PALLET-HTTP-PICK'))
        assert len(pick['lines']) == 1 and pick['lines'][0]['pallet_code'] == grouped['hu_code']
        verified = await call('POST', f"/hu-picks/{pick['id']}/scan", dict(hu_code=grouped['hu_code']))
        assert verified['lines'][0]['verified_at']
        posted = await call('POST', f"/hu-picks/{pick['id']}/post", dict(idempotency_key='PALLET-HTTP-POST'))
        retry = await call('POST', f"/hu-picks/{pick['id']}/post", dict(idempotency_key='PALLET-HTTP-POST'))
        assert posted['status'] == 'POSTED' and posted['shipment_id'] == retry['shipment_id']
        trace = await call('GET', '/hu-shipping/by-code/'+grouped['hu_code'])
        assert trace['hu_status'] == 'SHIPPED' and trace['items'][0]['hu_code'] == code
        assert trace['items'][0]['pallet_code'] == grouped['hu_code'] and trace['items'][0]['quantity']
    print('PALLET_HTTP_MYSQL_OK group_ungroup_pick_scan_post_trace=True validation_422_conflict_409=True jwt_identity_overridden=True')


if __name__ == '__main__':
    # One runner owns the exact generated schema and cleanup; no standalone business-DB writes.
    from validate_hu_shipping_mysql import main
    asyncio.run(main())
