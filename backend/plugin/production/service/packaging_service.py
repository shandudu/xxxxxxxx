from collections.abc import Sequence
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.material.model import Material, UnitOfMeasure
from backend.plugin.production.model import (
    PackagingHandlingUnit, PackagingHandlingUnitContent, PackagingInspection,
    PackagingLabelPrint, PackagingSpecification, PackagingTask, PackagingWeightRecord, PackagingRework,
    ProductionReport, WorkOrder,
)
from backend.plugin.production.packaging_enums import (
    HandlingUnitStatus, HandlingUnitType, PackagingInspectionResult, PackagingScanType,
    PackagingSpecStatus, PackagingTaskStatus, WeightCheckResult,
)
from backend.plugin.production.schema.packaging import (
    CreateHandlingUnit, CreatePackagingSpecification, CreatePackagingTask, InspectHandlingUnit,
    PackagingContentDetail, PackagingDashboard, PackagingHandlingUnitDetail, PackagingScanHistoryDetail,
    PackagingTaskDetail, PackagingTaskPage, PackagingLabelDocument, PackagingLabelLot, PackagingHistoryPage,
    PackagingWeightRecordDetail, PackagingInspectionDetail, PackagingLabelPrintDetail,
    StartPackagingRework, PackagingReworkDetail,
    PrintPackagingLabel, RecordPackagingWeight, ReopenHandlingUnit,
    ScanPackagingItem, SealHandlingUnit,
)
from backend.plugin.trace.enums import LotStatus, QualityStatus, SerialStatus
from backend.plugin.trace.model import MaterialLot, MaterialSerial
from backend.utils.timezone import timezone


class PackagingService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            return ctx.user_id
        except (AttributeError, ContextDoesNotExistError, LookupError):
            return None

    @staticmethod
    async def _spec(db: AsyncSession, spec_id: int, *, lock: bool = False) -> PackagingSpecification:
        stmt = select(PackagingSpecification).where(
            PackagingSpecification.id == spec_id, PackagingSpecification.deleted == 0
        )
        if lock:
            stmt = stmt.with_for_update()
        spec = await db.scalar(stmt)
        if not spec:
            raise errors.NotFoundError(msg='PACKAGING_SPEC_NOT_FOUND')
        return spec

    @staticmethod
    async def _task(db: AsyncSession, task_id: int, *, lock: bool = False) -> PackagingTask:
        stmt = select(PackagingTask).where(PackagingTask.id == task_id, PackagingTask.deleted == 0)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        task = await db.scalar(stmt)
        if not task:
            raise errors.NotFoundError(msg='PACKAGING_TASK_NOT_FOUND')
        return task

    @staticmethod
    async def _hu(db: AsyncSession, hu_id: int, *, lock: bool = False) -> PackagingHandlingUnit:
        stmt = select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.id == hu_id, PackagingHandlingUnit.deleted == 0
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        hu = await db.scalar(stmt)
        if not hu:
            raise errors.NotFoundError(msg='PACKAGING_HU_NOT_FOUND')
        return hu

    @staticmethod
    async def _lock_hu_task(db: AsyncSession, hu_id: int) -> tuple[PackagingHandlingUnit, PackagingTask]:
        # Match release_to_stock's task -> HU lock order. Re-read the HU after
        # waiting so SQLAlchemy's identity map cannot retain stale quantities.
        hu = await PackagingService._hu(db, hu_id)
        task = await PackagingService._task(db, hu.task_id, lock=True)
        hu = await PackagingService._hu(db, hu_id, lock=True)
        return hu, task

    @staticmethod
    def _invalidate_weight(hu: PackagingHandlingUnit) -> None:
        # Historical measurement rows remain intact; only the current verdict expires.
        hu.gross_weight = hu.tare_weight = hu.net_weight = None
        hu.weight_result = None

    @staticmethod
    async def _hu_detail(db: AsyncSession, hu: PackagingHandlingUnit) -> PackagingHandlingUnitDetail:
        contents = (await db.scalars(
            select(PackagingHandlingUnitContent).where(
                PackagingHandlingUnitContent.hu_id == hu.id,
                PackagingHandlingUnitContent.deleted == 0,
            ).order_by(PackagingHandlingUnitContent.id)
        )).all()
        detail = PackagingHandlingUnitDetail.model_validate(hu)
        detail.contents = [PackagingContentDetail.model_validate(item) for item in contents]
        return detail

    @staticmethod
    async def _task_detail(db: AsyncSession, task: PackagingTask) -> PackagingTaskDetail:
        units = (await db.scalars(
            select(PackagingHandlingUnit).where(
                PackagingHandlingUnit.task_id == task.id, PackagingHandlingUnit.deleted == 0
            ).order_by(PackagingHandlingUnit.id)
        )).all()
        detail = PackagingTaskDetail.model_validate(task)
        detail.handling_units = [await PackagingService._hu_detail(db, item) for item in units]
        return detail

    @staticmethod
    async def list_specifications(
        db: AsyncSession, material_id: int | None = None, status: str | None = None
    ) -> Sequence[PackagingSpecification]:
        stmt = select(PackagingSpecification).where(PackagingSpecification.deleted == 0)
        if material_id:
            stmt = stmt.where(PackagingSpecification.material_id == material_id)
        if status:
            stmt = stmt.where(PackagingSpecification.status == status)
        return (await db.scalars(stmt.order_by(PackagingSpecification.id.desc()))).all()

    @staticmethod
    async def create_specification(
        db: AsyncSession, obj: CreatePackagingSpecification
    ) -> PackagingSpecification:
        material = await db.scalar(select(Material).where(Material.id == obj.material_id, Material.deleted == 0))
        if not material:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        exists = await db.scalar(select(PackagingSpecification.id).where(
            PackagingSpecification.spec_code == obj.spec_code.upper(),
            PackagingSpecification.version == obj.version.upper(),
            PackagingSpecification.deleted == 0,
        ))
        if exists:
            raise errors.ConflictError(msg='PACKAGING_SPEC_VERSION_EXISTS')
        spec = PackagingSpecification(
            spec_code=obj.spec_code.upper(), spec_name=obj.spec_name, material_id=obj.material_id,
            units_per_carton=obj.units_per_carton, version=obj.version.upper(),
            cartons_per_pallet=obj.cartons_per_pallet, allow_mixed_lot=obj.allow_mixed_lot,
            allow_partial_carton=obj.allow_partial_carton,
            require_quality_release=obj.require_quality_release,
            require_weight_check=obj.require_weight_check,
            target_gross_weight=obj.target_gross_weight, weight_tolerance=obj.weight_tolerance,
            label_template_code=obj.label_template_code, effective_from=obj.effective_from,
            effective_to=obj.effective_to, remark=obj.remark,
        )
        db.add(spec)
        await db.flush()
        return spec

    @staticmethod
    async def set_specification_status(
        db: AsyncSession, spec_id: int, status: PackagingSpecStatus
    ) -> PackagingSpecification:
        spec = await PackagingService._spec(db, spec_id, lock=True)
        spec.status = status
        await db.flush()
        return spec

    @staticmethod
    async def list_tasks(db: AsyncSession, status: str | None = None, page: int = 1, size: int = 20) -> PackagingTaskPage:
        if page < 1 or not 1 <= size <= 100:
            raise errors.RequestError(msg='INVALID_PAGINATION')
        stmt = select(PackagingTask).where(PackagingTask.deleted == 0)
        if status:
            stmt = stmt.where(PackagingTask.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        tasks = (await db.scalars(stmt.order_by(PackagingTask.id.desc()).offset((page - 1) * size).limit(size))).all()
        return PackagingTaskPage(items=[PackagingTaskDetail.model_validate(item) for item in tasks],
                                 total=total or 0, page=page, size=size)

    @staticmethod
    async def get_task(db: AsyncSession, task_id: int) -> PackagingTaskDetail:
        return await PackagingService._task_detail(db, await PackagingService._task(db, task_id))

    @staticmethod
    async def create_task(db: AsyncSession, obj: CreatePackagingTask) -> PackagingTaskDetail:
        report = await db.scalar(select(ProductionReport).where(
            ProductionReport.id == obj.production_report_id, ProductionReport.deleted == 0
        ).with_for_update().execution_options(populate_existing=True))
        if not report:
            raise errors.NotFoundError(msg='PRODUCTION_REPORT_NOT_FOUND')
        if obj.idempotency_key:
            existing = await db.scalar(select(PackagingTask).where(
                PackagingTask.idempotency_key == obj.idempotency_key, PackagingTask.deleted == 0
            ).with_for_update().execution_options(populate_existing=True))
            if existing:
                if (
                    existing.production_report_id != obj.production_report_id
                    or existing.specification_id != obj.specification_id
                    or existing.planned_quantity != obj.planned_quantity
                ):
                    raise errors.ConflictError(msg='PACKAGING_TASK_IDEMPOTENCY_CONFLICT')
                return await PackagingService._task_detail(db, existing)
        order = await db.scalar(select(WorkOrder).where(WorkOrder.id == report.work_order_id, WorkOrder.deleted == 0))
        if not order:
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')
        spec = await PackagingService._spec(db, obj.specification_id)
        if spec.status != PackagingSpecStatus.ACTIVE or spec.material_id != order.product_material_id:
            raise errors.ConflictError(msg='PACKAGING_SPEC_NOT_ACTIVE_FOR_PRODUCT')
        existing_planned = (await db.scalars(select(PackagingTask.planned_quantity).where(
            PackagingTask.production_report_id == report.id,
            PackagingTask.status != PackagingTaskStatus.CANCELLED,
            PackagingTask.deleted == 0,
        ).with_for_update())).all()
        already_planned = sum((Decimal(qty) for qty in existing_planned), Decimal('0'))
        if already_planned + obj.planned_quantity > report.good_quantity:
            raise errors.ConflictError(msg='PACKAGING_QUANTITY_EXCEEDS_REPORT_GOOD_QUANTITY')
        number = (obj.task_no or f'PKG-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6]}').upper()
        if await db.scalar(select(PackagingTask.id).where(
            PackagingTask.task_no == number, PackagingTask.deleted == 0
        )):
            raise errors.ConflictError(msg='PACKAGING_TASK_NO_EXISTS')
        task = PackagingTask(
            task_no=number, production_report_id=report.id, work_order_id=order.id,
            material_id=order.product_material_id, specification_id=spec.id,
            planned_quantity=obj.planned_quantity, lot_id=report.lot_id,
            stock_transaction_id=report.stock_transaction_id,
            idempotency_key=obj.idempotency_key, remark=obj.remark,
        )
        db.add(task)
        await db.flush()
        return await PackagingService._task_detail(db, task)

    @staticmethod
    async def release_task(db: AsyncSession, task_id: int) -> PackagingTaskDetail:
        task = await PackagingService._task(db, task_id, lock=True)
        if task.status == PackagingTaskStatus.RELEASED:
            return await PackagingService._task_detail(db, task)
        if task.status != PackagingTaskStatus.DRAFT:
            raise errors.ConflictError(msg='PACKAGING_TASK_NOT_DRAFT')
        spec = await PackagingService._spec(db, task.specification_id)
        if spec.status != PackagingSpecStatus.ACTIVE:
            raise errors.ConflictError(msg='PACKAGING_SPEC_NOT_ACTIVE')
        if task.lot_id:
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == task.lot_id, MaterialLot.deleted == 0))
            if not lot or lot.status != LotStatus.ACTIVE:
                raise errors.ConflictError(msg='PACKAGING_LOT_NOT_ACTIVE')
            if spec.require_quality_release and lot.quality_status != QualityStatus.PASS:
                raise errors.ConflictError(msg='PACKAGING_LOT_NOT_QUALITY_RELEASED')
            if lot.expiry_date and lot.expiry_date <= timezone.now():
                raise errors.ConflictError(msg='PACKAGING_LOT_EXPIRED')
        task.status = PackagingTaskStatus.RELEASED
        await db.flush()
        return await PackagingService._task_detail(db, task)

    @staticmethod
    async def start_task(db: AsyncSession, task_id: int) -> PackagingTaskDetail:
        task = await PackagingService._task(db, task_id, lock=True)
        if task.status == PackagingTaskStatus.IN_PROGRESS:
            return await PackagingService._task_detail(db, task)
        if task.status != PackagingTaskStatus.RELEASED:
            raise errors.ConflictError(msg='PACKAGING_TASK_NOT_RELEASED')
        task.status = PackagingTaskStatus.IN_PROGRESS
        task.started_at = timezone.now()
        await db.flush()
        return await PackagingService._task_detail(db, task)

    @staticmethod
    async def create_handling_unit(
        db: AsyncSession, task_id: int, obj: CreateHandlingUnit
    ) -> PackagingHandlingUnitDetail:
        if obj.hu_type == HandlingUnitType.PALLET or obj.parent_hu_id is not None:
            raise errors.ConflictError(msg='PALLET_USE_GROUPING_API')
        task = await PackagingService._task(db, task_id, lock=True)
        if task.status not in (PackagingTaskStatus.RELEASED, PackagingTaskStatus.IN_PROGRESS):
            raise errors.ConflictError(msg='PACKAGING_TASK_NOT_OPEN')
        spec = await PackagingService._spec(db, task.specification_id)
        capacity = obj.capacity or (spec.units_per_carton if obj.hu_type == HandlingUnitType.CARTON else task.planned_quantity)
        code = (obj.hu_code or f'HU-{obj.hu_type.value}-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6]}').upper()
        if await db.scalar(select(PackagingHandlingUnit.id).where(
            PackagingHandlingUnit.hu_code == code, PackagingHandlingUnit.deleted == 0
        )):
            raise errors.ConflictError(msg='PACKAGING_HU_CODE_EXISTS')
        hu = PackagingHandlingUnit(
            hu_code=code, task_id=task.id, hu_type=obj.hu_type, capacity=capacity,
            parent_hu_id=obj.parent_hu_id, remark=obj.remark,
        )
        db.add(hu)
        if task.status == PackagingTaskStatus.RELEASED:
            task.status = PackagingTaskStatus.IN_PROGRESS
            task.started_at = timezone.now()
        await db.flush()
        return await PackagingService._hu_detail(db, hu)

    @staticmethod
    async def get_handling_unit(db: AsyncSession, hu_code: str) -> PackagingHandlingUnitDetail:
        code = hu_code.strip().upper()
        if not code or len(code) > 120:
            raise errors.RequestError(msg='INVALID_PACKAGING_HU_CODE')
        hu = await db.scalar(select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.hu_code == code, PackagingHandlingUnit.deleted == 0
        ))
        if not hu:
            raise errors.NotFoundError(msg='PACKAGING_HU_NOT_FOUND')
        return await PackagingService._hu_detail(db, hu)

    @staticmethod
    async def scan_item(
        db: AsyncSession, hu_id: int, obj: ScanPackagingItem
    ) -> PackagingHandlingUnitDetail:
        hu, task = await PackagingService._lock_hu_task(db, hu_id)
        existing = await db.scalar(select(PackagingHandlingUnitContent).where(
            PackagingHandlingUnitContent.scan_key == obj.idempotency_key,
            PackagingHandlingUnitContent.deleted == 0,
        ).with_for_update())
        if existing:
            requested_quantity = obj.quantity
            if existing.scan_type == PackagingScanType.SERIAL and requested_quantity is None:
                requested_quantity = Decimal('1')
            if (
                existing.hu_id != hu_id
                or existing.scanned_code != obj.code
                or existing.quantity != requested_quantity
            ):
                raise errors.ConflictError(msg='PACKAGING_SCAN_KEY_REUSED')
            return await PackagingService._hu_detail(db, hu)
        if hu.status != HandlingUnitStatus.OPEN:
            raise errors.ConflictError(msg='PACKAGING_HU_NOT_OPEN')
        if task.status not in (PackagingTaskStatus.RELEASED, PackagingTaskStatus.IN_PROGRESS):
            raise errors.ConflictError(msg='PACKAGING_TASK_NOT_OPEN')
        spec = await PackagingService._spec(db, task.specification_id)
        if await db.scalar(select(PackagingRework.id).where(
            PackagingRework.hu_id == hu_id, PackagingRework.reinspection_id.is_(None), PackagingRework.deleted == 0,
        ).with_for_update()):
            raise errors.ConflictError(msg='PACKAGING_REWORK_CONTENT_FROZEN')
        serial = await db.scalar(select(MaterialSerial).where(
            MaterialSerial.serial_no == obj.code, MaterialSerial.deleted == 0
        ).with_for_update().execution_options(populate_existing=True))
        lot: MaterialLot | None
        if serial:
            if obj.quantity is not None and obj.quantity != Decimal('1'):
                raise errors.ConflictError(msg='SERIAL_SCAN_QUANTITY_MUST_BE_ONE')
            if serial.status != SerialStatus.ACTIVE:
                raise errors.ConflictError(msg='PACKAGING_SERIAL_NOT_ACTIVE')
            if spec.require_quality_release and serial.quality_status != QualityStatus.PASS:
                raise errors.ConflictError(msg='PACKAGING_SERIAL_NOT_QUALITY_RELEASED')
            duplicate = await db.scalar(
                select(PackagingHandlingUnitContent.id)
                .join(PackagingHandlingUnit, PackagingHandlingUnit.id == PackagingHandlingUnitContent.hu_id)
                .where(
                    PackagingHandlingUnitContent.serial_id == serial.id,
                    PackagingHandlingUnitContent.deleted == 0,
                    PackagingHandlingUnit.status != HandlingUnitStatus.VOIDED,
                    PackagingHandlingUnit.deleted == 0,
                ).with_for_update()
            )
            if duplicate:
                raise errors.ConflictError(msg='PACKAGING_SERIAL_ALREADY_PACKED')
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == serial.lot_id, MaterialLot.deleted == 0)) if serial.lot_id else None
            scan_type, quantity = PackagingScanType.SERIAL, Decimal('1')
        else:
            lot = await db.scalar(select(MaterialLot).where(
                MaterialLot.lot_no == obj.code, MaterialLot.deleted == 0
            ))
            if not lot:
                raise errors.NotFoundError(msg='PACKAGING_LOT_OR_SERIAL_NOT_FOUND')
            if obj.quantity is None:
                raise errors.ConflictError(msg='LOT_SCAN_QUANTITY_REQUIRED')
            scan_type, quantity = PackagingScanType.LOT, obj.quantity
        if (serial and serial.material_id != task.material_id) or (lot and lot.material_id != task.material_id):
            raise errors.ConflictError(msg='PACKAGING_MATERIAL_MISMATCH')
        if lot:
            if lot.status != LotStatus.ACTIVE:
                raise errors.ConflictError(msg='PACKAGING_LOT_NOT_ACTIVE')
            if spec.require_quality_release and lot.quality_status != QualityStatus.PASS:
                raise errors.ConflictError(msg='PACKAGING_LOT_NOT_QUALITY_RELEASED')
            if lot.expiry_date and lot.expiry_date <= timezone.now():
                raise errors.ConflictError(msg='PACKAGING_LOT_EXPIRED')
        # A task is sourced by one immutable production report. Enforce exact bidirectional
        # lot alignment (both lot-bound tasks rejecting lotless scans and lotless tasks rejecting lot scans).
        scanned_lot_id = lot.id if lot else None
        if scanned_lot_id != task.lot_id:
            raise errors.ConflictError(msg='PACKAGING_LOT_NOT_FROM_REPORT')
        if hu.quantity + quantity > hu.capacity:
            raise errors.ConflictError(msg='PACKAGING_HU_CAPACITY_EXCEEDED')
        if task.packed_quantity + quantity > task.planned_quantity:
            raise errors.ConflictError(msg='PACKAGING_TASK_QUANTITY_EXCEEDED')
        content = PackagingHandlingUnitContent(
            hu_id=hu.id, material_id=task.material_id, production_report_id=task.production_report_id,
            scan_type=scan_type, scanned_code=obj.code, quantity=quantity,
            scan_key=obj.idempotency_key, lot_id=lot.id if lot else None,
            serial_id=serial.id if serial else None, scanned_by=PackagingService._operator_id(),
        )
        db.add(content)
        hu.quantity += quantity
        PackagingService._invalidate_weight(hu)
        hu.version += 1
        task.packed_quantity += quantity
        if task.status == PackagingTaskStatus.RELEASED:
            task.status = PackagingTaskStatus.IN_PROGRESS
            task.started_at = timezone.now()
        await db.flush()
        return await PackagingService._hu_detail(db, hu)

    @staticmethod
    async def record_weight(
        db: AsyncSession, hu_id: int, obj: RecordPackagingWeight
    ) -> PackagingWeightRecord:
        existing = await db.scalar(select(PackagingWeightRecord).where(
            PackagingWeightRecord.idempotency_key == obj.idempotency_key,
            PackagingWeightRecord.deleted == 0,
        ))
        if existing:
            if (
                existing.hu_id != hu_id
                or existing.gross_weight != obj.gross_weight
                or existing.tare_weight != obj.tare_weight
            ):
                raise errors.ConflictError(msg='PACKAGING_WEIGHT_IDEMPOTENCY_CONFLICT')
            return existing
        hu = await PackagingService._hu(db, hu_id, lock=True)
        if hu.status != HandlingUnitStatus.OPEN:
            raise errors.ConflictError(msg='PACKAGING_HU_NOT_OPEN')
        task = await PackagingService._task(db, hu.task_id)
        spec = await PackagingService._spec(db, task.specification_id)
        net = obj.gross_weight - obj.tare_weight
        if spec.require_weight_check:
            lower = spec.target_gross_weight - spec.weight_tolerance
            upper = spec.target_gross_weight + spec.weight_tolerance
            result = WeightCheckResult.PASS if lower <= obj.gross_weight <= upper else WeightCheckResult.FAIL
        else:
            result = WeightCheckResult.NOT_REQUIRED
        record = PackagingWeightRecord(
            hu_id=hu.id, gross_weight=obj.gross_weight, tare_weight=obj.tare_weight,
            net_weight=net, result=result, idempotency_key=obj.idempotency_key,
            measured_by=PackagingService._operator_id(), remark=obj.remark,
        )
        db.add(record)
        hu.gross_weight, hu.tare_weight, hu.net_weight, hu.weight_result = obj.gross_weight, obj.tare_weight, net, result
        hu.version += 1
        await db.flush()
        return record

    @staticmethod
    async def seal_handling_unit(
        db: AsyncSession, hu_id: int, obj: SealHandlingUnit
    ) -> PackagingHandlingUnitDetail:
        hu, task = await PackagingService._lock_hu_task(db, hu_id)
        if hu.status == HandlingUnitStatus.SEALED:
            return await PackagingService._hu_detail(db, hu)
        if hu.status != HandlingUnitStatus.OPEN or hu.quantity <= 0:
            raise errors.ConflictError(msg='PACKAGING_HU_NOT_SEALABLE')
        spec = await PackagingService._spec(db, task.specification_id)
        if hu.quantity < hu.capacity and not spec.allow_partial_carton:
            raise errors.ConflictError(msg='PARTIAL_CARTON_NOT_ALLOWED')
        if spec.require_weight_check and hu.weight_result != WeightCheckResult.PASS:
            raise errors.ConflictError(msg='PACKAGING_WEIGHT_CHECK_NOT_PASSED')
        hu.status = HandlingUnitStatus.SEALED
        hu.sealed_at = timezone.now()
        hu.version += 1
        if obj.remark:
            hu.remark = obj.remark
        await db.flush()
        open_units = await db.scalar(
            select(PackagingHandlingUnit.id)
            .where(
                PackagingHandlingUnit.task_id == task.id,
                PackagingHandlingUnit.deleted == 0,
                PackagingHandlingUnit.status == HandlingUnitStatus.OPEN,
            )
            .limit(1)
            .with_for_update()
        )
        if task.packed_quantity == task.planned_quantity and not open_units:
            task.status = PackagingTaskStatus.PACKED
            task.packed_at = timezone.now()
        await db.flush()
        return await PackagingService._hu_detail(db, hu)

    @staticmethod
    async def reopen_handling_unit(
        db: AsyncSession, hu_id: int, obj: ReopenHandlingUnit
    ) -> PackagingHandlingUnitDetail:
        hu, task = await PackagingService._lock_hu_task(db, hu_id)
        if hu.status != HandlingUnitStatus.SEALED:
            raise errors.ConflictError(msg='ONLY_SEALED_HU_CAN_REOPEN')
        if task.status == PackagingTaskStatus.RELEASED_TO_STOCK:
            raise errors.ConflictError(msg='STORED_PACKAGING_CANNOT_REOPEN')
        hu.status = HandlingUnitStatus.OPEN
        PackagingService._invalidate_weight(hu)
        hu.sealed_at = None
        hu.remark = obj.reason
        hu.version += 1
        task.status = PackagingTaskStatus.IN_PROGRESS
        task.packed_at = None
        await db.flush()
        return await PackagingService._hu_detail(db, hu)

    @staticmethod
    async def inspect_handling_unit(
        db: AsyncSession, hu_id: int, obj: InspectHandlingUnit
    ) -> PackagingInspection:
        hu, task = await PackagingService._lock_hu_task(db, hu_id)
        existing = await db.scalar(select(PackagingInspection).where(
            PackagingInspection.idempotency_key == obj.idempotency_key,
            PackagingInspection.deleted == 0,
        ).with_for_update())
        if existing:
            if (existing.hu_id != hu_id or existing.result != obj.result
                or existing.appearance_passed != obj.appearance_passed
                or existing.quantity_passed != obj.quantity_passed
                or existing.label_passed != obj.label_passed or existing.notes != obj.notes):
                raise errors.ConflictError(msg='PACKAGING_INSPECTION_IDEMPOTENCY_CONFLICT')
            return existing
        if hu.status != HandlingUnitStatus.SEALED:
            raise errors.ConflictError(msg='PACKAGING_HU_NOT_INSPECTABLE')
        rework = await db.scalar(select(PackagingRework).where(
            PackagingRework.hu_id == hu_id, PackagingRework.reinspection_id.is_(None), PackagingRework.deleted == 0,
        ).with_for_update())
        if (rework or obj.result == PackagingInspectionResult.FAIL) and not (obj.notes and obj.notes.strip()):
            raise errors.ConflictError(msg='PACKAGING_INSPECTION_NOTES_REQUIRED')
        if obj.result == PackagingInspectionResult.PASS and not (
            obj.appearance_passed and obj.quantity_passed and obj.label_passed
        ):
            raise errors.ConflictError(msg='PACKAGING_PASS_CHECKS_INCONSISTENT')
        inspection = PackagingInspection(
            hu_id=hu.id, result=obj.result, idempotency_key=obj.idempotency_key,
            appearance_passed=obj.appearance_passed, quantity_passed=obj.quantity_passed,
            label_passed=obj.label_passed, inspected_by=PackagingService._operator_id(), notes=obj.notes,
        )
        db.add(inspection)
        await db.flush()
        if rework:
            rework.reinspection_id = inspection.id
            rework.completed_at = timezone.now()
        if obj.result == PackagingInspectionResult.PASS:
            hu.status, hu.released_at = HandlingUnitStatus.RELEASED, timezone.now()
        else:
            hu.status = HandlingUnitStatus.QUALITY_HOLD
            hu.released_at = None
        hu.version += 1
        await db.flush()
        return inspection

    @staticmethod
    async def start_rework(db: AsyncSession, hu_id: int, obj: StartPackagingRework) -> PackagingRework:
        hu, task = await PackagingService._lock_hu_task(db, hu_id)
        existing = await db.scalar(select(PackagingRework).where(
            PackagingRework.idempotency_key == obj.idempotency_key,
        ).with_for_update())
        if existing:
            if existing.hu_id != hu_id or existing.reason != obj.reason or existing.instructions != obj.instructions:
                raise errors.ConflictError(msg='PACKAGING_REWORK_IDEMPOTENCY_CONFLICT')
            return existing
        if hu.status != HandlingUnitStatus.QUALITY_HOLD or task.status not in (
            PackagingTaskStatus.IN_PROGRESS, PackagingTaskStatus.PACKED, PackagingTaskStatus.INSPECTING,
        ):
            raise errors.ConflictError(msg='PACKAGING_REWORK_NOT_ALLOWED')
        if not obj.reason.strip() or not obj.instructions.strip():
            raise errors.RequestError(msg='PACKAGING_REWORK_REASON_REQUIRED')
        failed = await db.scalar(select(PackagingInspection).where(
            PackagingInspection.hu_id == hu_id, PackagingInspection.deleted == 0,
        ).order_by(PackagingInspection.id.desc()).limit(1).with_for_update())
        if not failed or failed.result != PackagingInspectionResult.FAIL:
            raise errors.ConflictError(msg='PACKAGING_REWORK_FAILED_INSPECTION_REQUIRED')
        record = PackagingRework(hu_id=hu_id, failed_inspection_id=failed.id, idempotency_key=obj.idempotency_key,
                                 reason=obj.reason, instructions=obj.instructions, started_by=PackagingService._operator_id())
        db.add(record)
        hu.status = HandlingUnitStatus.OPEN
        hu.sealed_at = hu.released_at = None
        hu.version += 1
        PackagingService._invalidate_weight(hu)
        task.status = PackagingTaskStatus.IN_PROGRESS
        task.packed_at = None
        await db.flush()
        return record

    @staticmethod
    async def print_label(
        db: AsyncSession, hu_id: int, obj: PrintPackagingLabel
    ) -> PackagingLabelPrint:
        existing = await db.scalar(select(PackagingLabelPrint).where(
            PackagingLabelPrint.idempotency_key == obj.idempotency_key,
            PackagingLabelPrint.deleted == 0,
        ))
        if existing:
            if existing.hu_id != hu_id or existing.copies != obj.copies:
                raise errors.ConflictError(msg='PACKAGING_LABEL_IDEMPOTENCY_CONFLICT')
            return existing
        hu = await PackagingService._hu(db, hu_id, lock=True)
        if obj.expected_version is not None and obj.expected_version != hu.version:
            raise errors.ConflictError(msg='PACKAGING_LABEL_PREVIEW_STALE')
        if hu.hu_type == HandlingUnitType.PALLET:
            raise errors.ConflictError(msg='PALLET_USE_GROUPING_API')
        if hu.status not in (HandlingUnitStatus.SEALED, HandlingUnitStatus.RELEASED, HandlingUnitStatus.STORED):
            raise errors.ConflictError(msg='PACKAGING_LABEL_REQUIRES_SEALED_HU')
        task = await PackagingService._task(db, hu.task_id)
        spec = await PackagingService._spec(db, task.specification_id)
        template = obj.template_code or spec.label_template_code
        if not template:
            raise errors.ConflictError(msg='PACKAGING_LABEL_TEMPLATE_REQUIRED')
        previous = await db.scalar(select(PackagingLabelPrint.id).where(
            PackagingLabelPrint.hu_id == hu_id, PackagingLabelPrint.deleted == 0,
        ).limit(1).with_for_update())
        if previous and not (obj.reason and obj.reason.strip()):
            raise errors.ConflictError(msg='PACKAGING_LABEL_REPRINT_REASON_REQUIRED')
        record = PackagingLabelPrint(
            hu_id=hu.id, template_code=template, copies=obj.copies,
            printer_name=obj.printer_name, idempotency_key=obj.idempotency_key,
            printed_by=PackagingService._operator_id(), reason=obj.reason,
        )
        db.add(record)
        await db.flush()
        return record

    @staticmethod
    async def release_to_stock(db: AsyncSession, task_id: int) -> PackagingTaskDetail:
        from backend.plugin.inventory.service.hu_stock_guard import HuStockGuard
        source = await PackagingService._task(db, task_id)
        await HuStockGuard.lock_materials(db, [source.material_id])
        task = await PackagingService._task(db, task_id, lock=True)
        if task.status == PackagingTaskStatus.RELEASED_TO_STOCK:
            return await PackagingService._task_detail(db, task)
        if task.status in (
            PackagingTaskStatus.DRAFT,
            PackagingTaskStatus.CANCELLED,
            PackagingTaskStatus.SUSPENDED,
            PackagingTaskStatus.CLOSED,
        ):
            raise errors.ConflictError(msg='PACKAGING_TASK_NOT_READY_FOR_STOCK')
        if task.packed_quantity != task.planned_quantity or not task.stock_transaction_id:
            raise errors.ConflictError(msg='PACKAGING_TASK_NOT_READY_FOR_STOCK')
        spec = await PackagingService._spec(db, task.specification_id)
        units = (await db.scalars(select(PackagingHandlingUnit).where(
            PackagingHandlingUnit.task_id == task.id,
            PackagingHandlingUnit.deleted == 0,
            PackagingHandlingUnit.status != HandlingUnitStatus.VOIDED,
        ).with_for_update())).all()
        if not units:
            raise errors.ConflictError(msg='PACKAGING_TASK_HAS_NO_HU')
        open_rework = await db.scalar(
            select(PackagingRework.id)
            .where(
                PackagingRework.hu_id.in_([item.id for item in units]),
                PackagingRework.reinspection_id.is_(None),
                PackagingRework.deleted == 0,
            )
            .limit(1)
            .with_for_update()
        )
        if open_rework:
            raise errors.ConflictError(msg='PACKAGING_REWORK_REINSPECTION_REQUIRED')
        allowed = {HandlingUnitStatus.RELEASED} if spec.require_quality_release else {
            HandlingUnitStatus.SEALED, HandlingUnitStatus.RELEASED
        }
        if any(item.status not in allowed for item in units):
            raise errors.ConflictError(msg='PACKAGING_HU_NOT_RELEASED')
        # ProductionReport already posted the stock quantity. Packaging release links that
        # immutable transaction and changes HU availability only; it must not post it twice.
        now = timezone.now()
        for item in units:
            item.status, item.stored_at, item.version = HandlingUnitStatus.STORED, now, item.version + 1
        task.status, task.released_at = PackagingTaskStatus.RELEASED_TO_STOCK, now
        await db.flush()
        if await HuStockGuard.enabled(db, task.material_id):
            await HuStockGuard.reconcile(db, task.material_id)
        return await PackagingService._task_detail(db, task)

    @staticmethod
    async def label_document(db: AsyncSession, hu_id: int) -> PackagingLabelDocument:
        hu = await PackagingService._hu(db, hu_id)
        if hu.hu_type == HandlingUnitType.PALLET:
            raise errors.ConflictError(msg='PALLET_USE_GROUPING_API')
        if hu.status not in (HandlingUnitStatus.SEALED, HandlingUnitStatus.RELEASED, HandlingUnitStatus.STORED):
            raise errors.ConflictError(msg='PACKAGING_LABEL_REQUIRES_SEALED_HU')
        task = await PackagingService._task(db, hu.task_id)
        spec = await PackagingService._spec(db, task.specification_id)
        if spec.label_template_code != 'FG-CARTON-V1':
            raise errors.ConflictError(msg='PACKAGING_LABEL_TEMPLATE_UNSUPPORTED')
        material = await db.get(Material, task.material_id)
        order = await db.get(WorkOrder, task.work_order_id)
        if not material or not order:
            raise errors.NotFoundError(msg='PACKAGING_LABEL_SOURCE_NOT_FOUND')
        detail = await PackagingService._hu_detail(db, hu)
        unit = await db.get(UnitOfMeasure, material.base_unit_id)
        lot_ids = {item.lot_id for item in detail.contents if item.lot_id}
        lots = (await db.scalars(select(MaterialLot).where(MaterialLot.id.in_(lot_ids)).order_by(MaterialLot.id))).all() if lot_ids else []
        return PackagingLabelDocument(hu_code=hu.hu_code, version=hu.version, material_code=material.material_code,
                                      material_name=material.material_name, work_order_no=order.work_order_no,
                                      quantity=hu.quantity, template_code=spec.label_template_code, contents=detail.contents,
                                      unit=(unit.symbol or unit.unit_code) if unit else '-',
                                      lots=[PackagingLabelLot(lot_no=lot.lot_no, production_date=lot.production_date,
                                                             expiry_date=lot.expiry_date) for lot in lots])

    @staticmethod
    async def history(db: AsyncSession, hu_id: int, kind: str, page: int = 1, size: int = 20) -> PackagingHistoryPage:
        sources = {
            'SCAN': (PackagingHandlingUnitContent, PackagingScanHistoryDetail),
            'WEIGHT': (PackagingWeightRecord, PackagingWeightRecordDetail),
            'INSPECTION': (PackagingInspection, PackagingInspectionDetail),
            'LABEL': (PackagingLabelPrint, PackagingLabelPrintDetail),
            'REWORK': (PackagingRework, PackagingReworkDetail),
        }
        if kind not in sources or page < 1 or not 1 <= size <= 100:
            raise errors.RequestError(msg='INVALID_PACKAGING_HISTORY_QUERY')
        await PackagingService._hu(db, hu_id)
        model, schema = sources[kind]
        filters = (model.hu_id == hu_id, model.deleted == 0)
        total = await db.scalar(select(func.count()).select_from(model).where(*filters))
        records = (await db.scalars(select(model).where(*filters).order_by(model.created_time.desc(), model.id.desc())
                                   .offset((page - 1) * size).limit(size))).all()
        return PackagingHistoryPage(kind=kind, page=page, size=size, total=total or 0,
                                    items=[schema.model_validate(item).model_dump() for item in records])

    @staticmethod
    async def dashboard(db: AsyncSession) -> PackagingDashboard:
        def count_when(condition):
            return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

        tasks = (await db.execute(select(
            count_when(PackagingTask.status == PackagingTaskStatus.DRAFT),
            count_when(PackagingTask.status.in_([PackagingTaskStatus.RELEASED, PackagingTaskStatus.IN_PROGRESS])),
            count_when(PackagingTask.status == PackagingTaskStatus.PACKED),
            count_when(PackagingTask.status == PackagingTaskStatus.RELEASED_TO_STOCK),
            func.coalesce(func.sum(PackagingTask.planned_quantity), 0),
            func.coalesce(func.sum(PackagingTask.packed_quantity), 0),
        ).where(PackagingTask.deleted == 0))).one()
        units = (await db.execute(select(
            count_when(PackagingHandlingUnit.status == HandlingUnitStatus.OPEN),
            count_when(PackagingHandlingUnit.status == HandlingUnitStatus.QUALITY_HOLD),
        ).where(PackagingHandlingUnit.deleted == 0))).one()
        return PackagingDashboard(
            draft_tasks=tasks[0], active_tasks=tasks[1], packed_tasks=tasks[2], released_tasks=tasks[3],
            planned_quantity=tasks[4], packed_quantity=tasks[5], open_handling_units=units[0], held_handling_units=units[1],
        )


packaging_service = PackagingService()
