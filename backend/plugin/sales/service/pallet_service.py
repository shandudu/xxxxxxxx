import hashlib
import json
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from backend.common.exception import errors
from backend.plugin.inventory.service.hu_stock_guard import HuStockGuard
from backend.plugin.production.model import PackagingHandlingUnit, PackagingPalletOperation, PackagingSpecification, PackagingTask
from backend.plugin.sales.model.hu_shipping import HuPickLine
from backend.plugin.sales.schema.pallet import PalletDetail, PalletHeader, PalletMember, PalletOperation, PalletPage
from backend.plugin.sales.service.hu_shipping_service import HuShippingService, transaction_conflicts
from backend.plugin.sales.service.sales_service import SalesService
from backend.utils.timezone import timezone


class PalletService:
    @staticmethod
    def fingerprint(payload):
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    @staticmethod
    def snapshot(hus):
        return [dict(id=hu.id, hu_code=hu.hu_code, quantity=str(hu.quantity), version=hu.version)
                for hu in sorted(hus, key=lambda hu: hu.id)]

    @staticmethod
    async def detail(db, hu, *, current=False):
        result = PalletDetail.model_validate(hu)
        child_query = (select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.parent_hu_id == hu.id, PackagingHandlingUnit.deleted == 0)
            .order_by(PackagingHandlingUnit.id))
        operation_query = select(PackagingPalletOperation).where(
            PackagingPalletOperation.pallet_id == hu.id).order_by(PackagingPalletOperation.id.desc()).limit(100)
        if current:
            child_query = child_query.with_for_update().execution_options(populate_existing=True)
            operation_query = operation_query.with_for_update().execution_options(populate_existing=True)
        children = (await db.scalars(child_query)).all()
        operations = (await db.scalars(operation_query)).all()
        result.members = [PalletMember.model_validate(child) for child in children]
        result.history = [PalletOperation.model_validate(operation) for operation in reversed(operations)]
        return result

    @staticmethod
    async def get(db, code):
        hu = await db.scalar(select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.hu_code == HuShippingService.code(code),
            PackagingHandlingUnit.hu_type == 'PALLET', PackagingHandlingUnit.deleted == 0))
        if not hu:
            raise errors.NotFoundError(msg='PALLET_NOT_FOUND')
        return await PalletService.detail(db, hu)

    @staticmethod
    async def list(db, page=1, size=20):
        condition = (PackagingHandlingUnit.hu_type == 'PALLET', PackagingHandlingUnit.deleted == 0)
        total = await db.scalar(select(func.count()).select_from(PackagingHandlingUnit).where(*condition))
        hus = (await db.scalars(select(PackagingHandlingUnit).where(*condition)
            .order_by(PackagingHandlingUnit.id.desc()).offset((page-1)*size).limit(size))).all()
        return PalletPage(items=[PalletHeader.model_validate(hu) for hu in hus], total=total or 0, page=page, size=size)

    @staticmethod
    async def replay(db, key, fingerprint):
        operation = await db.scalar(select(PackagingPalletOperation).where(
            PackagingPalletOperation.idempotency_key == key).with_for_update().execution_options(populate_existing=True))
        if not operation:
            return None
        if operation.fingerprint != fingerprint:
            raise errors.ConflictError(msg='PALLET_IDEMPOTENCY_CONFLICT')
        hu = await db.scalar(select(PackagingHandlingUnit).where(PackagingHandlingUnit.id == operation.pallet_id)
            .with_for_update().execution_options(populate_existing=True))
        return await PalletService.detail(db, hu, current=True)

    @staticmethod
    async def lock_material(db, task_id):
        task = await db.get(PackagingTask, task_id)
        if not task or task.deleted:
            raise errors.ConflictError(msg='PALLET_SOURCE_MISMATCH')
        materials = await HuStockGuard.lock_materials(db, [task.material_id])
        if task.material_id not in materials:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        return task.material_id

    @staticmethod
    async def unallocated(db, children):
        occupied = await db.scalar(select(HuPickLine.id).where(
            HuPickLine.hu_id.in_([child.id for child in children]), HuPickLine.active_slot == 0).with_for_update())
        if occupied:
            raise errors.ConflictError(msg='HU_ALREADY_ALLOCATED')

    @staticmethod
    @transaction_conflicts(unique_message='PALLET_IDEMPOTENCY_CONFLICT')
    async def group(db, obj):
        codes = sorted(HuShippingService.code(code) for code in obj.hu_codes)
        if len(codes) != len(set(codes)):
            raise errors.RequestError(msg='DUPLICATE_HU_CODE')
        requested_code = HuShippingService.code(obj.pallet_code) if obj.pallet_code is not None else None
        fingerprint = PalletService.fingerprint(dict(operation='GROUP', codes=codes, code=requested_code))
        candidates = (await db.scalars(select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.hu_code.in_(codes), PackagingHandlingUnit.deleted == 0))).all()
        if len(candidates) != len(codes):
            raise errors.NotFoundError(msg='PACKAGING_HU_NOT_FOUND')
        if len({hu.task_id for hu in candidates}) != 1:
            raise errors.ConflictError(msg='PALLET_SOURCE_MISMATCH')
        material_id = await PalletService.lock_material(db, candidates[0].task_id)
        replay = await PalletService.replay(db, obj.idempotency_key, fingerprint)
        if replay:
            return replay
        if not await HuStockGuard.enabled(db, material_id):
            raise errors.ConflictError(msg='HU_SHIPPING_POLICY_REQUIRED')
        children, tasks = await HuShippingService.lock_hus(db, codes)
        if len({hu.task_id for hu in children}) != 1:
            raise errors.ConflictError(msg='PALLET_SOURCE_MISMATCH')
        task = tasks[children[0].task_id]
        spec = await db.scalar(select(PackagingSpecification).where(PackagingSpecification.id == task.specification_id)
            .with_for_update().execution_options(populate_existing=True))
        if not spec or (spec.cartons_per_pallet is not None and len(children) > spec.cartons_per_pallet):
            raise errors.ConflictError(msg='PALLET_CAPACITY_EXCEEDED')
        await PalletService.unallocated(db, children)
        serial_ids = set()
        for child in children:
            _, serials = await HuShippingService.validate_hu(db, child, task, material_id)
            for serial in serials:
                if serial.id in serial_ids:
                    raise errors.ConflictError(msg='HU_DUPLICATE_SERIAL')
                serial_ids.add(serial.id)
        await HuStockGuard.reconcile(db, material_id)
        code = requested_code or f'PALLET-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:8]}'
        if await db.scalar(select(PackagingHandlingUnit.id).where(PackagingHandlingUnit.hu_code == code).with_for_update()):
            raise errors.ConflictError(msg='PALLET_CODE_OCCUPIED')
        pallet = PackagingHandlingUnit(hu_code=code, task_id=task.id, hu_type='PALLET',
            capacity=sum((hu.capacity for hu in children), Decimal('0')),
            quantity=sum((hu.quantity for hu in children), Decimal('0')), status='STORED', stored_at=timezone.now())
        db.add(pallet)
        await db.flush()
        for child in children:
            child.parent_hu_id, child.version = pallet.id, child.version + 1
        db.add(PackagingPalletOperation(pallet_id=pallet.id, operation='GROUP', idempotency_key=obj.idempotency_key,
            fingerprint=fingerprint, members=PalletService.snapshot(children), operated_by=SalesService.operator_id()))
        await db.flush()
        return await PalletService.detail(db, pallet, current=True)

    @staticmethod
    @transaction_conflicts(unique_message='PALLET_IDEMPOTENCY_CONFLICT')
    async def ungroup(db, pallet_id, obj):
        reason = obj.reason.strip()
        if len(reason) < 3:
            raise errors.RequestError(msg='PALLET_UNGROUP_REASON_REQUIRED')
        fingerprint = PalletService.fingerprint(dict(operation='UNGROUP', id=pallet_id,
            version=obj.expected_version, reason=reason))
        initial = await db.get(PackagingHandlingUnit, pallet_id)
        if not initial or initial.deleted or initial.hu_type != 'PALLET':
            raise errors.NotFoundError(msg='PALLET_NOT_FOUND')
        await PalletService.lock_material(db, initial.task_id)
        replay = await PalletService.replay(db, obj.idempotency_key, fingerprint)
        if replay:
            return replay
        await db.scalar(select(PackagingTask).where(PackagingTask.id == initial.task_id)
            .with_for_update().execution_options(populate_existing=True))
        hus = (await db.scalars(select(PackagingHandlingUnit).where(
            (PackagingHandlingUnit.id == pallet_id) | (PackagingHandlingUnit.parent_hu_id == pallet_id))
            .order_by(PackagingHandlingUnit.id).with_for_update().execution_options(populate_existing=True))).all()
        pallet = next(hu for hu in hus if hu.id == pallet_id)
        children = [hu for hu in hus if hu.id != pallet_id and not hu.deleted]
        if pallet.status != 'STORED' or pallet.version != obj.expected_version or not children:
            raise errors.ConflictError(msg='PALLET_MEMBERSHIP_CHANGED')
        if any(hu.status != 'STORED' or hu.hu_type != 'CARTON' or hu.task_id != pallet.task_id for hu in children):
            raise errors.ConflictError(msg='PALLET_MEMBERSHIP_CHANGED')
        await PalletService.unallocated(db, children)
        snapshot = PalletService.snapshot(children)
        for child in children:
            child.parent_hu_id, child.version = None, child.version + 1
        pallet.status, pallet.version = 'VOIDED', pallet.version + 1
        db.add(PackagingPalletOperation(pallet_id=pallet.id, operation='UNGROUP', idempotency_key=obj.idempotency_key,
            fingerprint=fingerprint, members=snapshot, reason=reason, operated_by=SalesService.operator_id()))
        await db.flush()
        return await PalletService.detail(db, pallet, current=True)


pallet_service = PalletService()
