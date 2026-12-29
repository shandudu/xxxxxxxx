from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.production.enums import (
    ProductionExecutionStatus,
    WorkOrderOperationStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    MaterialConsumption,
    MaterialIssueLine,
    ProductionExecution,
    WorkOrder,
    WorkOrderMaterialRequirement,
    WorkOrderMaterialAllocation,
    WorkOrderOperation,
)
from backend.plugin.production.schema.execution import (
    CompleteProductionExecution,
    MaterialConsumptionDetail,
    ProductionExecutionDetail,
    RecordMaterialConsumption,
    StartProductionExecution,
)
from backend.utils.timezone import timezone


class ProductionExecutionService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            return ctx.user_id
        except (AttributeError, ContextDoesNotExistError, LookupError):
            return None

    @staticmethod
    async def _execution(db: AsyncSession, execution_id: int, *, lock: bool = False) -> ProductionExecution:
        stmt = select(ProductionExecution).where(ProductionExecution.id == execution_id, ProductionExecution.deleted == 0)
        if lock:
            stmt = stmt.with_for_update()
        execution = await db.scalar(stmt)
        if not execution:
            raise errors.NotFoundError(msg='PRODUCTION_EXECUTION_NOT_FOUND')
        return execution

    @staticmethod
    async def consumptions(db: AsyncSession, execution_id: int) -> list[MaterialConsumption]:
        return list((await db.scalars(
            select(MaterialConsumption)
            .where(MaterialConsumption.execution_id == execution_id, MaterialConsumption.deleted == 0)
            .order_by(MaterialConsumption.consumed_at, MaterialConsumption.id)
        )).all())

    @staticmethod
    async def detail(db: AsyncSession, execution: ProductionExecution) -> ProductionExecutionDetail:
        result = ProductionExecutionDetail.model_validate(execution)
        result.consumptions = [MaterialConsumptionDetail.model_validate(item) for item in await ProductionExecutionService.consumptions(db, execution.id)]
        return result

    @staticmethod
    async def list_for_order(db: AsyncSession, order_id: int) -> list[ProductionExecutionDetail]:
        if not await db.scalar(select(WorkOrder.id).where(WorkOrder.id == order_id, WorkOrder.deleted == 0)):
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')
        rows = (await db.scalars(
            select(ProductionExecution)
            .where(ProductionExecution.work_order_id == order_id, ProductionExecution.deleted == 0)
            .order_by(ProductionExecution.started_at.desc())
        )).all()
        return [await ProductionExecutionService.detail(db, item) for item in rows]

    @staticmethod
    async def get(db: AsyncSession, execution_id: int) -> ProductionExecutionDetail:
        return await ProductionExecutionService.detail(db, await ProductionExecutionService._execution(db, execution_id))

    @staticmethod
    async def start(
        db: AsyncSession,
        order_id: int,
        operation_id: int,
        obj: StartProductionExecution,
    ) -> ProductionExecutionDetail:
        order = await db.scalar(select(WorkOrder).where(WorkOrder.id == order_id, WorkOrder.deleted == 0).with_for_update())
        if not order or order.status not in (WorkOrderStatus.RELEASED, WorkOrderStatus.IN_PROGRESS):
            raise errors.ConflictError(msg='WORK_ORDER_NOT_EXECUTABLE')
        operation = await db.scalar(
            select(WorkOrderOperation)
            .where(WorkOrderOperation.id == operation_id, WorkOrderOperation.work_order_id == order_id, WorkOrderOperation.deleted == 0)
            .with_for_update()
        )
        if not operation:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')
        if operation.status in (WorkOrderOperationStatus.COMPLETED, WorkOrderOperationStatus.SKIPPED):
            raise errors.ConflictError(msg='WORK_ORDER_OPERATION_CLOSED')
        previous_open = await db.scalar(
            select(WorkOrderOperation.id).where(
                WorkOrderOperation.work_order_id == order_id,
                WorkOrderOperation.sequence_no < operation.sequence_no,
                WorkOrderOperation.status.not_in((WorkOrderOperationStatus.COMPLETED, WorkOrderOperationStatus.SKIPPED)),
                WorkOrderOperation.deleted == 0,
            )
        )
        if previous_open:
            raise errors.ConflictError(msg='PREVIOUS_OPERATION_NOT_COMPLETED')
        active = await db.scalar(
            select(ProductionExecution.id).where(
                ProductionExecution.work_order_operation_id == operation.id,
                ProductionExecution.status == ProductionExecutionStatus.IN_PROGRESS,
                ProductionExecution.deleted == 0,
            )
        )
        if active:
            raise errors.ConflictError(msg='OPERATION_EXECUTION_ALREADY_IN_PROGRESS')
        # Import lazily because scheduling owns workforce qualifications and already
        # depends on production for shop-floor dispatch execution.
        from backend.plugin.scheduling.service.workforce_service import workforce_service

        await workforce_service.enforce_access(
            db,
            ProductionExecutionService._operator_id(),
            operation.operation_id,
            operation.work_center_id,
        )
        from backend.plugin.production.service.esop_service import esop_service

        await esop_service.enforce_start_gate(
            db,
            order.id,
            operation.id,
            ProductionExecutionService._operator_id(),
        )
        now = timezone.now()
        execution = ProductionExecution(
            execution_no=(obj.execution_no or f'EXE-{now:%Y%m%d%H%M%S}-{uuid4().hex[:6]}').upper(),
            work_order_id=order.id,
            work_order_operation_id=operation.id,
            started_at=now,
            operator_id=ProductionExecutionService._operator_id(),
            remark=obj.remark,
        )
        db.add(execution)
        operation.status = WorkOrderOperationStatus.IN_PROGRESS
        operation.started_at = operation.started_at or now
        if order.status == WorkOrderStatus.RELEASED:
            order.status = WorkOrderStatus.IN_PROGRESS
            order.started_at = order.started_at or now
        await db.flush()
        return await ProductionExecutionService.detail(db, execution)

    @staticmethod
    async def consume(
        db: AsyncSession,
        execution_id: int,
        obj: RecordMaterialConsumption,
    ) -> MaterialConsumption:
        execution = await ProductionExecutionService._execution(db, execution_id, lock=True)
        if execution.status != ProductionExecutionStatus.IN_PROGRESS:
            raise errors.ConflictError(msg='PRODUCTION_EXECUTION_NOT_IN_PROGRESS')
        requirement = await db.scalar(
            select(WorkOrderMaterialRequirement)
            .where(
                WorkOrderMaterialRequirement.id == obj.requirement_id,
                WorkOrderMaterialRequirement.work_order_id == execution.work_order_id,
                WorkOrderMaterialRequirement.deleted == 0,
            )
            .with_for_update()
        )
        if not requirement:
            raise errors.NotFoundError(msg='WORK_ORDER_REQUIREMENT_NOT_FOUND')
        if requirement.work_order_operation_id not in (None, execution.work_order_operation_id):
            raise errors.ConflictError(msg='REQUIREMENT_OPERATION_MISMATCH')
        allocation_count = await db.scalar(
            select(func.count(WorkOrderMaterialAllocation.id)).where(
                WorkOrderMaterialAllocation.requirement_id == requirement.id,
                WorkOrderMaterialAllocation.deleted == 0,
            )
        )
        if allocation_count and not await db.scalar(
            select(WorkOrderMaterialAllocation.id).where(
                WorkOrderMaterialAllocation.requirement_id == requirement.id,
                WorkOrderMaterialAllocation.work_order_operation_id == execution.work_order_operation_id,
                WorkOrderMaterialAllocation.deleted == 0,
            )
        ):
            raise errors.ConflictError(msg='REQUIREMENT_OPERATION_MISMATCH')
        issue_line = None
        if obj.issue_line_id:
            issue_line = await db.scalar(
                select(MaterialIssueLine).where(
                    MaterialIssueLine.id == obj.issue_line_id,
                    MaterialIssueLine.requirement_id == requirement.id,
                    MaterialIssueLine.deleted == 0,
                )
            )
            if not issue_line:
                raise errors.NotFoundError(msg='MATERIAL_ISSUE_LINE_NOT_FOUND')
            consumed_from_line = await db.scalar(
                select(func.coalesce(func.sum(MaterialConsumption.quantity), 0)).where(
                    MaterialConsumption.issue_line_id == issue_line.id,
                    MaterialConsumption.deleted == 0,
                )
            )
            mounted_on_line = Decimal('0')
            try:
                from sqlalchemy.exc import OperationalError, ProgrammingError
                from backend.plugin.production.enums import StationFeedingStatus
                from backend.plugin.production.model.feeding import StationMaterialFeeding

                mounted_on_line = Decimal(
                    str(
                        await db.scalar(
                            select(func.coalesce(func.sum(StationMaterialFeeding.remaining_quantity), 0)).where(
                                StationMaterialFeeding.issue_line_id == issue_line.id,
                                StationMaterialFeeding.status.in_(
                                    [StationFeedingStatus.ACTIVE, StationFeedingStatus.QUEUED]
                                ),
                                StationMaterialFeeding.deleted == 0,
                            )
                        )
                        or 0
                    )
                )
            except (OperationalError, ProgrammingError) as exc:
                msg = str(exc).lower()
                if 'no such table' not in msg and "doesn't exist" not in msg:
                    raise
            if Decimal(consumed_from_line) + mounted_on_line + obj.quantity > issue_line.quantity - issue_line.returned_quantity:
                raise errors.ConflictError(msg='CONSUMPTION_EXCEEDS_AVAILABLE_ISSUE_LINE')
        sub_approval = None
        actual_material_id = requirement.material_id
        equiv_consume_qty = obj.quantity
        if issue_line is not None:
            actual_material_id = issue_line.material_id
            if issue_line.substitute_approval_id is not None:
                from decimal import ROUND_HALF_UP
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                sub_approval = await db.scalar(
                    select(WorkOrderSubstituteApproval)
                    .where(
                        WorkOrderSubstituteApproval.id == issue_line.substitute_approval_id,
                        WorkOrderSubstituteApproval.deleted == 0,
                    )
                    .with_for_update()
                )
                if sub_approval is not None:
                    equiv_consume_qty = (obj.quantity / sub_approval.conversion_ratio_snapshot).quantize(
                        Decimal('0.000001'), rounding=ROUND_HALF_UP
                    )

        existing_consumptions = (
            await db.scalars(
                select(MaterialConsumption).where(
                    MaterialConsumption.requirement_id == requirement.id,
                    MaterialConsumption.deleted == 0,
                )
            )
        ).all()
        consumed_equiv = Decimal('0')
        if existing_consumptions:
            # Exclude LINE_SIDE_STOCK feeding auto-consumptions (issue_line_id is None and feeding_id is not None)
            # from the ISSUE_LINE net-issued cap so mixed-mode work orders aren't falsely rejected.
            existing_consumptions = [
                c for c in existing_consumptions if not (c.issue_line_id is None and c.feeding_id is not None)
            ]
            il_ids = {c.issue_line_id for c in existing_consumptions if c.issue_line_id is not None}
            il_sub_map: dict[int, int] = {}
            if il_ids:
                for il_row in (
                    await db.scalars(
                        select(MaterialIssueLine).where(
                            MaterialIssueLine.id.in_(il_ids), MaterialIssueLine.deleted == 0
                        )
                    )
                ).all():
                    if il_row.substitute_approval_id is not None:
                        il_sub_map[il_row.id] = il_row.substitute_approval_id
            ratio_map: dict[int, Decimal] = {}
            if il_sub_map:
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                for app_row in (
                    await db.scalars(
                        select(WorkOrderSubstituteApproval).where(
                            WorkOrderSubstituteApproval.id.in_(set(il_sub_map.values())),
                            WorkOrderSubstituteApproval.deleted == 0,
                        )
                    )
                ).all():
                    ratio_map[app_row.id] = Decimal(str(app_row.conversion_ratio_snapshot))
            for c in existing_consumptions:
                app_id = il_sub_map.get(c.issue_line_id) if c.issue_line_id else None
                ratio = ratio_map.get(app_id, Decimal('1')) if app_id else Decimal('1')
                consumed_equiv += Decimal(str(c.quantity)) / ratio

        if consumed_equiv + equiv_consume_qty > requirement.issued_quantity - requirement.returned_quantity + Decimal('0.00001'):
            raise errors.ConflictError(msg='CONSUMPTION_EXCEEDS_NET_ISSUED_QUANTITY')
        now = timezone.now()
        row = MaterialConsumption(
            consumption_no=(obj.consumption_no or f'CON-{now:%Y%m%d%H%M%S}-{uuid4().hex[:6]}').upper(),
            execution_id=execution.id,
            requirement_id=requirement.id,
            issue_line_id=issue_line.id if issue_line else None,
            material_id=actual_material_id,
            lot_id=issue_line.lot_id if issue_line else None,
            quantity=obj.quantity,
            consumed_at=now,
            operator_id=ProductionExecutionService._operator_id(),
            remark=obj.remark,
        )
        db.add(row)
        if sub_approval is not None:
            sub_approval.consumed_substitute_quantity += obj.quantity
        await db.flush()
        return row

    @staticmethod
    async def complete(
        db: AsyncSession,
        execution_id: int,
        obj: CompleteProductionExecution,
    ) -> ProductionExecutionDetail:
        execution = await ProductionExecutionService._execution(db, execution_id, lock=True)
        if execution.status != ProductionExecutionStatus.IN_PROGRESS:
            raise errors.ConflictError(msg='PRODUCTION_EXECUTION_NOT_IN_PROGRESS')
        operation = await db.scalar(
            select(WorkOrderOperation)
            .where(WorkOrderOperation.id == execution.work_order_operation_id, WorkOrderOperation.deleted == 0)
            .with_for_update()
        )
        order = await db.scalar(select(WorkOrder).where(WorkOrder.id == execution.work_order_id, WorkOrder.deleted == 0))
        if not operation or not order:
            raise errors.ConflictError(msg='PRODUCTION_EXECUTION_SNAPSHOT_MISSING')
        from backend.plugin.scheduling.service.workforce_service import workforce_service

        await workforce_service.enforce_access(
            db,
            ProductionExecutionService._operator_id(),
            operation.operation_id,
            operation.work_center_id,
        )
        if operation.completed_quantity + obj.good_quantity > order.planned_quantity:
            raise errors.ConflictError(msg='OPERATION_COMPLETION_EXCEEDS_PLANNED_QUANTITY')
        now = timezone.now()
        execution.status = ProductionExecutionStatus.COMPLETED
        execution.good_quantity = obj.good_quantity
        execution.scrap_quantity = obj.scrap_quantity
        execution.completed_at = now
        execution.remark = obj.remark or execution.remark
        operation.completed_quantity += obj.good_quantity
        operation.scrap_quantity += obj.scrap_quantity
        if operation.completed_quantity >= order.planned_quantity:
            operation.status = WorkOrderOperationStatus.COMPLETED
            operation.completed_at = now
        await db.flush()
        handled_codes: set[str] = set()
        if obj.auto_consume_feeding:
            from backend.plugin.production.service.feeding_service import feeding_service

            handled_codes = await feeding_service.auto_consume_for_execution(
                db,
                order,
                operation,
                execution,
                obj.good_quantity,
                obj.scrap_quantity,
                workstation_id=obj.workstation_id,
            )
        from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

        await kernel_auto_sync.on_operation_complete(
            db,
            order,
            operation,
            execution,
            obj.good_quantity,
            obj.scrap_quantity,
            component_lots=obj.component_lots,
            excluded_material_codes=handled_codes,
        )
        return await ProductionExecutionService.detail(db, execution)


production_execution_service = ProductionExecutionService()
