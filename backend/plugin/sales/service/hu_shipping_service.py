from decimal import Decimal
from functools import wraps
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.common.exception import errors
from backend.plugin.customer.model import Customer
from backend.plugin.inventory.model import StockTransaction
from backend.plugin.inventory.service.hu_stock_guard import HuStockGuard
from backend.plugin.inventory.service.shelf_life_service import shelf_life_service
from backend.plugin.production.model import PackagingHandlingUnit, PackagingHandlingUnitContent, PackagingTask
from backend.plugin.sales.model import SalesOrder, SalesOrderLine, Shipment
from backend.plugin.sales.model.hu_shipping import HuPick, HuPickLine, HuShippingPolicy
from backend.plugin.sales.schema.hu_shipping import HuDeliveryTrace, HuPickDetail, HuPickLineDetail, HuPickPage, HuPolicyDetail
from backend.plugin.sales.schema.sales import CreateShipment, CreateShipmentLine
from backend.plugin.sales.service.sales_service import SalesService
from backend.plugin.trace.enums import SerialStatus
from backend.plugin.trace.model import MaterialLot, MaterialSerial
from backend.utils.timezone import timezone


def transaction_conflicts(method=None, *, unique_message='HU_PICK_IDEMPOTENCY_CONFLICT'):
    """Return retryable conflicts; transaction dependency still rolls back all writes."""
    if method is None:
        return lambda function: transaction_conflicts(function, unique_message=unique_message)
    @wraps(method)
    async def wrapped(*args, **kwargs):
        try:
            return await method(*args, **kwargs)
        except IntegrityError as exc:
            orig = getattr(exc, 'orig', None)
            args_tuple = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (args_tuple and args_tuple[0] == 1062) or sqlstate == '23505':
                raise errors.ConflictError(msg=unique_message) from exc
            raise
        except OperationalError as exc:
            orig = getattr(exc, 'orig', None)
            args_tuple = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (args_tuple and args_tuple[0] in (1205, 1213, 3572)) or sqlstate in ('40P01', '55P03', '40001'):
                raise errors.ConflictError(msg='HU_CONCURRENT_RETRY') from exc
            raise
    return wrapped


class HuShippingService:
    @staticmethod
    def code(value):
        value = value.strip().upper()
        if not value or len(value) > 120:
            raise errors.RequestError(msg='INVALID_PACKAGING_HU_CODE')
        return value

    @staticmethod
    async def policy(db, material_id):
        row = await db.scalar(select(HuShippingPolicy).where(HuShippingPolicy.material_id == material_id))
        return HuPolicyDetail(material_id=material_id, required=bool(row and row.required))

    @staticmethod
    @transaction_conflicts
    async def set_policy(db, material_id, obj):
        materials = await HuStockGuard.lock_materials(db, [material_id])
        if material_id not in materials:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        row = await db.scalar(select(HuShippingPolicy).where(HuShippingPolicy.material_id == material_id).with_for_update())
        if obj.required:
            await HuStockGuard.reconcile(db, material_id)
        elif row and row.required:
            if await HuStockGuard.positions(db, material_id):
                raise errors.ConflictError(msg='HU_POLICY_HAS_UNSHIPPED_CARTONS')
            active = await db.scalar(select(HuPick.id).join(SalesOrderLine, SalesOrderLine.id == HuPick.sales_order_line_id)
                                     .where(SalesOrderLine.material_id == material_id, HuPick.status == 'OPEN').with_for_update())
            if active:
                raise errors.ConflictError(msg='HU_POLICY_HAS_ACTIVE_PICKS')
        if not row:
            row = HuShippingPolicy(material_id=material_id, required=obj.required)
            db.add(row)
        else:
            row.required = obj.required
        await db.flush()
        return HuPolicyDetail(material_id=material_id, required=row.required)

    @staticmethod
    async def detail(db, pick, *, current=False):
        result = HuPickDetail.model_validate(pick)
        query = select(HuPickLine).where(HuPickLine.pick_id == pick.id).order_by(HuPickLine.id)
        if current:
            query = query.with_for_update().execution_options(populate_existing=True)
        rows = (await db.scalars(query)).all()
        result.lines = [HuPickLineDetail.model_validate(row) for row in rows]
        return result

    @staticmethod
    async def get(db, pick_id):
        pick = await db.get(HuPick, pick_id)
        if not pick:
            raise errors.NotFoundError(msg='HU_PICK_NOT_FOUND')
        return await HuShippingService.detail(db, pick)

    @staticmethod
    async def list(db, page=1, size=20):
        total = await db.scalar(select(func.count()).select_from(HuPick))
        rows = (await db.scalars(select(HuPick).order_by(HuPick.id.desc()).offset((page-1)*size).limit(size))).all()
        return HuPickPage(page=page, size=size, total=total or 0,
                          items=[await HuShippingService.detail(db, row) for row in rows])

    @staticmethod
    async def context(db, order_id, line_id):
        order = await SalesService.get_order_model(db, order_id, True)
        line = await db.scalar(select(SalesOrderLine).where(SalesOrderLine.id == line_id,
                               SalesOrderLine.sales_order_id == order_id, SalesOrderLine.deleted == 0)
                               .with_for_update().execution_options(populate_existing=True))
        if not line:
            raise errors.NotFoundError(msg='SALES_ORDER_LINE_NOT_FOUND')
        await HuStockGuard.lock_materials(db, [line.material_id])
        return order, line

    @staticmethod
    async def eligible(db, order, line):
        if order.status not in ('CONFIRMED', 'PARTIALLY_SHIPPED'):
            raise errors.ConflictError(msg='SALES_ORDER_NOT_SHIPPABLE')
        customer = await db.scalar(select(Customer).where(Customer.id == order.customer_id, Customer.deleted == 0)
                                   .with_for_update().execution_options(populate_existing=True))
        if not customer or customer.status != 'ACTIVE' or customer.cooperation_status != 'NORMAL' or not customer.shipment_enabled:
            raise errors.ConflictError(msg='CUSTOMER_SHIPMENT_DISABLED')
        if not await HuStockGuard.enabled(db, line.material_id):
            raise errors.ConflictError(msg='HU_SHIPPING_POLICY_REQUIRED')
        from backend.plugin.material.model import Material
        material = await db.get(Material, line.material_id)
        if not material or material.deleted or material.status != 'ACTIVE' or not material.sellable:
            raise errors.ConflictError(msg='MATERIAL_NOT_SELLABLE')

    @staticmethod
    async def lock_hus(db, codes):
        candidates = (await db.scalars(select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.hu_code.in_(codes), PackagingHandlingUnit.deleted == 0))).all()
        if len(candidates) != len(codes):
            raise errors.NotFoundError(msg='PACKAGING_HU_NOT_FOUND')
        tasks = (await db.scalars(select(PackagingTask).where(PackagingTask.id.in_({hu.task_id for hu in candidates}))
                                 .order_by(PackagingTask.id).with_for_update().execution_options(populate_existing=True))).all()
        hus = (await db.scalars(select(PackagingHandlingUnit).where(PackagingHandlingUnit.hu_code.in_(codes),
                                PackagingHandlingUnit.deleted == 0).order_by(PackagingHandlingUnit.id)
                                .with_for_update().execution_options(populate_existing=True))).all()
        return hus, {task.id: task for task in tasks}

    @staticmethod
    async def validate_hu(db, hu, task, material_id, *, pallet_id=None):
        if (hu.status != 'STORED' or hu.hu_type != 'CARTON' or hu.parent_hu_id != pallet_id or hu.quantity <= 0
            or task.deleted or task.status != 'RELEASED_TO_STOCK' or task.material_id != material_id):
            raise errors.ConflictError(msg='HU_NOT_SHIPPABLE')
        tx = await db.get(StockTransaction, task.stock_transaction_id)
        contents = (await db.scalars(select(PackagingHandlingUnitContent).where(
            PackagingHandlingUnitContent.hu_id == hu.id, PackagingHandlingUnitContent.deleted == 0)
            .order_by(PackagingHandlingUnitContent.id).with_for_update())).all()
        if (not tx or tx.material_id != material_id or tx.lot_id != task.lot_id
            or sum((row.quantity for row in contents), Decimal('0')) != hu.quantity
            or any(row.material_id != material_id or row.lot_id != task.lot_id
                   or row.production_report_id != task.production_report_id for row in contents)):
            raise errors.ConflictError(msg='HU_CONTENT_OR_SOURCE_MISMATCH')
        if task.lot_id:
            await db.scalar(select(MaterialLot).where(MaterialLot.id == task.lot_id)
                            .with_for_update().execution_options(populate_existing=True))
            await shelf_life_service.ensure_lot_issuable(db, task.lot_id)
        serials = []
        for row in sorted(contents, key=lambda row: row.serial_id or 0):
            if row.serial_id:
                serial = await db.scalar(select(MaterialSerial).where(MaterialSerial.id == row.serial_id,
                    MaterialSerial.deleted == 0).with_for_update().execution_options(populate_existing=True))
                if (not serial or serial.status != SerialStatus.ACTIVE or serial.quality_status != 'PASS'
                    or serial.material_id != material_id or serial.lot_id != task.lot_id or row.quantity != 1):
                    raise errors.ConflictError(msg='HU_SERIAL_NOT_SHIPPABLE')
                serials.append(serial)
        return tx, serials

    @staticmethod
    async def lock_delivery_units(db, codes):
        """Expand complete pallets under the already-held shared material lock."""
        inputs, tasks = await HuShippingService.lock_hus(db, codes)
        input_ids = {hu.id for hu in inputs}
        cartons, pallets = [], {}
        for hu in inputs:
            if hu.hu_type != 'PALLET':
                if hu.parent_hu_id is not None:
                    if hu.parent_hu_id in input_ids:
                        raise errors.RequestError(msg='DUPLICATE_HU_CODE')
                    raise errors.ConflictError(msg='PALLET_CHILD_REQUIRES_FULL_PALLET')
                cartons.append(hu)
                continue
            children = (await db.scalars(select(PackagingHandlingUnit).where(
                PackagingHandlingUnit.parent_hu_id == hu.id, PackagingHandlingUnit.deleted == 0)
                .order_by(PackagingHandlingUnit.id).with_for_update().execution_options(populate_existing=True))).all()
            if (hu.status != 'STORED' or hu.parent_hu_id is not None or not children or len(children) > 100
                or any(child.hu_type != 'CARTON' or child.task_id != hu.task_id for child in children)
                or sum((child.quantity for child in children), Decimal('0')) != hu.quantity
                or sum((child.capacity for child in children), Decimal('0')) != hu.capacity):
                raise errors.ConflictError(msg='PALLET_MEMBERSHIP_CHANGED')
            pallets[hu.id] = hu
            cartons.extend(children)
        if len(cartons) > 100:
            raise errors.RequestError(msg='PALLET_EXPANSION_LIMIT')
        if len({hu.id for hu in cartons}) != len(cartons):
            raise errors.RequestError(msg='DUPLICATE_HU_CODE')
        return sorted(cartons, key=lambda hu: hu.id), tasks, pallets

    @staticmethod
    def check_snapshots(rows, hus, pallets):
        if {row.hu_id for row in rows} != {hu.id for hu in hus}:
            raise errors.ConflictError(msg='PALLET_MEMBERSHIP_CHANGED')
        by_id = {hu.id: hu for hu in hus}
        for row in rows:
            hu = by_id[row.hu_id]
            pallet = pallets.get(row.pallet_id)
            if (hu.version != row.hu_version or hu.quantity != row.quantity or hu.parent_hu_id != row.pallet_id
                or (row.pallet_id is not None and (not pallet or pallet.version != row.pallet_version
                                                 or pallet.hu_code != row.pallet_code))):
                raise errors.ConflictError(msg='HU_PICK_SNAPSHOT_CHANGED')

    @staticmethod
    @transaction_conflicts
    async def create(db, obj):
        codes = sorted(HuShippingService.code(value) for value in obj.hu_codes)
        if len(codes) != len(set(codes)):
            raise errors.RequestError(msg='DUPLICATE_HU_CODE')
        order, line = await HuShippingService.context(db, obj.sales_order_id, obj.sales_order_line_id)
        existing = await db.scalar(select(HuPick).where(HuPick.idempotency_key == obj.idempotency_key)
            .with_for_update().execution_options(populate_existing=True))
        if existing:
            detail = await HuShippingService.detail(db, existing, current=True)
            if (existing.sales_order_id != obj.sales_order_id or existing.sales_order_line_id != obj.sales_order_line_id
                or (existing.source_codes if existing.source_codes is not None
                    else sorted(row.hu_code for row in detail.lines)) != codes):
                raise errors.ConflictError(msg='HU_PICK_IDEMPOTENCY_CONFLICT')
            return detail
        await HuShippingService.eligible(db, order, line)
        hus, tasks, pallets = await HuShippingService.lock_delivery_units(db, codes)
        rows = []
        for hu in hus:
            active = await db.scalar(select(HuPickLine.id).where(HuPickLine.hu_id == hu.id,
                                    HuPickLine.active_slot == 0).with_for_update())
            if active:
                raise errors.ConflictError(msg='HU_ALREADY_ALLOCATED')
            tx, _ = await HuShippingService.validate_hu(db, hu, tasks[hu.task_id], line.material_id,
                                                       pallet_id=hu.parent_hu_id)
            rows.append((hu, tx))
        occupied = (await db.scalars(select(HuPickLine.quantity).join(HuPick, HuPick.id == HuPickLine.pick_id)
            .where(HuPick.sales_order_line_id == line.id, HuPick.status == 'OPEN').with_for_update())).all()
        quantity = sum((hu.quantity for hu in hus), Decimal('0'))
        if line.shipped_quantity + sum(occupied, Decimal('0')) + quantity > line.ordered_quantity:
            raise errors.ConflictError(msg='HU_PICK_QUANTITY_EXCEEDS_REMAINING')
        await HuStockGuard.reconcile(db, line.material_id)
        pick = HuPick(pick_no=f'PICK-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6]}',
                      sales_order_id=order.id, sales_order_line_id=line.id, idempotency_key=obj.idempotency_key,
                      created_by=SalesService.operator_id(), source_codes=codes)
        db.add(pick)
        await db.flush()
        for hu, tx in rows:
            pallet = pallets.get(hu.parent_hu_id)
            db.add(HuPickLine(pick_id=pick.id, hu_id=hu.id, hu_code=hu.hu_code, hu_version=hu.version,
                             pallet_id=pallet.id if pallet else None, pallet_code=pallet.hu_code if pallet else None,
                             pallet_version=pallet.version if pallet else None,
                             quantity=hu.quantity, warehouse_id=tx.warehouse_id, location_id=tx.location_id, lot_id=tx.lot_id))
        await db.flush()
        return await HuShippingService.detail(db, pick, current=True)

    @staticmethod
    async def locked_pick(db, pick_id):
        initial = await db.get(HuPick, pick_id)
        if not initial:
            raise errors.NotFoundError(msg='HU_PICK_NOT_FOUND')
        order, line = await HuShippingService.context(db, initial.sales_order_id, initial.sales_order_line_id)
        pick = await db.scalar(select(HuPick).where(HuPick.id == pick_id).with_for_update()
                               .execution_options(populate_existing=True))
        rows = (await db.scalars(select(HuPickLine).where(HuPickLine.pick_id == pick_id)
                                .order_by(HuPickLine.id).with_for_update().execution_options(populate_existing=True))).all()
        return pick, rows, order, line

    @staticmethod
    @transaction_conflicts
    async def scan(db, pick_id, obj):
        pick, rows, order, line = await HuShippingService.locked_pick(db, pick_id)
        if pick.status != 'OPEN':
            raise errors.ConflictError(msg='HU_PICK_NOT_OPEN')
        code = HuShippingService.code(obj.hu_code)
        targets = [row for row in rows if row.hu_code == code or row.pallet_code == code]
        if not targets:
            raise errors.ConflictError(msg='HU_NOT_IN_PICK')
        await HuShippingService.eligible(db, order, line)
        pallet_id = targets[0].pallet_id
        source_code = targets[0].pallet_code if pallet_id is not None else code
        related = [row for row in rows if row.pallet_id == pallet_id] if pallet_id is not None else targets
        hus, tasks, pallets = await HuShippingService.lock_delivery_units(db, [source_code])
        HuShippingService.check_snapshots(related, hus, pallets)
        for hu in hus:
            await HuShippingService.validate_hu(db, hu, tasks[hu.task_id], line.material_id,
                                               pallet_id=hu.parent_hu_id)
        for row in targets:
            if not row.verified_at:
                row.verified_at, row.verified_by = timezone.now().replace(microsecond=0), SalesService.operator_id()
        await db.flush()
        return await HuShippingService.detail(db, pick, current=True)

    @staticmethod
    @transaction_conflicts
    async def cancel(db, pick_id, obj):
        pick, rows, _, _ = await HuShippingService.locked_pick(db, pick_id)
        if pick.status == 'CANCELLED':
            return await HuShippingService.detail(db, pick, current=True)
        if pick.status != 'OPEN':
            raise errors.ConflictError(msg='HU_PICK_NOT_OPEN')
        if len(obj.reason.strip()) < 3:
            raise errors.RequestError(msg='HU_PICK_CANCEL_REASON_REQUIRED')
        pick.status, pick.cancel_reason = 'CANCELLED', obj.reason.strip()
        for row in rows:
            row.active_slot = row.id
        await db.flush()
        return await HuShippingService.detail(db, pick, current=True)

    @staticmethod
    @transaction_conflicts
    async def post(db, pick_id, obj):
        pick, rows, order, line = await HuShippingService.locked_pick(db, pick_id)
        key_owner = await db.scalar(select(HuPick.id).where(HuPick.post_key == obj.idempotency_key).with_for_update())
        if key_owner and key_owner != pick.id:
            raise errors.ConflictError(msg='HU_PICK_IDEMPOTENCY_CONFLICT')
        if pick.status == 'POSTED':
            if pick.post_key != obj.idempotency_key:
                raise errors.ConflictError(msg='HU_PICK_ALREADY_POSTED')
            return await HuShippingService.detail(db, pick, current=True)
        if pick.status != 'OPEN' or not rows or any(not row.verified_at for row in rows):
            raise errors.ConflictError(msg='HU_PICK_NOT_FULLY_VERIFIED')
        await HuShippingService.eligible(db, order, line)
        hus, tasks, pallets = await HuShippingService.lock_delivery_units(
            db, pick.source_codes if pick.source_codes is not None else [row.hu_code for row in rows])
        HuShippingService.check_snapshots(rows, hus, pallets)
        by_id = {hu.id: hu for hu in hus}
        serial_ids = set()
        for row in rows:
            hu = by_id[row.hu_id]
            tx, serials = await HuShippingService.validate_hu(db, hu, tasks[hu.task_id], line.material_id,
                                                           pallet_id=row.pallet_id)
            if (hu.version != row.hu_version or hu.quantity != row.quantity
                or (tx.lot_id, tx.warehouse_id, tx.location_id) != (row.lot_id, row.warehouse_id, row.location_id)):
                raise errors.ConflictError(msg='HU_PICK_SNAPSHOT_CHANGED')
            for serial in serials:
                if serial.id in serial_ids:
                    raise errors.ConflictError(msg='HU_DUPLICATE_SERIAL')
                serial_ids.add(serial.id)
                serial.status = SerialStatus.SHIPPED
        await HuStockGuard.reconcile(db, line.material_id)
        for hu in hus:
            hu.status, hu.version = 'SHIPPED', hu.version + 1
        for pallet in pallets.values():
            pallet.status, pallet.version = 'SHIPPED', pallet.version + 1
        await db.flush()
        shipment = await SalesService.create_shipment(db, CreateShipment(sales_order_id=order.id,
            lines=[CreateShipmentLine(sales_order_line_id=line.id, quantity=row.quantity, lot_id=row.lot_id,
                                     warehouse_id=row.warehouse_id, location_id=row.location_id) for row in rows]),
            _hu_pick_id=pick.id)
        for row, shipment_line in zip(rows, shipment.lines, strict=True):
            row.shipment_line_id = shipment_line.id
        pick.status, pick.shipment_id, pick.post_key = 'POSTED', shipment.id, obj.idempotency_key
        await db.flush()
        return await HuShippingService.detail(db, pick, current=True)

    @staticmethod
    async def trace(db, code):
        code = HuShippingService.code(code)
        hu = await db.scalar(select(PackagingHandlingUnit).where(PackagingHandlingUnit.hu_code == code,
                                                                PackagingHandlingUnit.deleted == 0))
        if not hu:
            raise errors.NotFoundError(msg='PACKAGING_HU_NOT_FOUND')
        records = (await db.execute(select(HuPickLine, HuPick, Shipment, SalesOrder)
            .join(HuPick, HuPick.id == HuPickLine.pick_id)
            .join(SalesOrder, SalesOrder.id == HuPick.sales_order_id)
            .outerjoin(Shipment, Shipment.id == HuPick.shipment_id)
            .where((HuPickLine.pallet_id == hu.id) if hu.hu_type == 'PALLET' else (HuPickLine.hu_id == hu.id))
            .order_by(HuPick.id.desc(), HuPickLine.id).limit(100))).all()
        return HuDeliveryTrace(hu_code=code, hu_status=hu.status, items=[dict(
            pick_id=pick.id, pick_no=pick.pick_no, pick_status=pick.status, sales_order_id=pick.sales_order_id,
            sales_order_no=order.sales_order_no,
            hu_code=row.hu_code, pallet_code=row.pallet_code,
            quantity=row.quantity, verified_at=row.verified_at, shipment_line_id=row.shipment_line_id,
            shipment_id=pick.shipment_id, shipment_no=shipment.shipment_no if shipment else None,
            customer_name=order.customer_name_snapshot,
            shipment_status=shipment.status if shipment else None, delivered_at=shipment.delivered_at if shipment else None,
        ) for row, pick, shipment, order in records])


hu_shipping_service = HuShippingService()
