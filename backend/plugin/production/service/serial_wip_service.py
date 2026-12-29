"""Piece-level serial WIP routing, anti-skip station pass, 1:1 keypart binding, rework return, and genealogy."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.material.model import Material
from backend.plugin.production.enums import (
    KeypartBindingStatus,
    KeypartUnbindDisposition,
    WipPassAction,
    WipSerialStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    WipKeypartBinding,
    WipSerialPassLog,
    WipSerialUnit,
    WorkOrder,
    WorkOrderMaterialAllocation,
    WorkOrderMaterialRequirement,
    WorkOrderOperation,
)
from backend.plugin.production.schema.serial_wip import (
    BindKeypartInput,
    PassWipStationInput,
    RegisterWipSerialsInput,
    ReworkReturnInput,
    SerialGenealogyDetail,
    UnbindKeypartInput,
    WipKeypartBindingDetail,
    WipSerialPassLogDetail,
    WipSerialUnitDetail,
)
from backend.plugin.trace.enums import (
    LotSourceType,
    LotStatus,
    QualityStatus,
    SerialStatus,
    TraceObjectType,
    TraceRelationType,
)
from backend.plugin.trace.model.trace import MaterialLot, MaterialSerial, TraceRelation
from backend.utils.timezone import timezone


def _is_missing_table(exc: Exception) -> bool:
    msg = str(exc).lower()
    return 'no such table' in msg or 'no such column' in msg or "doesn't exist" in msg or '1146' in msg


class SerialWipService:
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
    async def _unit_detail(db: AsyncSession, unit: WipSerialUnit) -> WipSerialUnitDetail:
        order = await db.scalar(select(WorkOrder).where(WorkOrder.id == unit.work_order_id))
        mat = await db.scalar(select(Material).where(Material.id == unit.product_material_id))
        cur_op = (
            await db.scalar(select(WorkOrderOperation).where(WorkOrderOperation.id == unit.current_operation_id))
            if unit.current_operation_id
            else None
        )
        nxt_op = (
            await db.scalar(select(WorkOrderOperation).where(WorkOrderOperation.id == unit.next_operation_id))
            if unit.next_operation_id
            else None
        )
        d = WipSerialUnitDetail.model_validate(unit)
        d.work_order_no = order.work_order_no if order else ''
        d.product_code = mat.material_code if mat else ''
        d.current_operation_code = cur_op.operation_code_snapshot if cur_op else None
        d.next_operation_code = nxt_op.operation_code_snapshot if nxt_op else None
        return d

    @staticmethod
    async def _pass_detail(db: AsyncSession, log: WipSerialPassLog) -> WipSerialPassLogDetail:
        op = await db.scalar(select(WorkOrderOperation).where(WorkOrderOperation.id == log.work_order_operation_id))
        d = WipSerialPassLogDetail.model_validate(log)
        d.operation_code = op.operation_code_snapshot if op else ''
        return d

    @staticmethod
    async def _kp_detail(db: AsyncSession, row: WipKeypartBinding) -> WipKeypartBindingDetail:
        mat = await db.scalar(select(Material).where(Material.id == row.component_material_id))
        d = WipKeypartBindingDetail.model_validate(row)
        d.component_material_code = mat.material_code if mat else ''
        d.component_material_name = mat.material_name if mat else ''
        return d

    @staticmethod
    async def _ordered_ops(db: AsyncSession, work_order_id: int) -> list[WorkOrderOperation]:
        return list(
            (
                await db.scalars(
                    select(WorkOrderOperation)
                    .where(WorkOrderOperation.work_order_id == work_order_id, WorkOrderOperation.deleted == 0)
                    .order_by(WorkOrderOperation.sequence_no.asc(), WorkOrderOperation.id.asc())
                )
            ).all()
        )

    @staticmethod
    async def _require_unit(db: AsyncSession, serial_no: str, *, lock: bool = False) -> WipSerialUnit:
        sn = serial_no.strip().upper()
        stmt = select(WipSerialUnit).where(WipSerialUnit.serial_no == sn, WipSerialUnit.deleted == 0)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        unit = await db.scalar(stmt)
        if not unit:
            raise errors.NotFoundError(msg='SERIAL_WIP_UNIT_NOT_FOUND')
        return unit

    @staticmethod
    async def register_serials(db: AsyncSession, obj: RegisterWipSerialsInput) -> list[WipSerialUnitDetail]:
        order = await db.scalar(
            select(WorkOrder).where(WorkOrder.id == obj.work_order_id, WorkOrder.deleted == 0).with_for_update()
        )
        if not order or order.status not in (WorkOrderStatus.RELEASED, WorkOrderStatus.IN_PROGRESS):
            raise errors.ConflictError(msg='WORK_ORDER_NOT_EXECUTABLE')
        ops = await SerialWipService._ordered_ops(db, order.id)
        if not ops:
            raise errors.ConflictError(msg='WORK_ORDER_OPERATIONS_MISSING')

        cleaned = [s.strip().upper() for s in obj.serial_nos if s and s.strip()]
        if not cleaned:
            raise errors.RequestError(msg='SERIAL_NOS_EMPTY')
        if len(cleaned) != len(set(cleaned)):
            raise errors.RequestError(msg='DUPLICATE_SERIAL_NO_IN_REQUEST')

        for sn in cleaned:
            if await db.scalar(
                select(WipSerialUnit.id).where(WipSerialUnit.serial_no == sn, WipSerialUnit.deleted == 0)
            ):
                raise errors.ConflictError(msg='SERIAL_WIP_ALREADY_REGISTERED')

        active_count = await db.scalar(
            select(func.count(WipSerialUnit.id)).where(
                WipSerialUnit.work_order_id == order.id,
                WipSerialUnit.wip_status != WipSerialStatus.SCRAPPED,
                WipSerialUnit.deleted == 0,
            )
        )
        if int(active_count or 0) + len(cleaned) > order.planned_quantity:
            raise errors.ConflictError(msg='SERIAL_WIP_EXCEEDS_PLANNED_QTY')

        first_op = ops[0]
        now = timezone.now()
        results: list[WipSerialUnitDetail] = []
        for sn in cleaned:
            ms = await db.scalar(
                select(MaterialSerial).where(MaterialSerial.serial_no == sn, MaterialSerial.deleted == 0).with_for_update()
            )
            if ms:
                if ms.material_id != order.product_material_id:
                    raise errors.ConflictError(msg='SERIAL_MATERIAL_MISMATCH')
            else:
                ms = MaterialSerial(
                    serial_no=sn,
                    material_id=order.product_material_id,
                    lot_id=obj.lot_id,
                    source_type=LotSourceType.WORK_ORDER,
                    source_ref_id=order.id,
                    source_ref_no=order.work_order_no,
                    status=SerialStatus.ACTIVE,
                    quality_status=QualityStatus.UNINSPECTED,
                    production_date=now,
                    remark=obj.remark,
                )
                db.add(ms)
                await db.flush()
            unit = WipSerialUnit(
                serial_id=ms.id,
                serial_no=sn,
                work_order_id=order.id,
                product_material_id=order.product_material_id,
                lot_id=obj.lot_id,
                current_operation_id=None,
                current_sequence_no=None,
                next_operation_id=first_op.id,
                wip_status=WipSerialStatus.REGISTERED,
                remark=obj.remark,
            )
            db.add(unit)
            await db.flush()
            db.add(
                WipSerialPassLog(
                    pass_no=SerialWipService._doc_no('SWP'),
                    wip_serial_id=unit.id,
                    serial_no=sn,
                    work_order_id=order.id,
                    work_order_operation_id=first_op.id,
                    sequence_no=first_op.sequence_no,
                    action=WipPassAction.REGISTER,
                    result='OK',
                    idempotency_key=f'SNREG:{unit.id}',
                    occurred_at=now,
                    operator_id=SerialWipService._operator_id(),
                    remark=obj.remark,
                )
            )
            await db.flush()
            results.append(await SerialWipService._unit_detail(db, unit))
        return results

    @staticmethod
    async def bind_keypart(db: AsyncSession, obj: BindKeypartInput) -> WipKeypartBindingDetail:
        unit = await SerialWipService._require_unit(db, obj.parent_serial_no, lock=True)
        if unit.wip_status in (WipSerialStatus.COMPLETED, WipSerialStatus.SCRAPPED):
            raise errors.ConflictError(msg='SERIAL_WIP_CLOSED')

        op = await db.scalar(
            select(WorkOrderOperation).where(
                WorkOrderOperation.id == obj.work_order_operation_id,
                WorkOrderOperation.work_order_id == unit.work_order_id,
                WorkOrderOperation.deleted == 0,
            )
        )
        if not op:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')

        req = await db.scalar(
            select(WorkOrderMaterialRequirement).where(
                WorkOrderMaterialRequirement.id == obj.requirement_id,
                WorkOrderMaterialRequirement.work_order_id == unit.work_order_id,
                WorkOrderMaterialRequirement.deleted == 0,
            )
        )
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
                raise errors.ConflictError(msg='KEYPART_OPERATION_BOM_MISMATCH')
        elif req.work_order_operation_id not in (None, op.id):
            raise errors.ConflictError(msg='KEYPART_OPERATION_BOM_MISMATCH')

        # Validate substitute approval when material differs from BOM primary
        if obj.component_material_id != req.material_id:
            try:
                from backend.plugin.bom.enums import WorkOrderSubstituteStatus
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                sub_stmt = select(WorkOrderSubstituteApproval).where(
                    WorkOrderSubstituteApproval.work_order_id == unit.work_order_id,
                    WorkOrderSubstituteApproval.requirement_id == req.id,
                    WorkOrderSubstituteApproval.substitute_material_id == obj.component_material_id,
                    WorkOrderSubstituteApproval.status == WorkOrderSubstituteStatus.ACTIVE.value,
                    WorkOrderSubstituteApproval.deleted == 0,
                )
                if obj.substitute_approval_id:
                    sub_stmt = sub_stmt.where(WorkOrderSubstituteApproval.id == obj.substitute_approval_id)
                if not await db.scalar(sub_stmt):
                    raise errors.ConflictError(msg='KEYPART_SUBSTITUTE_NOT_APPROVED')
            except (OperationalError, ProgrammingError) as exc:
                if _is_missing_table(exc):
                    raise errors.ConflictError(msg='KEYPART_SUBSTITUTE_NOT_APPROVED') from exc
                raise

        comp_mat = await db.scalar(
            select(Material).where(Material.id == obj.component_material_id, Material.deleted == 0)
        )
        if not comp_mat:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')

        comp_sn_str = obj.component_serial_no.strip().upper() if obj.component_serial_no and obj.component_serial_no.strip() else None
        comp_lot_str = obj.component_lot_no.strip().upper() if obj.component_lot_no and obj.component_lot_no.strip() else None
        if not comp_sn_str and not obj.component_lot_id and not comp_lot_str:
            raise errors.RequestError(msg='KEYPART_SERIAL_OR_LOT_REQUIRED')

        now = timezone.now()
        comp_serial: MaterialSerial | None = None
        comp_lot: MaterialLot | None = None

        if comp_sn_str:
            # 1:1 guard: lock component serial row (if exists) and block double-binding
            comp_serial = await db.scalar(
                select(MaterialSerial)
                .where(MaterialSerial.serial_no == comp_sn_str, MaterialSerial.deleted == 0)
                .with_for_update()
            )
            if comp_serial:
                if comp_serial.material_id != comp_mat.id:
                    raise errors.ConflictError(msg='KEYPART_SERIAL_MATERIAL_MISMATCH')
                if str(getattr(comp_serial.status, 'value', comp_serial.status)) in (
                    SerialStatus.SCRAPPED.value,
                    SerialStatus.HOLD.value,
                    SerialStatus.DISABLED.value,
                ):
                    raise errors.ConflictError(msg='KEYPART_SERIAL_INVALID_STATUS')
                if str(getattr(comp_serial.quality_status, 'value', comp_serial.quality_status)) in (
                    QualityStatus.FAIL.value,
                    QualityStatus.HOLD.value,
                ):
                    raise errors.ConflictError(msg='KEYPART_SERIAL_QUALITY_INVALID')
            dup_bind = await db.scalar(
                select(WipKeypartBinding.id).where(
                    WipKeypartBinding.component_serial_no == comp_sn_str,
                    WipKeypartBinding.status == KeypartBindingStatus.BOUND,
                    WipKeypartBinding.deleted == 0,
                )
            )
            if dup_bind:
                raise errors.ConflictError(msg='KEYPART_SERIAL_ALREADY_BOUND')
            if not comp_serial:
                comp_serial = MaterialSerial(
                    serial_no=comp_sn_str,
                    material_id=comp_mat.id,
                    status=SerialStatus.ACTIVE,
                    quality_status=QualityStatus.PASS,
                    production_date=now,
                )
                db.add(comp_serial)
                await db.flush()
            comp_serial.status = SerialStatus.CONSUMED

        if obj.component_lot_id or comp_lot_str:
            if obj.component_lot_id:
                comp_lot = await db.scalar(
                    select(MaterialLot).where(MaterialLot.id == obj.component_lot_id, MaterialLot.deleted == 0)
                )
            else:
                comp_lot = await db.scalar(
                    select(MaterialLot).where(MaterialLot.lot_no == comp_lot_str, MaterialLot.deleted == 0)
                )
            if not comp_lot:
                raise errors.NotFoundError(msg='LOT_NOT_FOUND')
            if comp_lot.material_id != comp_mat.id:
                raise errors.ConflictError(msg='KEYPART_LOT_MATERIAL_MISMATCH')
            if str(getattr(comp_lot.status, 'value', comp_lot.status)) != LotStatus.ACTIVE.value or str(
                getattr(comp_lot.quality_status, 'value', comp_lot.quality_status)
            ) in (QualityStatus.FAIL.value, QualityStatus.HOLD.value):
                raise errors.ConflictError(msg='KEYPART_LOT_QUALITY_INVALID')
            if comp_lot.expiry_date is not None:
                exp = comp_lot.expiry_date if comp_lot.expiry_date.tzinfo is not None else comp_lot.expiry_date.replace(tzinfo=now.tzinfo)
                if exp < now:
                    raise errors.ConflictError(msg='KEYPART_LOT_EXPIRED')
            try:
                from backend.plugin.inventory.enums import LotHoldStatus
                from backend.plugin.inventory.model.shelf_life import LotQualityHold

                if await db.scalar(
                    select(LotQualityHold.id).where(
                        LotQualityHold.lot_id == comp_lot.id,
                        LotQualityHold.status != LotHoldStatus.RELEASED,
                        LotQualityHold.deleted == 0,
                    )
                ):
                    raise errors.ConflictError(msg='KEYPART_LOT_ON_HOLD')
            except (OperationalError, ProgrammingError) as exc:
                if not _is_missing_table(exc):
                    raise

        binding = WipKeypartBinding(
            binding_no=SerialWipService._doc_no('KPB'),
            wip_serial_id=unit.id,
            parent_serial_no=unit.serial_no,
            work_order_id=unit.work_order_id,
            work_order_operation_id=op.id,
            requirement_id=req.id,
            component_material_id=comp_mat.id,
            quantity=obj.quantity,
            bound_at=now,
            component_serial_id=comp_serial.id if comp_serial else None,
            component_serial_no=comp_serial.serial_no if comp_serial else None,
            component_lot_id=comp_lot.id if comp_lot else None,
            component_lot_no=comp_lot.lot_no if comp_lot else None,
            feeding_id=obj.feeding_id,
            substitute_approval_id=obj.substitute_approval_id,
            bound_by=SerialWipService._operator_id(),
        )
        db.add(binding)
        await db.flush()

        # Sync native TraceRelation edge (component SERIAL/LOT -> parent SERIAL)
        src_type = TraceObjectType.SERIAL if comp_serial else TraceObjectType.LOT
        src_id = comp_serial.id if comp_serial else comp_lot.id
        src_code = comp_serial.serial_no if comp_serial else comp_lot.lot_no
        tr_key = f'KPB:{binding.id}'
        tr = TraceRelation(
            source_type=src_type,
            source_id=src_id,
            source_code=src_code,
            target_type=TraceObjectType.SERIAL,
            target_id=unit.serial_id,
            target_code=unit.serial_no,
            relation_type=TraceRelationType.CONSUMED_TO,
            quantity=obj.quantity,
            operation_ref_id=op.operation_id,
            business_ref_type='KEYPART_BIND',
            business_ref_id=binding.id,
            business_ref_no=binding.binding_no,
            business_ref_key=tr_key,
        )
        db.add(tr)
        await db.flush()
        binding.trace_relation_id = tr.id
        await db.flush()
        return await SerialWipService._kp_detail(db, binding)

    @staticmethod
    async def unbind_keypart(db: AsyncSession, binding_id: int, obj: UnbindKeypartInput) -> WipKeypartBindingDetail:
        binding = await db.scalar(
            select(WipKeypartBinding)
            .where(WipKeypartBinding.id == binding_id, WipKeypartBinding.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not binding:
            raise errors.NotFoundError(msg='KEYPART_BINDING_NOT_FOUND')
        if binding.status != KeypartBindingStatus.BOUND:
            raise errors.ConflictError(msg='KEYPART_ALREADY_UNBOUND')
        now = timezone.now()
        binding.status = KeypartBindingStatus.UNBOUND_REPLACED
        binding.unbound_by = SerialWipService._operator_id()
        binding.unbound_at = now
        binding.unbound_reason = obj.reason.strip()
        if binding.component_serial_id is not None:
            comp_ms = await db.scalar(
                select(MaterialSerial).where(MaterialSerial.id == binding.component_serial_id).with_for_update()
            )
            if comp_ms:
                if obj.disposition == KeypartUnbindDisposition.RELEASE_ACTIVE:
                    comp_ms.status = SerialStatus.ACTIVE
                elif obj.disposition == KeypartUnbindDisposition.HOLD:
                    comp_ms.status = SerialStatus.HOLD
                    comp_ms.quality_status = QualityStatus.HOLD
                else:
                    comp_ms.status = SerialStatus.SCRAPPED
                    comp_ms.quality_status = QualityStatus.FAIL
        await db.flush()
        return await SerialWipService._kp_detail(db, binding)

    @staticmethod
    async def pass_station(db: AsyncSession, obj: PassWipStationInput) -> WipSerialUnitDetail:
        if obj.idempotency_key and obj.idempotency_key.strip():
            existing_log = await db.scalar(
                select(WipSerialPassLog).where(
                    WipSerialPassLog.idempotency_key == obj.idempotency_key.strip(),
                    WipSerialPassLog.deleted == 0,
                )
            )
            if existing_log:
                unit_replay = await db.scalar(select(WipSerialUnit).where(WipSerialUnit.id == existing_log.wip_serial_id))
                if unit_replay:
                    return await SerialWipService._unit_detail(db, unit_replay)

        unit = await SerialWipService._require_unit(db, obj.serial_no, lock=True)
        if unit.wip_status == WipSerialStatus.NG_HOLD:
            raise errors.ConflictError(msg='SERIAL_WIP_ON_HOLD')
        if unit.wip_status in (WipSerialStatus.COMPLETED, WipSerialStatus.SCRAPPED):
            raise errors.ConflictError(msg='SERIAL_WIP_CLOSED')

        ops = await SerialWipService._ordered_ops(db, unit.work_order_id)
        op_by_id = {o.id: o for o in ops}
        target_op = op_by_id.get(obj.work_order_operation_id)
        if not target_op:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')

        if unit.next_operation_id is None:
            raise errors.ConflictError(msg='SERIAL_WIP_CLOSED')
        expected_op = op_by_id.get(unit.next_operation_id)
        if target_op.id != unit.next_operation_id:
            if expected_op and target_op.sequence_no < expected_op.sequence_no:
                raise errors.ConflictError(msg='SERIAL_WIP_STATION_ALREADY_PASSED')
            raise errors.ConflictError(msg='SERIAL_WIP_STATION_SKIP_FORBIDDEN')

        if obj.enforce_esop_gate:
            from backend.plugin.production.service.esop_service import esop_service

            try:
                await esop_service.enforce_start_gate(
                    db, unit.work_order_id, target_op.id, SerialWipService._operator_id()
                )
            except (OperationalError, ProgrammingError) as exc:
                if not _is_missing_table(exc):
                    raise

        if obj.result == 'OK' and obj.enforce_keypart_check:
            # Verify all serial_control=True components allocated to this operation have a BOUND keypart
            allocs = (
                await db.scalars(
                    select(WorkOrderMaterialAllocation).where(
                        WorkOrderMaterialAllocation.work_order_id == unit.work_order_id,
                        WorkOrderMaterialAllocation.work_order_operation_id == target_op.id,
                        WorkOrderMaterialAllocation.deleted == 0,
                    )
                )
            ).all()
            if allocs:
                req_ids = [a.requirement_id for a in allocs]
                reqs = (
                    await db.scalars(
                        select(WorkOrderMaterialRequirement).where(
                            WorkOrderMaterialRequirement.id.in_(req_ids),
                            WorkOrderMaterialRequirement.deleted == 0,
                        )
                    )
                ).all()
            else:
                reqs = (
                    await db.scalars(
                        select(WorkOrderMaterialRequirement).where(
                            WorkOrderMaterialRequirement.work_order_id == unit.work_order_id,
                            WorkOrderMaterialRequirement.work_order_operation_id == target_op.id,
                            WorkOrderMaterialRequirement.deleted == 0,
                        )
                    )
                ).all()
            for r in reqs:
                mat = await db.scalar(select(Material).where(Material.id == r.material_id))
                if mat and mat.serial_control:
                    bound = await db.scalar(
                        select(WipKeypartBinding.id).where(
                            WipKeypartBinding.wip_serial_id == unit.id,
                            WipKeypartBinding.requirement_id == r.id,
                            WipKeypartBinding.status == KeypartBindingStatus.BOUND,
                            WipKeypartBinding.deleted == 0,
                        )
                    )
                    if not bound:
                        raise errors.ConflictError(msg=f'SERIAL_WIP_KEYPART_MISSING:{r.material_code_snapshot}')

        now = timezone.now()
        unit.current_operation_id = target_op.id
        unit.current_sequence_no = target_op.sequence_no
        unit.last_passed_at = now
        ms = await db.scalar(select(MaterialSerial).where(MaterialSerial.id == unit.serial_id).with_for_update())

        if obj.result == 'NG':
            unit.wip_status = WipSerialStatus.NG_HOLD
            if ms:
                ms.quality_status = QualityStatus.HOLD
            action = WipPassAction.NG_HOLD
        else:
            idx = next((i for i, o in enumerate(ops) if o.id == target_op.id), -1)
            if idx + 1 < len(ops):
                unit.next_operation_id = ops[idx + 1].id
                unit.wip_status = WipSerialStatus.PASSED_OP
            else:
                unit.next_operation_id = None
                unit.wip_status = WipSerialStatus.COMPLETED
                unit.completed_at = now
                if ms:
                    ms.quality_status = QualityStatus.PASS
            action = WipPassAction.PASS

        idem = (obj.idempotency_key or f'SNPASS:{unit.id}:{target_op.id}:{uuid4().hex[:8]}').strip()
        db.add(
            WipSerialPassLog(
                pass_no=SerialWipService._doc_no('SWP'),
                wip_serial_id=unit.id,
                serial_no=unit.serial_no,
                work_order_id=unit.work_order_id,
                work_order_operation_id=target_op.id,
                sequence_no=target_op.sequence_no,
                workstation_id=obj.workstation_id,
                equipment_id=obj.equipment_id,
                action=action,
                result=obj.result,
                process_params_json=obj.process_params,
                defect_code=obj.defect_code,
                idempotency_key=idem,
                occurred_at=now,
                operator_id=SerialWipService._operator_id(),
                remark=obj.remark,
            )
        )
        await db.flush()
        return await SerialWipService._unit_detail(db, unit)

    @staticmethod
    async def rework_return(db: AsyncSession, obj: ReworkReturnInput) -> WipSerialUnitDetail:
        unit = await SerialWipService._require_unit(db, obj.serial_no, lock=True)
        if unit.wip_status != WipSerialStatus.NG_HOLD:
            raise errors.ConflictError(msg='SERIAL_WIP_NOT_ON_HOLD')
        ops = await SerialWipService._ordered_ops(db, unit.work_order_id)
        target_op = next((o for o in ops if o.id == obj.target_operation_id), None)
        if not target_op:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')
        if unit.current_sequence_no is not None and target_op.sequence_no > unit.current_sequence_no:
            raise errors.ConflictError(msg='SERIAL_WIP_REWORK_FORWARD_FORBIDDEN')

        now = timezone.now()
        unit.wip_status = WipSerialStatus.REWORK
        unit.next_operation_id = target_op.id
        unit.rework_count += 1
        ms = await db.scalar(select(MaterialSerial).where(MaterialSerial.id == unit.serial_id).with_for_update())
        if ms:
            ms.quality_status = QualityStatus.UNINSPECTED

        db.add(
            WipSerialPassLog(
                pass_no=SerialWipService._doc_no('SWP'),
                wip_serial_id=unit.id,
                serial_no=unit.serial_no,
                work_order_id=unit.work_order_id,
                work_order_operation_id=target_op.id,
                sequence_no=target_op.sequence_no,
                action=WipPassAction.REWORK_RETURN,
                result='OK',
                defect_code=obj.defect_code,
                idempotency_key=f'SNRWK:{unit.id}:{unit.rework_count}:{uuid4().hex[:6]}',
                occurred_at=now,
                operator_id=SerialWipService._operator_id(),
                remark=obj.remark,
            )
        )
        await db.flush()
        return await SerialWipService._unit_detail(db, unit)

    @staticmethod
    async def list_units(
        db: AsyncSession,
        *,
        work_order_id: int | None = None,
        wip_status: str | None = None,
    ) -> list[WipSerialUnitDetail]:
        stmt = select(WipSerialUnit).where(WipSerialUnit.deleted == 0)
        if work_order_id is not None:
            stmt = stmt.where(WipSerialUnit.work_order_id == work_order_id)
        if wip_status:
            stmt = stmt.where(WipSerialUnit.wip_status == wip_status)
        rows = (await db.scalars(stmt.order_by(WipSerialUnit.id.desc()).limit(500))).all()
        return [await SerialWipService._unit_detail(db, r) for r in rows]

    @staticmethod
    async def get_genealogy(db: AsyncSession, serial_no: str) -> SerialGenealogyDetail:
        sn = serial_no.strip().upper()
        unit = await db.scalar(select(WipSerialUnit).where(WipSerialUnit.serial_no == sn, WipSerialUnit.deleted == 0))
        if not unit:
            # Reverse lookup: search by bound/replaced component serial_no
            kp = await db.scalar(
                select(WipKeypartBinding)
                .where(WipKeypartBinding.component_serial_no == sn, WipKeypartBinding.deleted == 0)
                .order_by(WipKeypartBinding.id.desc())
                .limit(1)
            )
            if kp:
                unit = await db.scalar(select(WipSerialUnit).where(WipSerialUnit.id == kp.wip_serial_id))
        if not unit:
            raise errors.NotFoundError(msg='SERIAL_WIP_UNIT_NOT_FOUND')

        logs = (
            await db.scalars(
                select(WipSerialPassLog)
                .where(WipSerialPassLog.wip_serial_id == unit.id, WipSerialPassLog.deleted == 0)
                .order_by(WipSerialPassLog.occurred_at.asc(), WipSerialPassLog.id.asc())
            )
        ).all()
        bindings = (
            await db.scalars(
                select(WipKeypartBinding)
                .where(WipKeypartBinding.wip_serial_id == unit.id, WipKeypartBinding.deleted == 0)
                .order_by(WipKeypartBinding.id.asc())
            )
        ).all()
        active_kps = [await SerialWipService._kp_detail(db, b) for b in bindings if b.status == KeypartBindingStatus.BOUND]
        replaced_kps = [
            await SerialWipService._kp_detail(db, b)
            for b in bindings
            if b.status == KeypartBindingStatus.UNBOUND_REPLACED
        ]

        hu_codes: list[str] = []
        try:
            from backend.plugin.production.model.packaging import (
                PackagingHandlingUnit,
                PackagingHandlingUnitContent,
            )

            hu_rows = (
                await db.scalars(
                    select(PackagingHandlingUnit.hu_code)
                    .join(
                        PackagingHandlingUnitContent,
                        PackagingHandlingUnitContent.hu_id == PackagingHandlingUnit.id,
                    )
                    .where(
                        PackagingHandlingUnitContent.serial_id == unit.serial_id,
                        PackagingHandlingUnitContent.deleted == 0,
                        PackagingHandlingUnit.deleted == 0,
                    )
                )
            ).all()
            hu_codes = [str(c) for c in hu_rows if c]
        except (OperationalError, ProgrammingError) as exc:
            if not _is_missing_table(exc):
                raise

        return SerialGenealogyDetail(
            unit=await SerialWipService._unit_detail(db, unit),
            pass_logs=[await SerialWipService._pass_detail(db, l) for l in logs],
            active_keyparts=active_kps,
            replaced_keyparts=replaced_kps,
            packed_hu_codes=hu_codes,
        )


serial_wip_service = SerialWipService()
