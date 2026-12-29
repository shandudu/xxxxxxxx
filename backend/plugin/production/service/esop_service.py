"""Controlled eSOP versions, frozen work-order snapshots, confirmations, and First Article Inspection (FAI) gates."""

from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.app.admin.model.user import User
from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.material.model import Material
from backend.plugin.production.enums import (
    EsopDocumentStatus,
    FaiStatus,
    WorkOrderOperationStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    EsopConfirmation,
    EsopDocument,
    FirstArticleInspection,
    WorkOrder,
    WorkOrderOperation,
    WorkOrderOperationEsop,
)
from backend.plugin.production.schema.esop import (
    ConfirmEsopInput,
    CreateEsopDocument,
    EsopConfirmationDetail,
    EsopDocumentDetail,
    EsopStepItem,
    ExecutionGateStatus,
    FaiDecisionInput,
    FaiDetail,
    FaiMeasurementItem,
    FaiOverrideInput,
    SubmitFaiInput,
    UpdateEsopDocument,
    WorkOrderOperationEsopDetail,
)
from backend.plugin.routing.model import Operation
from backend.utils.timezone import timezone


def _enum_val(value) -> str:
    return value.value if hasattr(value, 'value') else str(value)


def _dump_steps(steps: list[EsopStepItem]) -> str | None:
    if not steps:
        return None
    return json.dumps([item.model_dump() for item in steps], ensure_ascii=False)


def _load_steps(raw: str | None) -> list[EsopStepItem]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [EsopStepItem.model_validate(item) for item in data] if isinstance(data, list) else []
    except Exception:
        return []


def _dump_measurements(items: list[FaiMeasurementItem]) -> str | None:
    if not items:
        return None
    return json.dumps([item.model_dump() for item in items], ensure_ascii=False)


def _load_measurements(raw: str | None) -> list[FaiMeasurementItem]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [FaiMeasurementItem.model_validate(item) for item in data] if isinstance(data, list) else []
    except Exception:
        return []


class EsopService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            uid = ctx.user_id
            return int(uid) if uid is not None else None
        except (AttributeError, ContextDoesNotExistError, LookupError, TypeError, ValueError):
            return None

    @staticmethod
    async def _active_user(db: AsyncSession, user_id: int | None) -> User:
        if user_id is None:
            raise errors.ConflictError(msg='ESOP_OPERATOR_NOT_ACTIVE')
        user = await db.scalar(
            select(User).where(User.id == user_id, User.deleted == 0, User.status == 1)
        )
        if not user:
            raise errors.ConflictError(msg='ESOP_OPERATOR_NOT_ACTIVE')
        return user

    @staticmethod
    async def _doc_detail(db: AsyncSession, doc: EsopDocument) -> EsopDocumentDetail:
        op = await db.scalar(select(Operation).where(Operation.id == doc.operation_id, Operation.deleted == 0))
        mat = (
            await db.scalar(select(Material).where(Material.id == doc.material_id, Material.deleted == 0))
            if doc.material_id
            else None
        )
        return EsopDocumentDetail(
            id=doc.id,
            doc_code=doc.doc_code,
            doc_title=doc.doc_title,
            version=doc.version,
            operation_id=doc.operation_id,
            material_id=doc.material_id,
            content_type=_enum_val(doc.content_type),
            attachment_url=doc.attachment_url,
            steps=_load_steps(doc.steps_json),
            require_confirmation=doc.require_confirmation,
            require_fai=doc.require_fai,
            status=_enum_val(doc.status),
            published_at=doc.published_at,
            published_by=doc.published_by,
            remark=doc.remark,
            created_time=doc.created_time,
            operation_code=op.operation_code if op else '',
            operation_name=op.operation_name if op else '',
            material_code=mat.material_code if mat else None,
            material_name=mat.material_name if mat else None,
        )

    @staticmethod
    async def _fai_detail(db: AsyncSession, fai: FirstArticleInspection) -> FaiDetail:
        wo = await db.scalar(select(WorkOrder).where(WorkOrder.id == fai.work_order_id, WorkOrder.deleted == 0))
        op = await db.scalar(
            select(WorkOrderOperation).where(
                WorkOrderOperation.id == fai.work_order_operation_id,
                WorkOrderOperation.deleted == 0,
            )
        )
        return FaiDetail(
            id=fai.id,
            fai_no=fai.fai_no,
            work_order_id=fai.work_order_id,
            work_order_operation_id=fai.work_order_operation_id,
            wo_operation_esop_id=fai.wo_operation_esop_id,
            attempt_no=fai.attempt_no,
            sample_quantity=fai.sample_quantity,
            status=_enum_val(fai.status),
            measurements=_load_measurements(fai.measurements_json),
            result_summary=fai.result_summary,
            submitted_by=fai.submitted_by,
            submitted_at=fai.submitted_at,
            decided_by=fai.decided_by,
            decided_at=fai.decided_at,
            decision_reason=fai.decision_reason,
            override_by=fai.override_by,
            override_at=fai.override_at,
            override_reason=fai.override_reason,
            work_order_no=wo.work_order_no if wo else '',
            operation_name=op.operation_name_snapshot if op else '',
        )

    @staticmethod
    async def _validate_scope(db: AsyncSession, operation_id: int, material_id: int | None) -> None:
        op = await db.scalar(select(Operation).where(Operation.id == operation_id, Operation.deleted == 0))
        if not op:
            raise errors.NotFoundError(msg='OPERATION_NOT_FOUND')
        if material_id is not None:
            mat = await db.scalar(select(Material).where(Material.id == material_id, Material.deleted == 0))
            if not mat:
                raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')

    # ---------------- eSOP Version Library ----------------

    @staticmethod
    async def list_documents(
        db: AsyncSession,
        operation_id: int | None = None,
        material_id: int | None = None,
        status: str | None = None,
    ) -> list[EsopDocumentDetail]:
        stmt = select(EsopDocument).where(EsopDocument.deleted == 0)
        if operation_id is not None:
            stmt = stmt.where(EsopDocument.operation_id == operation_id)
        if material_id is not None:
            stmt = stmt.where(EsopDocument.material_id == material_id)
        if status:
            stmt = stmt.where(EsopDocument.status == status.strip().upper())
        rows = (await db.scalars(stmt.order_by(EsopDocument.id.desc()))).all()
        return [await EsopService._doc_detail(db, r) for r in rows]

    @staticmethod
    async def get_document(db: AsyncSession, doc_id: int) -> EsopDocumentDetail:
        doc = await db.scalar(select(EsopDocument).where(EsopDocument.id == doc_id, EsopDocument.deleted == 0))
        if not doc:
            raise errors.NotFoundError(msg='ESOP_DOCUMENT_NOT_FOUND')
        return await EsopService._doc_detail(db, doc)

    @staticmethod
    async def create_document(db: AsyncSession, obj: CreateEsopDocument) -> EsopDocumentDetail:
        await EsopService._validate_scope(db, obj.operation_id, obj.material_id)
        dup = await db.scalar(
            select(EsopDocument.id).where(
                EsopDocument.doc_code == obj.doc_code,
                EsopDocument.version == obj.version,
                EsopDocument.deleted == 0,
            )
        )
        if dup:
            raise errors.ConflictError(msg='ESOP_VERSION_ALREADY_EXISTS')
        doc = EsopDocument(
            doc_code=obj.doc_code,
            doc_title=obj.doc_title,
            version=obj.version,
            operation_id=obj.operation_id,
            material_id=obj.material_id,
            content_type=_enum_val(obj.content_type),
            attachment_url=obj.attachment_url,
            steps_json=_dump_steps(obj.steps),
            require_confirmation=obj.require_confirmation,
            require_fai=obj.require_fai,
            status=EsopDocumentStatus.DRAFT.value,
            remark=obj.remark,
        )
        db.add(doc)
        await db.flush()
        return await EsopService._doc_detail(db, doc)

    @staticmethod
    async def update_document(db: AsyncSession, doc_id: int, obj: UpdateEsopDocument) -> EsopDocumentDetail:
        doc = await db.scalar(
            select(EsopDocument)
            .where(EsopDocument.id == doc_id, EsopDocument.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not doc:
            raise errors.NotFoundError(msg='ESOP_DOCUMENT_NOT_FOUND')
        if _enum_val(doc.status) != EsopDocumentStatus.DRAFT.value:
            raise errors.ConflictError(msg='ESOP_VERSION_IMMUTABLE')
        await EsopService._validate_scope(db, obj.operation_id, obj.material_id)
        dup = await db.scalar(
            select(EsopDocument.id).where(
                EsopDocument.doc_code == obj.doc_code,
                EsopDocument.version == obj.version,
                EsopDocument.id != doc.id,
                EsopDocument.deleted == 0,
            )
        )
        if dup:
            raise errors.ConflictError(msg='ESOP_VERSION_ALREADY_EXISTS')
        doc.doc_code = obj.doc_code
        doc.doc_title = obj.doc_title
        doc.version = obj.version
        doc.operation_id = obj.operation_id
        doc.material_id = obj.material_id
        doc.content_type = _enum_val(obj.content_type)
        doc.attachment_url = obj.attachment_url
        doc.steps_json = _dump_steps(obj.steps)
        doc.require_confirmation = obj.require_confirmation
        doc.require_fai = obj.require_fai
        doc.remark = obj.remark
        await db.flush()
        return await EsopService._doc_detail(db, doc)

    @staticmethod
    async def publish_document(db: AsyncSession, doc_id: int) -> EsopDocumentDetail:
        op_id = await db.scalar(
            select(EsopDocument.operation_id).where(EsopDocument.id == doc_id, EsopDocument.deleted == 0)
        )
        if not op_id:
            raise errors.NotFoundError(msg='ESOP_DOCUMENT_NOT_FOUND')
        # Canonical lock order: Operation -> EsopDocument (prevents concurrent dual ACTIVE in same scope)
        await db.scalar(
            select(Operation.id)
            .where(Operation.id == op_id, Operation.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        doc = await db.scalar(
            select(EsopDocument)
            .where(EsopDocument.id == doc_id, EsopDocument.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not doc:
            raise errors.NotFoundError(msg='ESOP_DOCUMENT_NOT_FOUND')
        if _enum_val(doc.status) == EsopDocumentStatus.ACTIVE.value:
            return await EsopService._doc_detail(db, doc)
        if _enum_val(doc.status) != EsopDocumentStatus.DRAFT.value:
            raise errors.ConflictError(msg='ESOP_VERSION_IMMUTABLE')

        publisher_id = EsopService._operator_id()
        if publisher_id is not None:
            await EsopService._active_user(db, publisher_id)

        scope_filter = (
            EsopDocument.material_id == doc.material_id
            if doc.material_id is not None
            else EsopDocument.material_id.is_(None)
        )
        prior_active = (
            await db.scalars(
                select(EsopDocument)
                .where(
                    EsopDocument.operation_id == doc.operation_id,
                    scope_filter,
                    EsopDocument.status == EsopDocumentStatus.ACTIVE.value,
                    EsopDocument.id != doc.id,
                    EsopDocument.deleted == 0,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        for old_doc in prior_active:
            old_doc.status = EsopDocumentStatus.OBSOLETE.value

        doc.status = EsopDocumentStatus.ACTIVE.value
        doc.published_at = timezone.now()
        doc.published_by = publisher_id
        await db.flush()
        return await EsopService._doc_detail(db, doc)

    @staticmethod
    async def obsolete_document(db: AsyncSession, doc_id: int) -> EsopDocumentDetail:
        doc = await db.scalar(
            select(EsopDocument)
            .where(EsopDocument.id == doc_id, EsopDocument.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not doc:
            raise errors.NotFoundError(msg='ESOP_DOCUMENT_NOT_FOUND')
        if _enum_val(doc.status) == EsopDocumentStatus.OBSOLETE.value:
            return await EsopService._doc_detail(db, doc)
        doc.status = EsopDocumentStatus.OBSOLETE.value
        await db.flush()
        return await EsopService._doc_detail(db, doc)

    # ---------------- Work-Order Snapshot Freezing ----------------

    @staticmethod
    async def freeze_snapshots_for_order(db: AsyncSession, order: WorkOrder) -> list[WorkOrderOperationEsop]:
        """Freeze matching ACTIVE eSOP documents for each operation on a released work order."""
        operations = (
            await db.scalars(
                select(WorkOrderOperation)
                .where(WorkOrderOperation.work_order_id == order.id, WorkOrderOperation.deleted == 0)
                .order_by(WorkOrderOperation.sequence_no, WorkOrderOperation.id)
            )
        ).all()
        now = timezone.now()
        created: list[WorkOrderOperationEsop] = []
        for op in operations:
            existing = await db.scalar(
                select(WorkOrderOperationEsop).where(
                    WorkOrderOperationEsop.work_order_operation_id == op.id,
                    WorkOrderOperationEsop.deleted == 0,
                )
            )
            if existing:
                continue
            # Prefer (operation + product material), fallback to operation-general (material_id IS NULL)
            doc = await db.scalar(
                select(EsopDocument)
                .where(
                    EsopDocument.operation_id == op.operation_id,
                    EsopDocument.material_id == order.product_material_id,
                    EsopDocument.status == EsopDocumentStatus.ACTIVE.value,
                    EsopDocument.deleted == 0,
                )
                .order_by(EsopDocument.id.desc())
                .limit(1)
            )
            if not doc:
                doc = await db.scalar(
                    select(EsopDocument)
                    .where(
                        EsopDocument.operation_id == op.operation_id,
                        EsopDocument.material_id.is_(None),
                        EsopDocument.status == EsopDocumentStatus.ACTIVE.value,
                        EsopDocument.deleted == 0,
                    )
                    .order_by(EsopDocument.id.desc())
                    .limit(1)
                )
            if not doc:
                continue
            snap = WorkOrderOperationEsop(
                work_order_id=order.id,
                work_order_operation_id=op.id,
                esop_document_id=doc.id,
                doc_code_snapshot=doc.doc_code,
                doc_title_snapshot=doc.doc_title,
                version_snapshot=doc.version,
                content_type_snapshot=_enum_val(doc.content_type),
                attachment_url_snapshot=doc.attachment_url,
                steps_json_snapshot=doc.steps_json,
                require_confirmation_snapshot=doc.require_confirmation,
                require_fai_snapshot=doc.require_fai,
                frozen_at=now,
            )
            db.add(snap)
            created.append(snap)
        if created:
            await db.flush()
        return created

    @staticmethod
    async def list_order_snapshots(
        db: AsyncSession, order_id: int, operator_id: int | None = None
    ) -> list[WorkOrderOperationEsopDetail]:
        order = await db.scalar(select(WorkOrder).where(WorkOrder.id == order_id, WorkOrder.deleted == 0))
        if not order:
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')
        op_id = operator_id if operator_id is not None else EsopService._operator_id()
        rows = (
            await db.execute(
                select(WorkOrderOperationEsop, WorkOrderOperation)
                .join(WorkOrderOperation, WorkOrderOperation.id == WorkOrderOperationEsop.work_order_operation_id)
                .where(
                    WorkOrderOperationEsop.work_order_id == order_id,
                    WorkOrderOperationEsop.deleted == 0,
                    WorkOrderOperation.deleted == 0,
                )
                .order_by(WorkOrderOperation.sequence_no, WorkOrderOperationEsop.id)
            )
        ).all()
        result: list[WorkOrderOperationEsopDetail] = []
        for snap, op in rows:
            gate = await EsopService.gate_status(db, order_id, op.id, op_id)
            result.append(
                WorkOrderOperationEsopDetail(
                    id=snap.id,
                    work_order_id=snap.work_order_id,
                    work_order_operation_id=snap.work_order_operation_id,
                    esop_document_id=snap.esop_document_id,
                    doc_code_snapshot=snap.doc_code_snapshot,
                    doc_title_snapshot=snap.doc_title_snapshot,
                    version_snapshot=snap.version_snapshot,
                    content_type_snapshot=snap.content_type_snapshot,
                    attachment_url_snapshot=snap.attachment_url_snapshot,
                    steps=_load_steps(snap.steps_json_snapshot),
                    require_confirmation_snapshot=snap.require_confirmation_snapshot,
                    require_fai_snapshot=snap.require_fai_snapshot,
                    frozen_at=snap.frozen_at,
                    sequence_no=op.sequence_no,
                    operation_code=op.operation_code_snapshot,
                    operation_name=op.operation_name_snapshot,
                    confirmed_by_current_operator=gate.confirmed,
                    latest_fai_status=gate.fai_status,
                    latest_fai_id=gate.fai_id,
                    gate_passed=gate.can_start,
                    blocking_reason='; '.join(gate.blocking_reasons) if gate.blocking_reasons else None,
                )
            )
        return result

    # ---------------- Confirmation & First Article Inspection ----------------

    @staticmethod
    async def confirm_esop(
        db: AsyncSession, order_id: int, operation_id: int, obj: ConfirmEsopInput
    ) -> EsopConfirmationDetail:
        operator_id = EsopService._operator_id()
        await EsopService._active_user(db, operator_id)
        assert operator_id is not None

        op = await db.scalar(
            select(WorkOrderOperation)
            .where(
                WorkOrderOperation.id == operation_id,
                WorkOrderOperation.work_order_id == order_id,
                WorkOrderOperation.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not op:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')
        snap = await db.scalar(
            select(WorkOrderOperationEsop)
            .where(
                WorkOrderOperationEsop.work_order_operation_id == op.id,
                WorkOrderOperationEsop.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not snap:
            raise errors.NotFoundError(msg='ESOP_SNAPSHOT_NOT_FOUND')

        existing = await db.scalar(
            select(EsopConfirmation).where(
                EsopConfirmation.work_order_operation_id == op.id,
                EsopConfirmation.operator_id == operator_id,
                EsopConfirmation.wo_operation_esop_id == snap.id,
                EsopConfirmation.deleted == 0,
            )
        )
        if existing:
            return EsopConfirmationDetail.model_validate(existing)

        conf = EsopConfirmation(
            work_order_id=order_id,
            work_order_operation_id=op.id,
            wo_operation_esop_id=snap.id,
            operator_id=operator_id,
            confirmed_at=timezone.now(),
            step_ack_count=obj.step_ack_count,
            remark=obj.remark,
        )
        db.add(conf)
        await db.flush()
        return EsopConfirmationDetail.model_validate(conf)

    @staticmethod
    async def submit_fai(
        db: AsyncSession, order_id: int, operation_id: int, obj: SubmitFaiInput
    ) -> FaiDetail:
        operator_id = EsopService._operator_id()
        await EsopService._active_user(db, operator_id)
        assert operator_id is not None

        order = await db.scalar(
            select(WorkOrder)
            .where(WorkOrder.id == order_id, WorkOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order or order.status not in (WorkOrderStatus.RELEASED, WorkOrderStatus.IN_PROGRESS):
            raise errors.ConflictError(msg='WORK_ORDER_NOT_EXECUTABLE')
        op = await db.scalar(
            select(WorkOrderOperation)
            .where(
                WorkOrderOperation.id == operation_id,
                WorkOrderOperation.work_order_id == order.id,
                WorkOrderOperation.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not op:
            raise errors.NotFoundError(msg='WORK_ORDER_OPERATION_NOT_FOUND')
        if op.status in (WorkOrderOperationStatus.COMPLETED, WorkOrderOperationStatus.SKIPPED):
            raise errors.ConflictError(msg='WORK_ORDER_OPERATION_CLOSED')

        active_fai = await db.scalar(
            select(FirstArticleInspection.id).where(
                FirstArticleInspection.work_order_operation_id == op.id,
                FirstArticleInspection.status.in_([
                    FaiStatus.PENDING.value,
                    FaiStatus.APPROVED.value,
                    FaiStatus.OVERRIDDEN.value,
                ]),
                FirstArticleInspection.deleted == 0,
            )
        )
        if active_fai:
            raise errors.ConflictError(msg='FAI_ALREADY_PENDING_OR_PASSED')

        max_attempt = (
            await db.scalar(
                select(func.coalesce(func.max(FirstArticleInspection.attempt_no), 0)).where(
                    FirstArticleInspection.work_order_operation_id == op.id,
                    FirstArticleInspection.deleted == 0,
                )
            )
            or 0
        )
        snap = await db.scalar(
            select(WorkOrderOperationEsop).where(
                WorkOrderOperationEsop.work_order_operation_id == op.id,
                WorkOrderOperationEsop.deleted == 0,
            )
        )
        now = timezone.now()
        fai = FirstArticleInspection(
            fai_no=f'FAI-{now:%Y%m%d%H%M%S}-{uuid4().hex[:6].upper()}',
            work_order_id=order.id,
            work_order_operation_id=op.id,
            wo_operation_esop_id=snap.id if snap else None,
            attempt_no=int(max_attempt) + 1,
            sample_quantity=obj.sample_quantity,
            status=FaiStatus.PENDING.value,
            measurements_json=_dump_measurements(obj.measurements),
            result_summary=obj.result_summary,
            submitted_by=operator_id,
            submitted_at=now,
        )
        db.add(fai)
        await db.flush()
        return await EsopService._fai_detail(db, fai)

    @staticmethod
    async def approve_fai(db: AsyncSession, fai_id: int, obj: FaiDecisionInput) -> FaiDetail:
        decider_id = EsopService._operator_id()
        await EsopService._active_user(db, decider_id)
        assert decider_id is not None

        fai = await db.scalar(
            select(FirstArticleInspection)
            .where(FirstArticleInspection.id == fai_id, FirstArticleInspection.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not fai:
            raise errors.NotFoundError(msg='FAI_NOT_FOUND')
        if _enum_val(fai.status) != FaiStatus.PENDING.value:
            raise errors.ConflictError(msg='FAI_NOT_PENDING')
        if decider_id == fai.submitted_by:
            raise errors.ConflictError(msg='FAI_APPROVER_MUST_DIFFER_FROM_SUBMITTER')

        fai.status = FaiStatus.APPROVED.value
        fai.decided_by = decider_id
        fai.decided_at = timezone.now()
        fai.decision_reason = (obj.reason or '').strip() or None
        await db.flush()
        return await EsopService._fai_detail(db, fai)

    @staticmethod
    async def reject_fai(db: AsyncSession, fai_id: int, obj: FaiDecisionInput) -> FaiDetail:
        decider_id = EsopService._operator_id()
        await EsopService._active_user(db, decider_id)
        assert decider_id is not None

        reason = (obj.reason or '').strip()
        if len(reason) < 3:
            raise errors.RequestError(msg='FAI_DECISION_REASON_REQUIRED')

        fai = await db.scalar(
            select(FirstArticleInspection)
            .where(FirstArticleInspection.id == fai_id, FirstArticleInspection.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not fai:
            raise errors.NotFoundError(msg='FAI_NOT_FOUND')
        if _enum_val(fai.status) != FaiStatus.PENDING.value:
            raise errors.ConflictError(msg='FAI_NOT_PENDING')
        if decider_id == fai.submitted_by:
            raise errors.ConflictError(msg='FAI_APPROVER_MUST_DIFFER_FROM_SUBMITTER')

        fai.status = FaiStatus.REJECTED.value
        fai.decided_by = decider_id
        fai.decided_at = timezone.now()
        fai.decision_reason = reason
        await db.flush()
        return await EsopService._fai_detail(db, fai)

    @staticmethod
    async def override_fai(db: AsyncSession, fai_id: int, obj: FaiOverrideInput) -> FaiDetail:
        authorizer_id = EsopService._operator_id()
        await EsopService._active_user(db, authorizer_id)
        assert authorizer_id is not None

        fai = await db.scalar(
            select(FirstArticleInspection)
            .where(FirstArticleInspection.id == fai_id, FirstArticleInspection.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not fai:
            raise errors.NotFoundError(msg='FAI_NOT_FOUND')
        if _enum_val(fai.status) not in (FaiStatus.PENDING.value, FaiStatus.REJECTED.value):
            raise errors.ConflictError(msg='FAI_OVERRIDE_NOT_ALLOWED')
        if authorizer_id == fai.submitted_by:
            raise errors.ConflictError(msg='FAI_APPROVER_MUST_DIFFER_FROM_SUBMITTER')

        fai.status = FaiStatus.OVERRIDDEN.value
        fai.override_by = authorizer_id
        fai.override_at = timezone.now()
        fai.override_reason = obj.reason.strip()
        await db.flush()
        return await EsopService._fai_detail(db, fai)

    @staticmethod
    async def list_fai(
        db: AsyncSession,
        work_order_id: int | None = None,
        work_order_operation_id: int | None = None,
        status: str | None = None,
    ) -> list[FaiDetail]:
        stmt = select(FirstArticleInspection).where(FirstArticleInspection.deleted == 0)
        if work_order_id is not None:
            stmt = stmt.where(FirstArticleInspection.work_order_id == work_order_id)
        if work_order_operation_id is not None:
            stmt = stmt.where(FirstArticleInspection.work_order_operation_id == work_order_operation_id)
        if status:
            stmt = stmt.where(FirstArticleInspection.status == status.strip().upper())
        rows = (await db.scalars(stmt.order_by(FirstArticleInspection.id.desc()))).all()
        return [await EsopService._fai_detail(db, r) for r in rows]

    # ---------------- Start Gate Enforcement ----------------

    @staticmethod
    async def gate_status(
        db: AsyncSession,
        order_id: int,
        operation_id: int,
        operator_id: int | None = None,
    ) -> ExecutionGateStatus:
        op_id = operator_id if operator_id is not None else EsopService._operator_id()
        snap = await db.scalar(
            select(WorkOrderOperationEsop).where(
                WorkOrderOperationEsop.work_order_id == order_id,
                WorkOrderOperationEsop.work_order_operation_id == operation_id,
                WorkOrderOperationEsop.deleted == 0,
            )
        )
        if not snap:
            return ExecutionGateStatus(
                work_order_id=order_id,
                work_order_operation_id=operation_id,
                has_esop=False,
                can_start=True,
                blocking_reasons=[],
            )

        reasons: list[str] = []
        confirmed = False
        if snap.require_confirmation_snapshot:
            if op_id is not None:
                conf = await db.scalar(
                    select(EsopConfirmation.id).where(
                        EsopConfirmation.work_order_operation_id == operation_id,
                        EsopConfirmation.operator_id == op_id,
                        EsopConfirmation.wo_operation_esop_id == snap.id,
                        EsopConfirmation.deleted == 0,
                    )
                )
                confirmed = conf is not None
            if not confirmed:
                reasons.append('ESOP_CONFIRMATION_REQUIRED')
        else:
            confirmed = True

        latest_fai = await db.scalar(
            select(FirstArticleInspection)
            .where(
                FirstArticleInspection.work_order_operation_id == operation_id,
                FirstArticleInspection.deleted == 0,
            )
            .order_by(FirstArticleInspection.attempt_no.desc(), FirstArticleInspection.id.desc())
            .limit(1)
        )
        fai_status = _enum_val(latest_fai.status) if latest_fai else None
        if snap.require_fai_snapshot and fai_status not in (
            FaiStatus.APPROVED.value,
            FaiStatus.OVERRIDDEN.value,
        ):
            reasons.append('FAI_APPROVAL_REQUIRED')

        return ExecutionGateStatus(
            work_order_id=order_id,
            work_order_operation_id=operation_id,
            has_esop=True,
            esop_snapshot_id=snap.id,
            esop_version=snap.version_snapshot,
            require_confirmation=snap.require_confirmation_snapshot,
            confirmed=confirmed,
            require_fai=snap.require_fai_snapshot,
            fai_status=fai_status,
            fai_id=latest_fai.id if latest_fai else None,
            can_start=len(reasons) == 0,
            blocking_reasons=reasons,
        )

    @staticmethod
    async def enforce_start_gate(
        db: AsyncSession,
        order_id: int,
        operation_id: int,
        operator_id: int | None,
    ) -> None:
        snap = await db.scalar(
            select(WorkOrderOperationEsop).where(
                WorkOrderOperationEsop.work_order_id == order_id,
                WorkOrderOperationEsop.work_order_operation_id == operation_id,
                WorkOrderOperationEsop.deleted == 0,
            )
        )
        if not snap:
            return
        await EsopService._active_user(db, operator_id)
        status = await EsopService.gate_status(db, order_id, operation_id, operator_id)
        if not status.can_start:
            raise errors.ConflictError(msg=status.blocking_reasons[0])


esop_service = EsopService()
