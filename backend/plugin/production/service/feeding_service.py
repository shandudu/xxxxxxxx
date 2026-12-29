"""Shopfloor workstation material feeding, 6-gate error-proofing, FIFO auto-consumption, splice, unload, transfer, and IoT low-stock alerting."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple
from uuid import uuid4

from sqlalchemy import case, func, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.material.model import Material
from backend.plugin.production.enums import (
    AndonEventType,
    AndonPriority,
    AndonStatus,
    FeederSlotStatus,
    FeedingShortagePolicy,
    FeedingSourceMode,
    FeedingTxType,
    SpliceResidualAction,
    StationFeedingStatus,
    WorkOrderOperationStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    FeedingTransaction,
    MaterialConsumption,
    MaterialIssueLine,
    ProductionAndonEvent,
    StationMaterialFeeding,
    WorkOrder,
    WorkOrderMaterialAllocation,
    WorkOrderMaterialRequirement,
    WorkOrderOperation,
    WorkstationFeederSlot,
)
from backend.plugin.production.schema.feeding import (
    AdjustFeedingInput,
    CreateFeederSlotInput,
    FeederSlotDetail,
    FeedingPrecheckInput,
    FeedingPrecheckResult,
    FeedingTransactionDetail,
    LoadFeedingInput,
    OverrideFeedingShortageInput,
    SpliceFeedingInput,
    StationFeedingDetail,
    TransferFeedingInput,
    TransferFeedingResult,
    UnloadFeedingInput,
    UpdateFeederSlotInput,
    WorkstationFeedingBoard,
    WorkstationSlotBoardItem,
)
from backend.plugin.trace.enums import LotStatus, QualityStatus
from backend.plugin.trace.model import MaterialLot
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')
ZERO = Decimal('0')


def _q6(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _is_missing_table_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return 'no such table' in msg or 'no such column' in msg or "doesn't exist" in msg or '1146' in msg


class _MountContext(NamedTuple):
    slot: WorkstationFeederSlot
    order: WorkOrder
    operation: WorkOrderOperation
    requirement: WorkOrderMaterialRequirement
    lot: MaterialLot | None
    issue_line: MaterialIssueLine | None
    sub_approval: object | None
    is_substitute: bool
    conversion_ratio: Decimal
    available_source_qty: Decimal
    will_queue: bool


class FeedingService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            uid = ctx.user_id
            return int(uid) if uid is not None else None
        except (AttributeError, ContextDoesNotExistError, LookupError, TypeError, ValueError):
            return None

    @staticmethod
    def _doc_no(prefix: str) -> str:
        return f'{prefix}-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6].upper()}'

    @staticmethod
    async def _next_fifo_seq(db: AsyncSession, feeder_slot_id: int, requirement_id: int) -> int:
        max_seq = await db.scalar(
            select(func.max(StationMaterialFeeding.fifo_seq)).where(
                StationMaterialFeeding.feeder_slot_id == feeder_slot_id,
                StationMaterialFeeding.requirement_id == requirement_id,
                StationMaterialFeeding.deleted == 0,
            )
        )
        return int(max_seq or 0) + 1

    @staticmethod
    async def _raise_low_stock_andon(
        db: AsyncSession,
        *,
        work_order_id: int | None,
        work_order_operation_id: int | None,
        equipment_id: int | None,
        material_id: int | None,
        title: str,
        description: str,
        priority: AndonPriority = AndonPriority.HIGH,
    ) -> None:
        try:
            existing = await db.scalar(
                select(ProductionAndonEvent.id).where(
                    ProductionAndonEvent.event_type == AndonEventType.MATERIAL_SHORTAGE,
                    ProductionAndonEvent.work_order_id == work_order_id,
                    ProductionAndonEvent.work_order_operation_id == work_order_operation_id,
                    ProductionAndonEvent.material_id == material_id,
                    ProductionAndonEvent.status.in_(
                        [AndonStatus.OPEN, AndonStatus.ACKNOWLEDGED, AndonStatus.IN_PROGRESS]
                    ),
                    ProductionAndonEvent.deleted == 0,
                )
            )
            if existing:
                return
            now = timezone.now()
            db.add(
                ProductionAndonEvent(
                    event_no=FeedingService._doc_no('ANDON'),
                    event_type=AndonEventType.MATERIAL_SHORTAGE,
                    title=title[:200],
                    description=description,
                    occurred_at=now,
                    sla_due_at=now + timedelta(hours=4),
                    priority=priority,
                    status=AndonStatus.OPEN,
                    work_order_id=work_order_id,
                    work_order_operation_id=work_order_operation_id,
                    equipment_id=equipment_id,
                    material_id=material_id,
                    reporter_id=FeedingService._operator_id(),
                )
            )
            await db.flush()
        except OperationalError as exc:
            if not _is_missing_table_error(exc):
                raise

    @staticmethod
    async def _slot_detail(db: AsyncSession, slot: WorkstationFeederSlot) -> FeederSlotDetail:
        from backend.plugin.scheduling.model import Workstation

        ws = await db.scalar(select(Workstation).where(Workstation.id == slot.workstation_id, Workstation.deleted == 0))
        mat = (
            await db.scalar(select(Material).where(Material.id == slot.allowed_material_id, Material.deleted == 0))
            if slot.allowed_material_id
            else None
        )
        active_rem = await db.scalar(
            select(func.coalesce(func.sum(StationMaterialFeeding.remaining_quantity), 0)).where(
                StationMaterialFeeding.feeder_slot_id == slot.id,
                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                StationMaterialFeeding.deleted == 0,
            )
        )
        queued_cnt = await db.scalar(
            select(func.count(StationMaterialFeeding.id)).where(
                StationMaterialFeeding.feeder_slot_id == slot.id,
                StationMaterialFeeding.status == StationFeedingStatus.QUEUED,
                StationMaterialFeeding.deleted == 0,
            )
        )
        detail = FeederSlotDetail.model_validate(slot)
        detail.workstation_code = ws.workstation_code if ws else ''
        detail.workstation_name = ws.workstation_name if ws else ''
        detail.allowed_material_code = mat.material_code if mat else None
        detail.allowed_material_name = mat.material_name if mat else None
        detail.active_remaining_total = _q6(active_rem or 0)
        detail.queued_count = int(queued_cnt or 0)
        return detail

    @staticmethod
    async def _unit_quota(
        db: AsyncSession, order: WorkOrder, operation_id: int, requirement: WorkOrderMaterialRequirement
    ) -> Decimal:
        if not order.planned_quantity or order.planned_quantity <= 0:
            return ZERO
        alloc = await db.scalar(
            select(WorkOrderMaterialAllocation).where(
                WorkOrderMaterialAllocation.requirement_id == requirement.id,
                WorkOrderMaterialAllocation.work_order_operation_id == operation_id,
                WorkOrderMaterialAllocation.deleted == 0,
            )
        )
        planned = Decimal(str(alloc.planned_quantity)) if alloc else Decimal(str(requirement.required_quantity))
        return planned / Decimal(str(order.planned_quantity))

    @staticmethod
    async def _feeding_detail(db: AsyncSession, row: StationMaterialFeeding) -> StationFeedingDetail:
        slot = await db.scalar(select(WorkstationFeederSlot).where(WorkstationFeederSlot.id == row.feeder_slot_id))
        order = await db.scalar(select(WorkOrder).where(WorkOrder.id == row.work_order_id))
        op = await db.scalar(select(WorkOrderOperation).where(WorkOrderOperation.id == row.work_order_operation_id))
        mat = await db.scalar(select(Material).where(Material.id == row.material_id))
        req = await db.scalar(
            select(WorkOrderMaterialRequirement).where(WorkOrderMaterialRequirement.id == row.requirement_id)
        )
        lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == row.lot_id)) if row.lot_id else None
        est_qty: Decimal | None = None
        if order and req:
            quota = await FeedingService._unit_quota(db, order, row.work_order_operation_id, req)
            if quota > 0:
                equiv_rem = Decimal(str(row.remaining_quantity))
                if row.substitute_approval_id:
                    try:
                        from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                        sub = await db.scalar(
                            select(WorkOrderSubstituteApproval).where(
                                WorkOrderSubstituteApproval.id == row.substitute_approval_id
                            )
                        )
                        if sub and sub.conversion_ratio_snapshot > 0:
                            equiv_rem = equiv_rem / Decimal(str(sub.conversion_ratio_snapshot))
                    except OperationalError as exc:
                        if not _is_missing_table_error(exc):
                            raise
                est_qty = _q6(equiv_rem / quota)
        is_low = bool(
            slot
            and slot.low_stock_threshold > 0
            and row.status in (StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED)
            and Decimal(str(row.remaining_quantity)) <= Decimal(str(slot.low_stock_threshold))
        )
        detail = StationFeedingDetail.model_validate(row)
        detail.slot_code = slot.slot_code if slot else ''
        detail.slot_name = slot.slot_name if slot else ''
        detail.work_order_no = order.work_order_no if order else ''
        detail.operation_code = op.operation_code_snapshot if op else ''
        detail.material_code = mat.material_code if mat else ''
        detail.material_name = mat.material_name if mat else ''
        detail.lot_no = lot.lot_no if lot else None
        detail.estimated_producible_qty = est_qty
        detail.is_low_stock = is_low
        return detail

    @staticmethod
    async def _tx_detail(db: AsyncSession, tx: FeedingTransaction) -> FeedingTransactionDetail:
        feeding = await db.scalar(select(StationMaterialFeeding).where(StationMaterialFeeding.id == tx.feeding_id))
        mat = (
            await db.scalar(select(Material).where(Material.id == feeding.material_id)) if feeding else None
        )
        lot = (
            await db.scalar(select(MaterialLot).where(MaterialLot.id == feeding.lot_id))
            if (feeding and feeding.lot_id)
            else None
        )
        detail = FeedingTransactionDetail.model_validate(tx)
        detail.feeding_no = feeding.feeding_no if feeding else ''
        detail.material_code = mat.material_code if mat else ''
        detail.lot_no = lot.lot_no if lot else None
        return detail

    # ---------------- Slot CRUD ----------------

    @staticmethod
    async def list_slots(db: AsyncSession, workstation_id: int | None = None) -> list[FeederSlotDetail]:
        stmt = select(WorkstationFeederSlot).where(WorkstationFeederSlot.deleted == 0)
        if workstation_id is not None:
            stmt = stmt.where(WorkstationFeederSlot.workstation_id == workstation_id)
        rows = (await db.scalars(stmt.order_by(WorkstationFeederSlot.workstation_id, WorkstationFeederSlot.slot_code))).all()
        return [await FeedingService._slot_detail(db, r) for r in rows]

    @staticmethod
    async def create_slot(db: AsyncSession, obj: CreateFeederSlotInput) -> FeederSlotDetail:
        from backend.plugin.scheduling.model import Workstation

        ws = await db.scalar(select(Workstation).where(Workstation.id == obj.workstation_id, Workstation.deleted == 0))
        if not ws:
            raise errors.NotFoundError(msg='WORKSTATION_NOT_FOUND')
        code = obj.slot_code.strip().upper()
        dup = await db.scalar(
            select(WorkstationFeederSlot.id).where(
                WorkstationFeederSlot.workstation_id == obj.workstation_id,
                WorkstationFeederSlot.slot_code == code,
                WorkstationFeederSlot.deleted == 0,
            )
        )
        if dup:
            raise errors.ConflictError(msg='FEEDER_SLOT_CODE_EXISTS')
        if obj.allowed_material_id:
            mat = await db.scalar(select(Material).where(Material.id == obj.allowed_material_id, Material.deleted == 0))
            if not mat:
                raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        if obj.equipment_id:
            from backend.plugin.equipment.model import Equipment

            eq = await db.scalar(select(Equipment).where(Equipment.id == obj.equipment_id, Equipment.deleted == 0))
            if not eq:
                raise errors.NotFoundError(msg='EQUIPMENT_NOT_FOUND')
        slot = WorkstationFeederSlot(
            workstation_id=obj.workstation_id,
            slot_code=code,
            slot_name=obj.slot_name.strip(),
            equipment_id=obj.equipment_id,
            allowed_material_id=obj.allowed_material_id,
            allow_multiple_lots=obj.allow_multiple_lots,
            shortage_policy=obj.shortage_policy,
            low_stock_threshold=_q6(obj.low_stock_threshold),
            remark=obj.remark,
        )
        db.add(slot)
        await db.flush()
        return await FeedingService._slot_detail(db, slot)

    @staticmethod
    async def update_slot(db: AsyncSession, slot_id: int, obj: UpdateFeederSlotInput) -> FeederSlotDetail:
        slot = await db.scalar(
            select(WorkstationFeederSlot)
            .where(WorkstationFeederSlot.id == slot_id, WorkstationFeederSlot.deleted == 0)
            .with_for_update()
        )
        if not slot:
            raise errors.NotFoundError(msg='FEEDER_SLOT_NOT_FOUND')
        data = obj.model_dump(exclude_unset=True)
        if 'allowed_material_id' in data and data['allowed_material_id'] is not None:
            mat = await db.scalar(select(Material).where(Material.id == data['allowed_material_id'], Material.deleted == 0))
            if not mat:
                raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        if 'equipment_id' in data and data['equipment_id'] is not None:
            from backend.plugin.equipment.model import Equipment

            eq = await db.scalar(select(Equipment).where(Equipment.id == data['equipment_id'], Equipment.deleted == 0))
            if not eq:
                raise errors.NotFoundError(msg='EQUIPMENT_NOT_FOUND')
        for k, v in data.items():
            setattr(slot, k, _q6(v) if k == 'low_stock_threshold' and v is not None else v)
        await db.flush()
        return await FeedingService._slot_detail(db, slot)

    # ---------------- 6-Gate Error-Proofing Validator ----------------

    @staticmethod
    async def _check_lot_usable(db: AsyncSession, lot: MaterialLot, expected_material_id: int) -> None:
        if lot.material_id != expected_material_id:
            raise errors.ConflictError(msg='FEEDING_LOT_MATERIAL_MISMATCH')
        if str(getattr(lot.status, 'value', lot.status)) != LotStatus.ACTIVE.value:
            raise errors.ConflictError(msg='FEEDING_LOT_QUALITY_INVALID')
        if str(getattr(lot.quality_status, 'value', lot.quality_status)) != QualityStatus.PASS.value:
            raise errors.ConflictError(msg='FEEDING_LOT_QUALITY_INVALID')
        now_ts = timezone.now()
        if lot.expiry_date is not None:
            exp = lot.expiry_date if lot.expiry_date.tzinfo is not None else lot.expiry_date.replace(tzinfo=now_ts.tzinfo)
            if exp < now_ts:
                raise errors.ConflictError(msg='FEEDING_LOT_EXPIRED')
        try:
            from backend.plugin.inventory.enums import LotHoldStatus
            from backend.plugin.inventory.model.shelf_life import LotQualityHold

            hold_id = await db.scalar(
                select(LotQualityHold.id).where(
                    LotQualityHold.lot_id == lot.id,
                    LotQualityHold.status != LotHoldStatus.RELEASED,
                    LotQualityHold.deleted == 0,
                )
            )
            if hold_id:
                raise errors.ConflictError(msg='FEEDING_LOT_ON_HOLD')
        except (OperationalError, ProgrammingError) as exc:
            if not _is_missing_table_error(exc):
                raise

    @staticmethod
    async def _validate_mount(
        db: AsyncSession,
        obj: FeedingPrecheckInput,
        *,
        lock: bool = False,
        ignore_feeding_id: int | None = None,
    ) -> _MountContext:
        from backend.plugin.scheduling.model import Workstation

        # Gate 5 (slot existence & status)
        slot_stmt = select(WorkstationFeederSlot).where(
            WorkstationFeederSlot.id == obj.feeder_slot_id,
            WorkstationFeederSlot.workstation_id == obj.workstation_id,
            WorkstationFeederSlot.deleted == 0,
        )
        if lock:
            slot_stmt = slot_stmt.with_for_update()
        slot = await db.scalar(slot_stmt)
        if not slot:
            raise errors.NotFoundError(msg='FEEDER_SLOT_NOT_FOUND')
        if slot.status != FeederSlotStatus.ACTIVE:
            raise errors.ConflictError(msg='FEEDING_SLOT_DISABLED')
        if slot.allowed_material_id is not None and slot.allowed_material_id != obj.material_id:
            raise errors.ConflictError(msg='FEEDING_SLOT_MATERIAL_RESTRICTED')

        ws = await db.scalar(select(Workstation).where(Workstation.id == obj.workstation_id, Workstation.deleted == 0))
        if not ws:
            raise errors.NotFoundError(msg='WORKSTATION_NOT_FOUND')

        # Gate 1: Work order, operation & operation-level BOM snapshot matching
        order = await db.scalar(
            select(WorkOrder).where(WorkOrder.id == obj.work_order_id, WorkOrder.deleted == 0)
        )
        if not order or order.status not in (WorkOrderStatus.RELEASED, WorkOrderStatus.IN_PROGRESS):
            raise errors.ConflictError(msg='WORK_ORDER_NOT_EXECUTABLE')

        op = await db.scalar(
            select(WorkOrderOperation).where(
                WorkOrderOperation.id == obj.work_order_operation_id,
                WorkOrderOperation.work_order_id == order.id,
                WorkOrderOperation.deleted == 0,
            )
        )
        if not op:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')
        if op.status in (WorkOrderOperationStatus.COMPLETED, WorkOrderOperationStatus.SKIPPED):
            raise errors.ConflictError(msg='WORK_ORDER_OPERATION_CLOSED')
        if op.work_center_id is not None and ws.work_center_id != op.work_center_id:
            raise errors.ConflictError(msg='FEEDING_WORK_CENTER_MISMATCH')

        req_stmt = select(WorkOrderMaterialRequirement).where(
            WorkOrderMaterialRequirement.id == obj.requirement_id,
            WorkOrderMaterialRequirement.work_order_id == order.id,
            WorkOrderMaterialRequirement.deleted == 0,
        )
        if lock:
            req_stmt = req_stmt.with_for_update()
        req = await db.scalar(req_stmt)
        if not req:
            raise errors.NotFoundError(msg='WORK_ORDER_REQUIREMENT_NOT_FOUND')

        alloc_count = await db.scalar(
            select(func.count(WorkOrderMaterialAllocation.id)).where(
                WorkOrderMaterialAllocation.requirement_id == req.id,
                WorkOrderMaterialAllocation.deleted == 0,
            )
        )
        if alloc_count:
            hit = await db.scalar(
                select(WorkOrderMaterialAllocation.id).where(
                    WorkOrderMaterialAllocation.requirement_id == req.id,
                    WorkOrderMaterialAllocation.work_order_operation_id == op.id,
                    WorkOrderMaterialAllocation.deleted == 0,
                )
            )
            if not hit:
                raise errors.ConflictError(msg='FEEDING_OPERATION_BOM_MISMATCH')
        elif req.work_order_operation_id not in (None, op.id):
            raise errors.ConflictError(msg='FEEDING_OPERATION_BOM_MISMATCH')

        # Gate 2: Substitute material approval & quota
        is_sub = obj.material_id != req.material_id
        sub_approval = None
        conv_ratio = Decimal('1')
        if is_sub:
            try:
                from backend.plugin.bom.enums import WorkOrderSubstituteStatus
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                sub_stmt = select(WorkOrderSubstituteApproval).where(
                    WorkOrderSubstituteApproval.work_order_id == order.id,
                    WorkOrderSubstituteApproval.requirement_id == req.id,
                    WorkOrderSubstituteApproval.substitute_material_id == obj.material_id,
                    WorkOrderSubstituteApproval.deleted == 0,
                )
                if obj.substitute_approval_id is not None:
                    sub_stmt = sub_stmt.where(WorkOrderSubstituteApproval.id == obj.substitute_approval_id)
                if lock:
                    sub_stmt = sub_stmt.with_for_update()
                sub_approval = await db.scalar(sub_stmt)
            except OperationalError as exc:
                if _is_missing_table_error(exc):
                    sub_approval = None
                else:
                    raise
            if (
                sub_approval is None
                or str(getattr(sub_approval.status, 'value', sub_approval.status))
                != WorkOrderSubstituteStatus.ACTIVE.value
            ):
                raise errors.ConflictError(msg='FEEDING_SUBSTITUTE_NOT_APPROVED')
            mounted_sub_stmt = select(func.coalesce(func.sum(StationMaterialFeeding.remaining_quantity), 0)).where(
                StationMaterialFeeding.substitute_approval_id == sub_approval.id,
                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                StationMaterialFeeding.deleted == 0,
            )
            if ignore_feeding_id is not None:
                mounted_sub_stmt = mounted_sub_stmt.where(StationMaterialFeeding.id != ignore_feeding_id)
            mounted_sub = _q6(await db.scalar(mounted_sub_stmt) or 0)
            already_consumed = _q6(sub_approval.consumed_substitute_quantity)
            if already_consumed + mounted_sub + _q6(obj.loaded_quantity) > _q6(sub_approval.approved_substitute_quantity):
                raise errors.ConflictError(msg='FEEDING_SUBSTITUTE_QUOTA_EXCEEDED')
            conv_ratio = _q6(sub_approval.conversion_ratio_snapshot)

        # Gate 3: Lot material, quality status, expiry & active quality hold
        lot: MaterialLot | None = None
        if obj.lot_id is not None:
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == obj.lot_id, MaterialLot.deleted == 0))
            if not lot:
                raise errors.NotFoundError(msg='LOT_NOT_FOUND')
        elif obj.lot_no and obj.lot_no.strip():
            lot = await db.scalar(
                select(MaterialLot).where(
                    MaterialLot.lot_no == obj.lot_no.strip().upper(), MaterialLot.deleted == 0
                )
            )
            if not lot:
                raise errors.NotFoundError(msg='LOT_NOT_FOUND')

        if lot is not None:
            await FeedingService._check_lot_usable(db, lot, obj.material_id)

        # Gate 4: Source available quantity conservation
        issue_line: MaterialIssueLine | None = None
        available_qty = ZERO
        if obj.source_mode == FeedingSourceMode.ISSUE_LINE:
            if obj.issue_line_id is None:
                raise errors.RequestError(msg='FEEDING_ISSUE_LINE_REQUIRED')
            il_stmt = select(MaterialIssueLine).where(
                MaterialIssueLine.id == obj.issue_line_id,
                MaterialIssueLine.requirement_id == req.id,
                MaterialIssueLine.deleted == 0,
            )
            if lock:
                il_stmt = il_stmt.with_for_update()
            issue_line = await db.scalar(il_stmt)
            if not issue_line:
                raise errors.NotFoundError(msg='MATERIAL_ISSUE_LINE_NOT_FOUND')
            if issue_line.material_id != obj.material_id:
                raise errors.ConflictError(msg='FEEDING_OPERATION_BOM_MISMATCH')
            if lot is not None and issue_line.lot_id is not None and issue_line.lot_id != lot.id:
                raise errors.ConflictError(msg='FEEDING_LOT_MATERIAL_MISMATCH')
            if lot is None and issue_line.lot_id is not None:
                lot = await db.scalar(
                    select(MaterialLot).where(MaterialLot.id == issue_line.lot_id, MaterialLot.deleted == 0)
                )
                if lot is not None:
                    await FeedingService._check_lot_usable(db, lot, obj.material_id)
            direct_consumed = _q6(
                await db.scalar(
                    select(func.coalesce(func.sum(MaterialConsumption.quantity), 0)).where(
                        MaterialConsumption.issue_line_id == issue_line.id,
                        MaterialConsumption.feeding_id.is_(None),
                        MaterialConsumption.deleted == 0,
                    )
                )
                or 0
            )
            feeding_consumed = _q6(
                await db.scalar(
                    select(func.coalesce(func.sum(StationMaterialFeeding.consumed_quantity), 0)).where(
                        StationMaterialFeeding.issue_line_id == issue_line.id,
                        StationMaterialFeeding.deleted == 0,
                    )
                )
                or 0
            )
            mounted_stmt = select(func.coalesce(func.sum(StationMaterialFeeding.remaining_quantity), 0)).where(
                StationMaterialFeeding.issue_line_id == issue_line.id,
                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                StationMaterialFeeding.deleted == 0,
            )
            if ignore_feeding_id is not None:
                mounted_stmt = mounted_stmt.where(StationMaterialFeeding.id != ignore_feeding_id)
            currently_mounted = _q6(await db.scalar(mounted_stmt) or 0)
            available_qty = _q6(
                Decimal(str(issue_line.quantity))
                - Decimal(str(issue_line.returned_quantity))
                - direct_consumed
                - feeding_consumed
                - currently_mounted
            )
            if _q6(obj.loaded_quantity) > available_qty:
                raise errors.ConflictError(msg='FEEDING_QTY_EXCEEDS_AVAILABLE_SOURCE')
        else:
            # LINE_SIDE_STOCK
            if obj.line_side_location_id is None:
                raise errors.RequestError(msg='FEEDING_LINE_SIDE_LOCATION_REQUIRED')
            from backend.plugin.erp_kernel.enums import LocationKind
            from backend.plugin.erp_kernel.model import KernelLocation, KernelStockWipBalance

            mat = await db.scalar(select(Material).where(Material.id == obj.material_id, Material.deleted == 0))
            if not mat:
                raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
            loc = await db.scalar(
                select(KernelLocation).where(
                    KernelLocation.id == obj.line_side_location_id,
                    KernelLocation.deleted == 0,
                )
            )
            if not loc or loc.location_kind != LocationKind.LINE_SIDE.value:
                raise errors.ConflictError(msg='FEEDING_LINE_SIDE_LOCATION_INVALID')
            lot_key = (lot.lot_no.strip().upper() if lot is not None else '')
            bal_stmt = select(KernelStockWipBalance).where(
                KernelStockWipBalance.org_id == loc.org_id,
                KernelStockWipBalance.location_id == loc.id,
                KernelStockWipBalance.material_code == mat.material_code.strip().upper(),
                KernelStockWipBalance.lot_no == lot_key,
                KernelStockWipBalance.deleted == 0,
            )
            if lock:
                bal_stmt = bal_stmt.with_for_update()
            bal = await db.scalar(bal_stmt)
            bal_qty = _q6(bal.quantity) if bal else ZERO
            mounted_ls_stmt = select(func.coalesce(func.sum(StationMaterialFeeding.remaining_quantity), 0)).where(
                StationMaterialFeeding.line_side_location_id == loc.id,
                StationMaterialFeeding.material_id == obj.material_id,
                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                StationMaterialFeeding.deleted == 0,
            )
            if lot is not None:
                mounted_ls_stmt = mounted_ls_stmt.where(StationMaterialFeeding.lot_id == lot.id)
            else:
                mounted_ls_stmt = mounted_ls_stmt.where(StationMaterialFeeding.lot_id.is_(None))
            if ignore_feeding_id is not None:
                mounted_ls_stmt = mounted_ls_stmt.where(StationMaterialFeeding.id != ignore_feeding_id)
            already_mounted_ls = _q6(await db.scalar(mounted_ls_stmt) or 0)
            available_qty = _q6(bal_qty - already_mounted_ls)
            if _q6(obj.loaded_quantity) > available_qty:
                raise errors.ConflictError(msg='FEEDING_QTY_EXCEEDS_AVAILABLE_SOURCE')

        # Gate 5 (occupancy & queueing policy)
        active_stmt = select(StationMaterialFeeding.id).where(
            StationMaterialFeeding.feeder_slot_id == slot.id,
            StationMaterialFeeding.status == StationFeedingStatus.ACTIVE,
            StationMaterialFeeding.deleted == 0,
        )
        if ignore_feeding_id is not None:
            active_stmt = active_stmt.where(StationMaterialFeeding.id != ignore_feeding_id)
        existing_active = await db.scalar(active_stmt)
        if existing_active and not slot.allow_multiple_lots:
            raise errors.ConflictError(msg='FEEDING_SLOT_OCCUPIED')
        will_queue = bool(existing_active)

        # Gate 6: Duplicate carrier barcode guard (serialize concurrent cross-slot mounts via material row lock)
        barcode = obj.carrier_barcode.strip().upper() if obj.carrier_barcode and obj.carrier_barcode.strip() else None
        if barcode:
            if lock:
                await db.scalar(
                    select(Material.id)
                    .where(Material.id == obj.material_id, Material.deleted == 0)
                    .with_for_update()
                )
            dup_bc_stmt = select(StationMaterialFeeding.id).where(
                StationMaterialFeeding.carrier_barcode == barcode,
                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                StationMaterialFeeding.deleted == 0,
            )
            if ignore_feeding_id is not None:
                dup_bc_stmt = dup_bc_stmt.where(StationMaterialFeeding.id != ignore_feeding_id)
            if await db.scalar(dup_bc_stmt):
                raise errors.ConflictError(msg='FEEDING_CARRIER_ALREADY_MOUNTED')

        return _MountContext(
            slot=slot,
            order=order,
            operation=op,
            requirement=req,
            lot=lot,
            issue_line=issue_line,
            sub_approval=sub_approval,
            is_substitute=is_sub,
            conversion_ratio=conv_ratio,
            available_source_qty=available_qty,
            will_queue=will_queue,
        )

    @staticmethod
    async def precheck(db: AsyncSession, obj: FeedingPrecheckInput) -> FeedingPrecheckResult:
        try:
            ctx_res = await FeedingService._validate_mount(db, obj, lock=False)
            return FeedingPrecheckResult(
                passed=True,
                message='OK',
                available_source_quantity=ctx_res.available_source_qty,
                is_substitute=ctx_res.is_substitute,
                conversion_ratio=ctx_res.conversion_ratio,
                resolved_lot_id=ctx_res.lot.id if ctx_res.lot else None,
                resolved_substitute_approval_id=(
                    ctx_res.sub_approval.id if ctx_res.sub_approval is not None else None
                ),
                will_queue=ctx_res.will_queue,
            )
        except (errors.ConflictError, errors.NotFoundError, errors.RequestError) as exc:
            return FeedingPrecheckResult(
                passed=False,
                error_code=str(exc.msg),
                message=str(exc.msg),
            )

    @staticmethod
    async def _create_feeding_from_ctx(
        db: AsyncSession,
        obj: LoadFeedingInput,
        ctx_res: _MountContext,
        *,
        tx_type: FeedingTxType = FeedingTxType.LOAD,
        related_feeding_id: int | None = None,
        stock_transaction_id: int | None = None,
        idempotency_key: str | None = None,
    ) -> StationMaterialFeeding:
        now = timezone.now()
        barcode = obj.carrier_barcode.strip().upper() if obj.carrier_barcode and obj.carrier_barcode.strip() else None
        seq = await FeedingService._next_fifo_seq(db, ctx_res.slot.id, ctx_res.requirement.id)
        qty = _q6(obj.loaded_quantity)
        feeding = StationMaterialFeeding(
            feeding_no=(obj.feeding_no or FeedingService._doc_no('FD')).upper(),
            workstation_id=obj.workstation_id,
            feeder_slot_id=ctx_res.slot.id,
            work_order_id=ctx_res.order.id,
            work_order_operation_id=ctx_res.operation.id,
            requirement_id=ctx_res.requirement.id,
            material_id=obj.material_id,
            source_mode=obj.source_mode,
            loaded_quantity=qty,
            remaining_quantity=qty,
            fifo_seq=seq,
            loaded_at=now,
            status=StationFeedingStatus.QUEUED if ctx_res.will_queue else StationFeedingStatus.ACTIVE,
            issue_line_id=ctx_res.issue_line.id if ctx_res.issue_line else None,
            line_side_location_id=obj.line_side_location_id if obj.source_mode == FeedingSourceMode.LINE_SIDE_STOCK else None,
            lot_id=ctx_res.lot.id if ctx_res.lot else None,
            substitute_approval_id=(ctx_res.sub_approval.id if ctx_res.sub_approval is not None else None),
            carrier_barcode=barcode,
            loaded_by=FeedingService._operator_id(),
            remark=obj.remark,
        )
        db.add(feeding)
        await db.flush()
        idem = (idempotency_key or obj.idempotency_key or f'FEED_LOAD:{feeding.id}:{tx_type.value}').strip()
        db.add(
            FeedingTransaction(
                tx_no=FeedingService._doc_no('FTX'),
                feeding_id=feeding.id,
                tx_type=tx_type,
                quantity_delta=qty,
                before_remaining=ZERO,
                after_remaining=qty,
                idempotency_key=idem,
                occurred_at=now,
                stock_transaction_id=stock_transaction_id,
                related_feeding_id=related_feeding_id,
                operator_id=FeedingService._operator_id(),
                remark=obj.remark,
            )
        )
        await db.flush()
        return feeding

    @staticmethod
    async def load(db: AsyncSession, obj: LoadFeedingInput) -> StationFeedingDetail:
        if obj.idempotency_key and obj.idempotency_key.strip():
            key = obj.idempotency_key.strip()
            existing_tx = await db.scalar(
                select(FeedingTransaction).where(
                    FeedingTransaction.idempotency_key == key, FeedingTransaction.deleted == 0
                )
            )
            if existing_tx:
                feeding = await db.scalar(
                    select(StationMaterialFeeding).where(StationMaterialFeeding.id == existing_tx.feeding_id)
                )
                if feeding:
                    return await FeedingService._feeding_detail(db, feeding)
        ctx_res = await FeedingService._validate_mount(db, obj, lock=True)
        feeding = await FeedingService._create_feeding_from_ctx(db, obj, ctx_res)
        return await FeedingService._feeding_detail(db, feeding)

    @staticmethod
    async def _promote_next_queued(db: AsyncSession, feeder_slot_id: int) -> None:
        has_active = await db.scalar(
            select(StationMaterialFeeding.id).where(
                StationMaterialFeeding.feeder_slot_id == feeder_slot_id,
                StationMaterialFeeding.status == StationFeedingStatus.ACTIVE,
                StationMaterialFeeding.deleted == 0,
            )
        )
        if has_active:
            return
        nxt = await db.scalar(
            select(StationMaterialFeeding)
            .where(
                StationMaterialFeeding.feeder_slot_id == feeder_slot_id,
                StationMaterialFeeding.status == StationFeedingStatus.QUEUED,
                StationMaterialFeeding.remaining_quantity > 0,
                StationMaterialFeeding.deleted == 0,
            )
            .order_by(StationMaterialFeeding.fifo_seq.asc(), StationMaterialFeeding.id.asc())
            .with_for_update()
            .limit(1)
        )
        if nxt:
            nxt.status = StationFeedingStatus.ACTIVE

    # ---------------- Unload / Adjust / Splice / Transfer ----------------

    @staticmethod
    async def _unload_internal(
        db: AsyncSession,
        feeding: StationMaterialFeeding,
        unload_qty: Decimal,
        *,
        create_return_doc: bool = False,
        reason_code: str | None = 'MANUAL_UNLOAD',
        tx_type: FeedingTxType = FeedingTxType.UNLOAD,
        related_feeding_id: int | None = None,
        idempotency_key: str | None = None,
        remark: str | None = None,
    ) -> tuple[StationMaterialFeeding, str | None, int | None]:
        qty = _q6(unload_qty)
        if qty <= 0 or qty > _q6(feeding.remaining_quantity):
            raise errors.ConflictError(msg='FEEDING_UNLOAD_EXCEEDS_REMAINING')
        before = _q6(feeding.remaining_quantity)
        after = _q6(before - qty)
        feeding.unloaded_quantity = _q6(Decimal(str(feeding.unloaded_quantity)) + qty)
        feeding.remaining_quantity = after
        now = timezone.now()
        if after == 0:
            feeding.status = StationFeedingStatus.UNLOADED
            feeding.unloaded_at = now
        return_no: str | None = None
        stock_tx_id: int | None = None
        if create_return_doc and feeding.source_mode == FeedingSourceMode.ISSUE_LINE and feeding.issue_line_id:
            from backend.plugin.production.schema.production import CreateMaterialReturn, MaterialReturnLineConfig
            from backend.plugin.production.service.production_service import production_service

            ret_doc = await production_service.return_material(
                db,
                CreateMaterialReturn(
                    work_order_id=feeding.work_order_id,
                    remark=remark or f'Unload from {feeding.feeding_no}',
                    lines=[MaterialReturnLineConfig(issue_line_id=feeding.issue_line_id, quantity=qty)],
                ),
            )
            return_no = ret_doc.return_no
            from backend.plugin.production.model import MaterialReturnLine

            rl = await db.scalar(
                select(MaterialReturnLine).where(MaterialReturnLine.return_id == ret_doc.id).limit(1)
            )
            stock_tx_id = rl.stock_transaction_id if rl else None

        idem = (idempotency_key or f'FEED_UNLOAD:{feeding.id}:{tx_type.value}:{uuid4().hex[:8]}').strip()
        db.add(
            FeedingTransaction(
                tx_no=FeedingService._doc_no('FTX'),
                feeding_id=feeding.id,
                tx_type=tx_type,
                quantity_delta=-qty,
                before_remaining=before,
                after_remaining=after,
                idempotency_key=idem,
                occurred_at=now,
                stock_transaction_id=stock_tx_id,
                related_feeding_id=related_feeding_id,
                reason_code=reason_code,
                operator_id=FeedingService._operator_id(),
                remark=remark,
            )
        )
        await db.flush()
        if after == 0:
            await FeedingService._promote_next_queued(db, feeding.feeder_slot_id)
        return feeding, return_no, stock_tx_id

    @staticmethod
    async def unload(db: AsyncSession, feeding_id: int, obj: UnloadFeedingInput) -> StationFeedingDetail:
        if obj.idempotency_key and obj.idempotency_key.strip():
            existing_tx = await db.scalar(
                select(FeedingTransaction).where(
                    FeedingTransaction.idempotency_key == obj.idempotency_key.strip(),
                    FeedingTransaction.deleted == 0,
                )
            )
            if existing_tx:
                feeding = await db.scalar(
                    select(StationMaterialFeeding).where(StationMaterialFeeding.id == existing_tx.feeding_id)
                )
                if feeding:
                    return await FeedingService._feeding_detail(db, feeding)
        feeding = await db.scalar(
            select(StationMaterialFeeding)
            .where(StationMaterialFeeding.id == feeding_id, StationMaterialFeeding.deleted == 0)
            .with_for_update()
        )
        if not feeding:
            raise errors.NotFoundError(msg='FEEDING_NOT_FOUND')
        if feeding.status not in (StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED):
            raise errors.ConflictError(msg='FEEDING_NOT_ACTIVE')
        await FeedingService._unload_internal(
            db,
            feeding,
            obj.unload_quantity,
            create_return_doc=obj.create_return_doc,
            reason_code=obj.reason_code,
            idempotency_key=obj.idempotency_key,
            remark=obj.remark,
        )
        return await FeedingService._feeding_detail(db, feeding)

    @staticmethod
    async def adjust(db: AsyncSession, feeding_id: int, obj: AdjustFeedingInput) -> StationFeedingDetail:
        if obj.quantity_delta == 0:
            raise errors.RequestError(msg='FEEDING_ADJUST_DELTA_ZERO')
        if obj.idempotency_key and obj.idempotency_key.strip():
            existing_tx = await db.scalar(
                select(FeedingTransaction).where(
                    FeedingTransaction.idempotency_key == obj.idempotency_key.strip(),
                    FeedingTransaction.deleted == 0,
                )
            )
            if existing_tx:
                feeding = await db.scalar(
                    select(StationMaterialFeeding).where(StationMaterialFeeding.id == existing_tx.feeding_id)
                )
                if feeding:
                    return await FeedingService._feeding_detail(db, feeding)
        feeding = await db.scalar(
            select(StationMaterialFeeding)
            .where(StationMaterialFeeding.id == feeding_id, StationMaterialFeeding.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not feeding:
            raise errors.NotFoundError(msg='FEEDING_NOT_FOUND')
        if feeding.status == StationFeedingStatus.UNLOADED:
            raise errors.ConflictError(msg='FEEDING_NOT_ACTIVE')
        delta = _q6(obj.quantity_delta)
        before = _q6(feeding.remaining_quantity)
        after = _q6(before + delta)
        if after < 0:
            raise errors.ConflictError(msg='FEEDING_ADJUST_NEGATIVE_REMAINING')
        if delta > 0:
            # Enforce Gate 2 (substitute quota) & Gate 4 (source availability) on positive adjustment.
            if feeding.substitute_approval_id is not None:
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                sub = await db.scalar(
                    select(WorkOrderSubstituteApproval)
                    .where(WorkOrderSubstituteApproval.id == feeding.substitute_approval_id)
                    .with_for_update()
                )
                if sub is not None:
                    mounted_sub = _q6(
                        await db.scalar(
                            select(func.coalesce(func.sum(StationMaterialFeeding.remaining_quantity), 0)).where(
                                StationMaterialFeeding.substitute_approval_id == sub.id,
                                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                                StationMaterialFeeding.deleted == 0,
                            )
                        )
                        or 0
                    )
                    if _q6(sub.consumed_substitute_quantity) + mounted_sub + delta > _q6(sub.approved_substitute_quantity):
                        raise errors.ConflictError(msg='FEEDING_SUBSTITUTE_QUOTA_EXCEEDED')
            feeding.loaded_quantity = _q6(Decimal(str(feeding.loaded_quantity)) + delta)
        else:
            feeding.consumed_quantity = _q6(Decimal(str(feeding.consumed_quantity)) + abs(delta))
            if feeding.substitute_approval_id is not None:
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                sub = await db.scalar(
                    select(WorkOrderSubstituteApproval)
                    .where(WorkOrderSubstituteApproval.id == feeding.substitute_approval_id)
                    .with_for_update()
                )
                if sub is not None:
                    sub.consumed_substitute_quantity = _q6(Decimal(str(sub.consumed_substitute_quantity)) + abs(delta))
        feeding.remaining_quantity = after
        now = timezone.now()
        if after == 0 and feeding.status in (StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED):
            feeding.status = StationFeedingStatus.DEPLETED
            feeding.depleted_at = now
        elif after > 0 and feeding.status == StationFeedingStatus.DEPLETED:
            has_active = await db.scalar(
                select(StationMaterialFeeding.id).where(
                    StationMaterialFeeding.feeder_slot_id == feeding.feeder_slot_id,
                    StationMaterialFeeding.status == StationFeedingStatus.ACTIVE,
                    StationMaterialFeeding.id != feeding.id,
                    StationMaterialFeeding.deleted == 0,
                )
            )
            feeding.status = StationFeedingStatus.QUEUED if has_active else StationFeedingStatus.ACTIVE
            feeding.depleted_at = None
        idem = (obj.idempotency_key or f'FEED_ADJ:{feeding.id}:{uuid4().hex[:8]}').strip()
        db.add(
            FeedingTransaction(
                tx_no=FeedingService._doc_no('FTX'),
                feeding_id=feeding.id,
                tx_type=FeedingTxType.MANUAL_ADJUST,
                quantity_delta=delta,
                before_remaining=before,
                after_remaining=after,
                idempotency_key=idem,
                occurred_at=now,
                reason_code=obj.reason_code.strip().upper(),
                operator_id=FeedingService._operator_id(),
                remark=obj.remark,
            )
        )
        await db.flush()
        if after == 0:
            await FeedingService._promote_next_queued(db, feeding.feeder_slot_id)
        return await FeedingService._feeding_detail(db, feeding)

    @staticmethod
    async def override_shortage(
        db: AsyncSession, feeding_id: int, obj: OverrideFeedingShortageInput
    ) -> StationFeedingDetail:
        """Supervisor SoD override switching slot shortage_policy with immutable audit trail."""
        reason = obj.reason_code.strip().upper()
        if len(reason) < 3:
            raise errors.RequestError(msg='FEEDING_OVERRIDE_REASON_REQUIRED')
        feeding = await db.scalar(
            select(StationMaterialFeeding)
            .where(StationMaterialFeeding.id == feeding_id, StationMaterialFeeding.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not feeding:
            raise errors.NotFoundError(msg='FEEDING_NOT_FOUND')
        op_id = FeedingService._operator_id()
        if op_id is not None and feeding.loaded_by is not None and op_id == feeding.loaded_by:
            raise errors.ConflictError(msg='FEEDING_OVERRIDE_SOD_VIOLATION')
        slot = await db.scalar(
            select(WorkstationFeederSlot)
            .where(WorkstationFeederSlot.id == feeding.feeder_slot_id, WorkstationFeederSlot.deleted == 0)
            .with_for_update()
        )
        if not slot:
            raise errors.NotFoundError(msg='FEEDER_SLOT_NOT_FOUND')
        prev_policy = str(getattr(slot.shortage_policy, 'value', slot.shortage_policy))
        slot.shortage_policy = obj.temporary_policy
        now = timezone.now()
        db.add(
            FeedingTransaction(
                tx_no=FeedingService._doc_no('FTX'),
                feeding_id=feeding.id,
                tx_type=FeedingTxType.MANUAL_ADJUST,
                quantity_delta=ZERO,
                before_remaining=_q6(feeding.remaining_quantity),
                after_remaining=_q6(feeding.remaining_quantity),
                idempotency_key=f'OVERRIDE:{feeding.id}:{uuid4().hex[:10]}',
                occurred_at=now,
                reason_code=f'OVERRIDE:{reason}'[:60],
                operator_id=op_id,
                remark=obj.remark or f'Policy {prev_policy} -> {getattr(obj.temporary_policy, "value", obj.temporary_policy)}',
            )
        )
        await db.flush()
        return await FeedingService._feeding_detail(db, feeding)

    @staticmethod
    async def splice(db: AsyncSession, feeding_id: int, obj: SpliceFeedingInput) -> StationFeedingDetail:
        if obj.idempotency_key and obj.idempotency_key.strip():
            existing_tx = await db.scalar(
                select(FeedingTransaction).where(
                    FeedingTransaction.idempotency_key == obj.idempotency_key.strip(),
                    FeedingTransaction.deleted == 0,
                )
            )
            if existing_tx:
                replay_row = await db.scalar(
                    select(StationMaterialFeeding).where(StationMaterialFeeding.id == existing_tx.feeding_id)
                )
                if replay_row:
                    return await FeedingService._feeding_detail(db, replay_row)
        old = await db.scalar(
            select(StationMaterialFeeding)
            .where(StationMaterialFeeding.id == feeding_id, StationMaterialFeeding.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not old:
            raise errors.NotFoundError(msg='FEEDING_NOT_FOUND')
        if old.status not in (StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED):
            raise errors.ConflictError(msg='FEEDING_NOT_ACTIVE')
        now = timezone.now()
        residual = _q6(old.remaining_quantity)
        if residual > 0:
            if obj.residual_action == SpliceResidualAction.SCRAP:
                old.consumed_quantity = _q6(Decimal(str(old.consumed_quantity)) + residual)
                old.remaining_quantity = ZERO
                old.status = StationFeedingStatus.DEPLETED
                old.depleted_at = now
                db.add(
                    FeedingTransaction(
                        tx_no=FeedingService._doc_no('FTX'),
                        feeding_id=old.id,
                        tx_type=FeedingTxType.MANUAL_ADJUST,
                        quantity_delta=-residual,
                        before_remaining=residual,
                        after_remaining=ZERO,
                        idempotency_key=f'SPLICE_RES:{old.id}:{uuid4().hex[:8]}',
                        occurred_at=now,
                        reason_code=(obj.reason_code or 'SPLICE_SCRAP').upper(),
                        operator_id=FeedingService._operator_id(),
                        remark=obj.remark,
                    )
                )
            elif obj.residual_action == SpliceResidualAction.UNLOAD:
                await FeedingService._unload_internal(
                    db,
                    old,
                    residual,
                    create_return_doc=obj.create_return_doc,
                    reason_code=(obj.reason_code or 'SPLICE_UNLOAD').upper(),
                    tx_type=FeedingTxType.UNLOAD,
                    remark=obj.remark,
                )
            else:
                # ZERO: treat tiny residual as consumed/zeroed upon splice
                old.consumed_quantity = _q6(Decimal(str(old.consumed_quantity)) + residual)
                old.remaining_quantity = ZERO
                old.status = StationFeedingStatus.DEPLETED
                old.depleted_at = now
                db.add(
                    FeedingTransaction(
                        tx_no=FeedingService._doc_no('FTX'),
                        feeding_id=old.id,
                        tx_type=FeedingTxType.MANUAL_ADJUST,
                        quantity_delta=-residual,
                        before_remaining=residual,
                        after_remaining=ZERO,
                        idempotency_key=f'SPLICE_ZERO:{old.id}:{uuid4().hex[:8]}',
                        occurred_at=now,
                        reason_code=(obj.reason_code or 'SPLICE_ZERO').upper(),
                        operator_id=FeedingService._operator_id(),
                        remark=obj.remark,
                    )
                )
            await db.flush()

        load_obj = LoadFeedingInput(
            workstation_id=old.workstation_id,
            feeder_slot_id=old.feeder_slot_id,
            work_order_id=old.work_order_id,
            work_order_operation_id=old.work_order_operation_id,
            requirement_id=old.requirement_id,
            material_id=obj.new_material_id,
            source_mode=obj.new_source_mode,
            loaded_quantity=obj.new_loaded_quantity,
            issue_line_id=obj.new_issue_line_id,
            line_side_location_id=obj.new_line_side_location_id,
            lot_id=obj.new_lot_id,
            lot_no=obj.new_lot_no,
            substitute_approval_id=obj.new_substitute_approval_id,
            carrier_barcode=obj.new_carrier_barcode,
            idempotency_key=obj.idempotency_key,
            remark=obj.remark or f'Spliced from {old.feeding_no}',
        )
        ctx_res = await FeedingService._validate_mount(db, load_obj, lock=True)
        new_feeding = await FeedingService._create_feeding_from_ctx(
            db,
            load_obj,
            ctx_res,
            tx_type=FeedingTxType.SPLICE,
            related_feeding_id=old.id,
            idempotency_key=obj.idempotency_key,
        )
        db.add(
            FeedingTransaction(
                tx_no=FeedingService._doc_no('FTX'),
                feeding_id=old.id,
                tx_type=FeedingTxType.SPLICE,
                quantity_delta=ZERO,
                before_remaining=old.remaining_quantity,
                after_remaining=old.remaining_quantity,
                idempotency_key=f'SPLICE_LINK:{old.id}:{new_feeding.id}',
                occurred_at=now,
                related_feeding_id=new_feeding.id,
                reason_code='SPLICE_REPLACED',
                operator_id=FeedingService._operator_id(),
                remark=f'Replaced by {new_feeding.feeding_no}',
            )
        )
        await db.flush()
        return await FeedingService._feeding_detail(db, new_feeding)

    @staticmethod
    async def transfer(db: AsyncSession, feeding_id: int, obj: TransferFeedingInput) -> TransferFeedingResult:
        if obj.idempotency_key and obj.idempotency_key.strip():
            existing_tx = await db.scalar(
                select(FeedingTransaction).where(
                    FeedingTransaction.idempotency_key == obj.idempotency_key.strip(),
                    FeedingTransaction.deleted == 0,
                )
            )
            if existing_tx and existing_tx.related_feeding_id is not None:
                tgt_row = await db.scalar(
                    select(StationMaterialFeeding).where(StationMaterialFeeding.id == existing_tx.feeding_id)
                )
                src_row = await db.scalar(
                    select(StationMaterialFeeding).where(StationMaterialFeeding.id == existing_tx.related_feeding_id)
                )
                if src_row and tgt_row:
                    return TransferFeedingResult(
                        source_feeding=await FeedingService._feeding_detail(db, src_row),
                        target_feeding=await FeedingService._feeding_detail(db, tgt_row),
                    )
        src = await db.scalar(
            select(StationMaterialFeeding)
            .where(StationMaterialFeeding.id == feeding_id, StationMaterialFeeding.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not src:
            raise errors.NotFoundError(msg='FEEDING_NOT_FOUND')
        if src.status not in (StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED):
            raise errors.ConflictError(msg='FEEDING_NOT_ACTIVE')
        if src.work_order_id == obj.target_work_order_id:
            raise errors.ConflictError(msg='FEEDING_TRANSFER_SAME_WORK_ORDER')
        qty = _q6(obj.transfer_quantity)
        if qty > _q6(src.remaining_quantity):
            raise errors.ConflictError(msg='FEEDING_UNLOAD_EXCEEDS_REMAINING')

        return_no: str | None = None
        issue_no: str | None = None
        new_issue_line_id: int | None = None
        ret_stock_tx_id: int | None = None
        iss_stock_tx_id: int | None = None

        if src.source_mode == FeedingSourceMode.ISSUE_LINE:
            if not src.issue_line_id:
                raise errors.ConflictError(msg='FEEDING_ISSUE_LINE_REQUIRED')
            orig_il = await db.scalar(select(MaterialIssueLine).where(MaterialIssueLine.id == src.issue_line_id))
            if not orig_il:
                raise errors.NotFoundError(msg='MATERIAL_ISSUE_LINE_NOT_FOUND')
            from backend.plugin.production.schema.production import (
                CreateMaterialIssue,
                CreateMaterialReturn,
                MaterialIssueLineConfig,
                MaterialReturnLineConfig,
            )
            from backend.plugin.production.service.production_service import production_service

            # Step 1: Close source remaining via 262 return on old work order
            src, return_no, ret_stock_tx_id = await FeedingService._unload_internal(
                db,
                src,
                qty,
                create_return_doc=True,
                reason_code='CROSS_WO_TRANSFER_OUT',
                tx_type=FeedingTxType.TRANSFER_OUT,
                remark=obj.remark or f'Transfer to WO #{obj.target_work_order_id}',
            )
            # Step 2: Post 261 issue on target work order from original (or specified) warehouse/location
            wh_id = obj.source_warehouse_id or orig_il.warehouse_id
            loc_id = obj.source_location_id or orig_il.location_id
            iss_doc = await production_service.issue_material(
                db,
                CreateMaterialIssue(
                    work_order_id=obj.target_work_order_id,
                    remark=obj.remark or f'Transfer from {src.feeding_no} (return {return_no})',
                    lines=[
                        MaterialIssueLineConfig(
                            requirement_id=obj.target_requirement_id,
                            lot_id=src.lot_id,
                            warehouse_id=wh_id,
                            location_id=loc_id,
                            quantity=qty,
                            substitute_approval_id=obj.target_substitute_approval_id,
                        )
                    ],
                ),
            )
            issue_no = iss_doc.issue_no
            new_issue_line_id = iss_doc.lines[0].id
            iss_stock_tx_id = iss_doc.lines[0].stock_transaction_id
        else:
            src, _, _ = await FeedingService._unload_internal(
                db,
                src,
                qty,
                create_return_doc=False,
                reason_code='CROSS_WO_TRANSFER_OUT',
                tx_type=FeedingTxType.TRANSFER_OUT,
                remark=obj.remark or f'Transfer to WO #{obj.target_work_order_id}',
            )

        target_load = LoadFeedingInput(
            workstation_id=obj.target_workstation_id,
            feeder_slot_id=obj.target_feeder_slot_id,
            work_order_id=obj.target_work_order_id,
            work_order_operation_id=obj.target_work_order_operation_id,
            requirement_id=obj.target_requirement_id,
            material_id=src.material_id,
            source_mode=src.source_mode,
            loaded_quantity=qty,
            issue_line_id=new_issue_line_id,
            line_side_location_id=src.line_side_location_id if src.source_mode == FeedingSourceMode.LINE_SIDE_STOCK else None,
            lot_id=src.lot_id,
            substitute_approval_id=obj.target_substitute_approval_id,
            carrier_barcode=src.carrier_barcode if src.remaining_quantity == 0 else None,
            idempotency_key=obj.idempotency_key,
            remark=obj.remark or f'Transferred from {src.feeding_no}',
        )
        ctx_res = await FeedingService._validate_mount(db, target_load, lock=True)
        tgt = await FeedingService._create_feeding_from_ctx(
            db,
            target_load,
            ctx_res,
            tx_type=FeedingTxType.TRANSFER_IN,
            related_feeding_id=src.id,
            stock_transaction_id=iss_stock_tx_id or ret_stock_tx_id,
            idempotency_key=obj.idempotency_key,
        )
        return TransferFeedingResult(
            source_feeding=await FeedingService._feeding_detail(db, src),
            target_feeding=await FeedingService._feeding_detail(db, tgt),
            return_no=return_no,
            issue_no=issue_no,
        )

    # ---------------- Operation Completion Auto-FIFO Consumption ----------------

    @staticmethod
    async def auto_consume_for_execution(
        db: AsyncSession,
        order: WorkOrder,
        operation: WorkOrderOperation,
        execution,
        good_qty: Decimal,
        scrap_qty: Decimal,
        *,
        workstation_id: int | None = None,
    ) -> set[str]:
        """Auto-consume mounted feeder pool FIFO during operation completion.

        Returns uppercase material codes handled so BACKFLUSH_OP skips them (zero double deduction).
        """
        try:
            base_stmt = select(StationMaterialFeeding).where(
                StationMaterialFeeding.work_order_id == order.id,
                StationMaterialFeeding.work_order_operation_id == operation.id,
                StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                StationMaterialFeeding.deleted == 0,
            )
            if workstation_id is not None:
                base_stmt = base_stmt.where(StationMaterialFeeding.workstation_id == workstation_id)
            active_rows = list((await db.scalars(base_stmt.order_by(StationMaterialFeeding.fifo_seq, StationMaterialFeeding.id))).all())
        except OperationalError as exc:
            if _is_missing_table_error(exc):
                return set()
            raise

        if not active_rows:
            return set()

        if workstation_id is None:
            ws_ids = {r.workstation_id for r in active_rows}
            if len(ws_ids) > 1:
                raise errors.ConflictError(msg='FEEDING_WORKSTATION_REQUIRED')
            workstation_id = next(iter(ws_ids))

        # Group mounted rows by requirement_id
        by_req: dict[int, list[StationMaterialFeeding]] = {}
        for r in active_rows:
            by_req.setdefault(r.requirement_id, []).append(r)

        handled_codes: set[str] = set()
        now = timezone.now()
        consume_base = _q6(Decimal(str(good_qty)) + Decimal(str(scrap_qty)))
        if consume_base <= 0:
            return handled_codes

        # Check active erp_kernel org once for LINE_SIDE_STOCK 261 posting
        from backend.plugin.erp_kernel.service.auto_sync_service import KernelAutoSyncService
        from backend.plugin.erp_kernel.service.kernel_service import ErpKernelService
        from backend.plugin.erp_kernel.schema.erp_kernel import PostMovementRequest

        org_id = await KernelAutoSyncService._active_org_id(db)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.work_order_no) if org_id else None

        for req_id, feedings in by_req.items():
            req = await db.scalar(
                select(WorkOrderMaterialRequirement).where(WorkOrderMaterialRequirement.id == req_id)
            )
            if not req:
                continue
            quota = await FeedingService._unit_quota(db, order, operation.id, req)
            need_equiv = _q6(consume_base * quota)
            if need_equiv <= 0:
                continue

            # Lock feeding rows with populate_existing to prevent stale identity-map reads; ACTIVE before QUEUED.
            locked_rows = list(
                (
                    await db.scalars(
                        select(StationMaterialFeeding)
                        .where(
                            StationMaterialFeeding.id.in_([f.id for f in feedings]),
                            StationMaterialFeeding.status.in_([StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]),
                            StationMaterialFeeding.deleted == 0,
                        )
                        .order_by(
                            case((StationMaterialFeeding.status == StationFeedingStatus.ACTIVE, 0), else_=1),
                            StationMaterialFeeding.loaded_at.asc(),
                            StationMaterialFeeding.fifo_seq.asc(),
                            StationMaterialFeeding.id.asc(),
                        )
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
            last_slot: WorkstationFeederSlot | None = None
            for f in locked_rows:
                if need_equiv <= 0:
                    break
                if f.remaining_quantity <= 0:
                    continue
                idem = f'EXEC_CONSUME:{execution.id}:{f.id}'
                existing_tx = await db.scalar(
                    select(FeedingTransaction.id).where(FeedingTransaction.idempotency_key == idem)
                )
                if existing_tx:
                    handled_codes.add(req.material_code_snapshot.strip().upper())
                    mat_tmp = await db.scalar(select(Material).where(Material.id == f.material_id))
                    if mat_tmp:
                        handled_codes.add(mat_tmp.material_code.strip().upper())
                    continue

                slot = await db.scalar(
                    select(WorkstationFeederSlot).where(WorkstationFeederSlot.id == f.feeder_slot_id)
                )
                last_slot = slot
                conv_ratio = Decimal('1')
                sub_approval = None
                if f.substitute_approval_id is not None:
                    from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                    sub_approval = await db.scalar(
                        select(WorkOrderSubstituteApproval)
                        .where(
                            WorkOrderSubstituteApproval.id == f.substitute_approval_id,
                            WorkOrderSubstituteApproval.deleted == 0,
                        )
                        .with_for_update()
                    )
                    if sub_approval and sub_approval.conversion_ratio_snapshot > 0:
                        conv_ratio = Decimal(str(sub_approval.conversion_ratio_snapshot))

                actual_need = _q6(need_equiv * conv_ratio)
                avail = _q6(f.remaining_quantity)
                take = min(avail, actual_need)
                if take <= 0:
                    continue
                before = avail
                after = _q6(before - take)
                f.consumed_quantity = _q6(Decimal(str(f.consumed_quantity)) + take)
                f.remaining_quantity = after
                if after == 0:
                    f.status = StationFeedingStatus.DEPLETED
                    f.depleted_at = now
                if sub_approval is not None:
                    sub_approval.consumed_substitute_quantity = _q6(
                        Decimal(str(sub_approval.consumed_substitute_quantity)) + take
                    )

                cons = MaterialConsumption(
                    consumption_no=FeedingService._doc_no('CON'),
                    execution_id=execution.id,
                    requirement_id=req.id,
                    issue_line_id=f.issue_line_id,
                    material_id=f.material_id,
                    lot_id=f.lot_id,
                    feeding_id=f.id,
                    quantity=take,
                    consumed_at=now,
                    operator_id=FeedingService._operator_id(),
                    remark=f'Auto FIFO from {f.feeding_no}',
                )
                db.add(cons)
                await db.flush()
                db.add(
                    FeedingTransaction(
                        tx_no=FeedingService._doc_no('FTX'),
                        feeding_id=f.id,
                        tx_type=FeedingTxType.AUTO_CONSUME,
                        quantity_delta=-take,
                        before_remaining=before,
                        after_remaining=after,
                        idempotency_key=idem,
                        occurred_at=now,
                        execution_id=execution.id,
                        consumption_id=cons.id,
                        operator_id=FeedingService._operator_id(),
                        remark=f'Exec {execution.execution_no}',
                    )
                )

                mat = await db.scalar(select(Material).where(Material.id == f.material_id))
                mcode = (mat.material_code if mat else req.material_code_snapshot).strip().upper()
                mname = mat.material_name if mat else req.material_name_snapshot
                handled_codes.add(req.material_code_snapshot.strip().upper())
                handled_codes.add(mcode)

                # LINE_SIDE_STOCK posts 261 directly into WIP here; ISSUE_LINE already posted 261 at issue time.
                if (
                    f.source_mode == FeedingSourceMode.LINE_SIDE_STOCK
                    and org_id is not None
                    and wip_loc is not None
                    and f.line_side_location_id is not None
                ):
                    lot_no = ''
                    if f.lot_id is not None:
                        lot_row = await db.scalar(select(MaterialLot).where(MaterialLot.id == f.lot_id))
                        lot_no = (lot_row.lot_no.strip().upper() if lot_row else '')
                    await ErpKernelService.post_movement(
                        db,
                        PostMovementRequest(
                            org_id=org_id,
                            business_date=now.date(),
                            movement_type_code='261',
                            material_code=mcode,
                            material_name=mname,
                            valuation_class='RAW',
                            from_location_id=f.line_side_location_id,
                            to_location_id=wip_loc.id,
                            quantity=take,
                            lot_no=lot_no,
                            work_order_no=order.work_order_no,
                            operation_code=(operation.operation_code_snapshot or '').strip().upper() or None,
                            reason_code='AUTO_FEEDING_CONSUME',
                            reference_type='PRODUCTION_EXECUTION',
                            reference_no=execution.execution_no,
                            idempotency_key=f'BRIDGE:{org_id}:FEED261:{execution.id}:{f.id}',
                        ),
                    )

                if after == 0:
                    await FeedingService._promote_next_queued(db, f.feeder_slot_id)
                elif slot and slot.low_stock_threshold > 0 and after <= Decimal(str(slot.low_stock_threshold)):
                    await FeedingService._raise_low_stock_andon(
                        db,
                        work_order_id=order.id,
                        work_order_operation_id=operation.id,
                        equipment_id=slot.equipment_id,
                        material_id=f.material_id,
                        title=f'料槽低料预警：{slot.slot_code}',
                        description=f'在机料位 {f.feeding_no} 剩余 {after}，已低于阈值 {slot.low_stock_threshold}，请及时备卷/换料。',
                        priority=AndonPriority.MEDIUM,
                    )

                need_equiv = _q6(max(ZERO, need_equiv - _q6(take / conv_ratio)))

            if need_equiv > Decimal('0.00001'):
                policy = last_slot.shortage_policy if last_slot else FeedingShortagePolicy.STRICT
                if str(getattr(policy, 'value', policy)) == FeedingShortagePolicy.STRICT.value:
                    raise errors.ConflictError(msg='FEEDING_STOCK_INSUFFICIENT')
                await FeedingService._raise_low_stock_andon(
                    db,
                    work_order_id=order.id,
                    work_order_operation_id=operation.id,
                    equipment_id=last_slot.equipment_id if last_slot else None,
                    material_id=req.material_id,
                    title=f'机台在机欠料告警：{req.material_code_snapshot}',
                    description=f'工单 {order.work_order_no} 工序 {operation.operation_code_snapshot} 报工欠料等效 {need_equiv}（BACKLOG 策略已放行）。',
                    priority=AndonPriority.HIGH,
                )

        await db.flush()
        return handled_codes

    # ---------------- IoT Count Pulse Low-Stock Warning (No Stock Deduction) ----------------

    @staticmethod
    async def on_iot_count_pulse(
        db: AsyncSession,
        *,
        equipment_id: int,
        delta_value: Decimal,
        work_order_id: int | None = None,
    ) -> None:
        """Estimate low-stock risk from IoT pulse counts and trigger deduplicated Andon without altering ledger."""
        if delta_value <= 0:
            return
        try:
            slots = list(
                (
                    await db.scalars(
                        select(WorkstationFeederSlot).where(
                            WorkstationFeederSlot.equipment_id == equipment_id,
                            WorkstationFeederSlot.status == FeederSlotStatus.ACTIVE,
                            WorkstationFeederSlot.low_stock_threshold > 0,
                            WorkstationFeederSlot.deleted == 0,
                        )
                    )
                ).all()
            )
            for slot in slots:
                f_stmt = select(StationMaterialFeeding).where(
                    StationMaterialFeeding.feeder_slot_id == slot.id,
                    StationMaterialFeeding.status == StationFeedingStatus.ACTIVE,
                    StationMaterialFeeding.deleted == 0,
                )
                if work_order_id is not None:
                    f_stmt = f_stmt.where(StationMaterialFeeding.work_order_id == work_order_id)
                active = await db.scalar(f_stmt.limit(1))
                if not active:
                    continue
                order = await db.scalar(select(WorkOrder).where(WorkOrder.id == active.work_order_id))
                req = await db.scalar(
                    select(WorkOrderMaterialRequirement).where(
                        WorkOrderMaterialRequirement.id == active.requirement_id
                    )
                )
                if not order or not req:
                    continue
                quota = await FeedingService._unit_quota(db, order, active.work_order_operation_id, req)
                conv_ratio = Decimal('1')
                if active.substitute_approval_id is not None:
                    try:
                        from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                        sub_row = await db.scalar(
                            select(WorkOrderSubstituteApproval).where(
                                WorkOrderSubstituteApproval.id == active.substitute_approval_id
                            )
                        )
                        if sub_row and sub_row.conversion_ratio_snapshot > 0:
                            conv_ratio = Decimal(str(sub_row.conversion_ratio_snapshot))
                    except (OperationalError, ProgrammingError) as exc:
                        if not _is_missing_table_error(exc):
                            raise
                projected = _q6(Decimal(str(active.remaining_quantity)) - Decimal(str(delta_value)) * quota * conv_ratio)
                if projected <= Decimal(str(slot.low_stock_threshold)):
                    await FeedingService._raise_low_stock_andon(
                        db,
                        work_order_id=active.work_order_id,
                        work_order_operation_id=active.work_order_operation_id,
                        equipment_id=equipment_id,
                        material_id=active.material_id,
                        title=f'IoT 脉冲低料预警：{slot.slot_code}',
                        description=f'设备脉冲增量 {delta_value} 估算在机料位 {active.feeding_no} 余量约为 {projected}（<= 阈值 {slot.low_stock_threshold}）；仅预警不扣账。',
                        priority=AndonPriority.MEDIUM,
                    )
        except (OperationalError, ProgrammingError) as exc:
            if not _is_missing_table_error(exc):
                raise

    # ---------------- Board & Queries ----------------

    @staticmethod
    async def workstation_board(db: AsyncSession, workstation_id: int) -> WorkstationFeedingBoard:
        from backend.plugin.scheduling.model import Workstation

        ws = await db.scalar(select(Workstation).where(Workstation.id == workstation_id, Workstation.deleted == 0))
        if not ws:
            raise errors.NotFoundError(msg='WORKSTATION_NOT_FOUND')
        slots = await FeedingService.list_slots(db, workstation_id=workstation_id)
        items: list[WorkstationSlotBoardItem] = []
        for s in slots:
            rows = list(
                (
                    await db.scalars(
                        select(StationMaterialFeeding)
                        .where(
                            StationMaterialFeeding.feeder_slot_id == s.id,
                            StationMaterialFeeding.status.in_(
                                [StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]
                            ),
                            StationMaterialFeeding.deleted == 0,
                        )
                        .order_by(StationMaterialFeeding.fifo_seq.asc(), StationMaterialFeeding.id.asc())
                    )
                ).all()
            )
            details = [await FeedingService._feeding_detail(db, r) for r in rows]
            active_d = next((d for d in details if d.status == StationFeedingStatus.ACTIVE), None)
            queued_d = [d for d in details if d.status == StationFeedingStatus.QUEUED]
            total_rem = _q6(sum((d.remaining_quantity for d in details), ZERO))
            est_total: Decimal | None = None
            if any(d.estimated_producible_qty is not None for d in details):
                est_total = _q6(sum((d.estimated_producible_qty or ZERO for d in details), ZERO))
            low = bool(s.low_stock_threshold > 0 and total_rem <= s.low_stock_threshold and active_d is not None)
            items.append(
                WorkstationSlotBoardItem(
                    slot=s,
                    active_feeding=active_d,
                    queued_feedings=queued_d,
                    total_remaining=total_rem,
                    estimated_producible_qty=est_total,
                    is_low_stock=low,
                )
            )
        return WorkstationFeedingBoard(
            workstation_id=ws.id,
            workstation_code=ws.workstation_code,
            workstation_name=ws.workstation_name,
            slots=items,
        )

    @staticmethod
    async def list_feedings(
        db: AsyncSession,
        *,
        workstation_id: int | None = None,
        work_order_id: int | None = None,
        status: str | None = None,
    ) -> list[StationFeedingDetail]:
        stmt = select(StationMaterialFeeding).where(StationMaterialFeeding.deleted == 0)
        if workstation_id is not None:
            stmt = stmt.where(StationMaterialFeeding.workstation_id == workstation_id)
        if work_order_id is not None:
            stmt = stmt.where(StationMaterialFeeding.work_order_id == work_order_id)
        if status:
            stmt = stmt.where(StationMaterialFeeding.status == status)
        rows = (await db.scalars(stmt.order_by(StationMaterialFeeding.id.desc()))).all()
        return [await FeedingService._feeding_detail(db, r) for r in rows]

    @staticmethod
    async def list_transactions(
        db: AsyncSession,
        *,
        feeding_id: int | None = None,
        work_order_id: int | None = None,
        carrier_barcode: str | None = None,
        tx_type: str | None = None,
    ) -> list[FeedingTransactionDetail]:
        stmt = select(FeedingTransaction).where(FeedingTransaction.deleted == 0)
        if feeding_id is not None:
            stmt = stmt.where(FeedingTransaction.feeding_id == feeding_id)
        if tx_type:
            stmt = stmt.where(FeedingTransaction.tx_type == tx_type)
        if work_order_id is not None or (carrier_barcode and carrier_barcode.strip()):
            stmt = stmt.join(StationMaterialFeeding, StationMaterialFeeding.id == FeedingTransaction.feeding_id)
            if work_order_id is not None:
                stmt = stmt.where(StationMaterialFeeding.work_order_id == work_order_id)
            if carrier_barcode and carrier_barcode.strip():
                stmt = stmt.where(StationMaterialFeeding.carrier_barcode == carrier_barcode.strip().upper())
        rows = (await db.scalars(stmt.order_by(FeedingTransaction.id.desc()).limit(500))).all()
        return [await FeedingService._tx_detail(db, r) for r in rows]


feeding_service = FeedingService()
