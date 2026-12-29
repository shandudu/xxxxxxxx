"""Directional substitute material approval, non-double-counted MRP relief, work-order freezing, and raw-to-FG trace."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.bom.enums import (
    CustomerRestrictionMode,
    SubstituteRuleStatus,
    WorkOrderSubstituteStatus,
)
from backend.plugin.bom.model.substitute import (
    MaterialSubstituteRule,
    MrpSubstituteRelief,
    WorkOrderSubstituteApproval,
)
from backend.plugin.bom.schema.substitute import (
    ApproveSubstituteRuleInput,
    CreateSubstituteRuleInput,
    FreezeWorkOrderSubstituteInput,
    MrpReliefLineDetail,
    MrpReliefSummary,
    SimulateMrpReliefInput,
    SubstituteRuleDetail,
    SubstituteTraceLotItem,
    WorkOrderOutputLotSummary,
    WorkOrderSubstituteApprovalDetail,
    WorkOrderSubstituteTraceReport,
    WorkOrderSubstituteTraceRow,
)
from backend.plugin.material.enums import MaterialStatus, UnitStatus
from backend.plugin.material.model import Material, UnitOfMeasure
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')
ZERO = Decimal('0')


def _q6(val: Decimal | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _enum_val(v) -> str:
    return v.value if hasattr(v, 'value') else str(v)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.now().tzinfo)
    return dt


class SubstituteMaterialService:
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
    async def _require_active_material_and_unit(
        db: AsyncSession, material_id: int
    ) -> tuple[Material, UnitOfMeasure]:
        mat = await db.scalar(select(Material).where(Material.id == material_id, Material.deleted == 0))
        if not mat:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        if _enum_val(mat.status) != MaterialStatus.ACTIVE.value:
            raise errors.ConflictError(msg='MATERIAL_NOT_ACTIVE')
        unit = await db.scalar(
            select(UnitOfMeasure).where(UnitOfMeasure.id == mat.base_unit_id, UnitOfMeasure.deleted == 0)
        )
        if not unit or _enum_val(unit.status) != UnitStatus.ACTIVE.value:
            raise errors.ConflictError(msg='MATERIAL_UNIT_UNAVAILABLE')
        return mat, unit

    @staticmethod
    def _check_rule_applicability(
        rule: MaterialSubstituteRule,
        *,
        original_material_id: int,
        product_material_id: int | None,
        operation_id: int | None,
        customer_id: int | None,
        now: datetime,
    ) -> str | None:
        """Return None if applicable, else machine-readable error code."""
        if _enum_val(rule.status) != SubstituteRuleStatus.APPROVED.value:
            return 'SUBSTITUTE_RULE_NOT_APPROVED'
        if rule.original_material_id != original_material_id:
            return 'SUBSTITUTE_DIRECTION_MISMATCH'
        eff_from = _as_aware(rule.effective_from)
        eff_to = _as_aware(rule.effective_to)
        if (eff_from is not None and now < eff_from) or (eff_to is not None and now > eff_to):
            return 'SUBSTITUTE_RULE_EXPIRED'
        if rule.product_material_id is not None and product_material_id != rule.product_material_id:
            return 'SUBSTITUTE_SCOPE_MISMATCH'
        if rule.operation_id is not None and operation_id != rule.operation_id:
            return 'SUBSTITUTE_SCOPE_MISMATCH'
        mode = _enum_val(rule.customer_restriction_mode)
        if mode == CustomerRestrictionMode.ALLOW_ONLY.value:
            if customer_id is None or customer_id != rule.customer_id:
                return 'SUBSTITUTE_CUSTOMER_RESTRICTED'
        elif mode == CustomerRestrictionMode.FORBID.value:
            if customer_id is not None and customer_id == rule.customer_id:
                return 'SUBSTITUTE_CUSTOMER_RESTRICTED'
        return None

    @staticmethod
    async def _usable_substitute_stock(db: AsyncSession, material_id: int, now: datetime) -> Decimal:
        """Sum usable on-hand stock for material_id, excluding HOLD/UNINSPECTED/FAIL/EXPIRED/INACTIVE lots."""
        from backend.plugin.inventory.model.inventory import InventoryBalance
        from backend.plugin.trace.enums import LotStatus, QualityStatus
        from backend.plugin.trace.model.trace import MaterialLot

        balances = (
            await db.scalars(
                select(InventoryBalance).where(
                    InventoryBalance.material_id == material_id,
                    InventoryBalance.deleted == 0,
                )
            )
        ).all()
        if not balances:
            return ZERO
        lot_ids = [b.lot_id for b in balances if b.lot_id is not None]
        lot_map: dict[int, MaterialLot] = {}
        if lot_ids:
            lot_map = {
                lot.id: lot
                for lot in (
                    await db.scalars(
                        select(MaterialLot).where(MaterialLot.id.in_(lot_ids), MaterialLot.deleted == 0)
                    )
                ).all()
            }
        total = ZERO
        for bal in balances:
            avail = _q6(Decimal(str(bal.quantity)) - Decimal(str(bal.reserved_quantity)))
            if avail <= ZERO:
                continue
            if bal.lot_id is not None:
                lot = lot_map.get(bal.lot_id)
                if not lot:
                    continue
                if _enum_val(lot.status) != LotStatus.ACTIVE.value:
                    continue
                if _enum_val(lot.quality_status) != QualityStatus.PASS.value:
                    continue
                exp = _as_aware(lot.expiry_date)
                if exp is not None and exp < now:
                    continue
            total += avail
        return _q6(total)

    @staticmethod
    async def list_rules(
        db: AsyncSession,
        original_material_id: int | None = None,
        status: str | None = None,
    ) -> list[SubstituteRuleDetail]:
        stmt = select(MaterialSubstituteRule).where(MaterialSubstituteRule.deleted == 0)
        if original_material_id is not None:
            stmt = stmt.where(MaterialSubstituteRule.original_material_id == original_material_id)
        if status:
            stmt = stmt.where(MaterialSubstituteRule.status == status)
        rows = (await db.scalars(stmt.order_by(MaterialSubstituteRule.priority, MaterialSubstituteRule.id.desc()))).all()
        return [SubstituteRuleDetail.model_validate(r) for r in rows]

    @staticmethod
    async def get_rule(db: AsyncSession, rule_id: int) -> SubstituteRuleDetail:
        rule = await db.scalar(
            select(MaterialSubstituteRule).where(
                MaterialSubstituteRule.id == rule_id, MaterialSubstituteRule.deleted == 0
            )
        )
        if not rule:
            raise errors.NotFoundError(msg='SUBSTITUTE_RULE_NOT_FOUND')
        return SubstituteRuleDetail.model_validate(rule)

    @staticmethod
    async def create_rule(db: AsyncSession, obj: CreateSubstituteRuleInput) -> SubstituteRuleDetail:
        if obj.original_material_id == obj.substitute_material_id:
            raise errors.RequestError(msg='SUBSTITUTE_SAME_MATERIAL')
        eff_from = _as_aware(obj.effective_from)
        eff_to = _as_aware(obj.effective_to)
        if eff_from is not None and eff_to is not None and eff_from > eff_to:
            raise errors.RequestError(msg='SUBSTITUTE_EFFECTIVE_WINDOW_INVALID')
        if obj.customer_restriction_mode != CustomerRestrictionMode.ANY and obj.customer_id is None:
            raise errors.RequestError(msg='SUBSTITUTE_CUSTOMER_ID_REQUIRED')

        orig_mat, orig_unit = await SubstituteMaterialService._require_active_material_and_unit(
            db, obj.original_material_id
        )
        sub_mat, sub_unit = await SubstituteMaterialService._require_active_material_and_unit(
            db, obj.substitute_material_id
        )
        code = (obj.rule_code or SubstituteMaterialService._doc_no('SUBR')).upper()
        exists = await db.scalar(
            select(MaterialSubstituteRule.id).where(
                MaterialSubstituteRule.rule_code == code, MaterialSubstituteRule.deleted == 0
            )
        )
        if exists:
            raise errors.ConflictError(msg='SUBSTITUTE_RULE_CODE_EXISTS')

        rule = MaterialSubstituteRule(
            rule_code=code,
            original_material_id=orig_mat.id,
            substitute_material_id=sub_mat.id,
            original_code_snapshot=orig_mat.material_code,
            original_name_snapshot=orig_mat.material_name,
            original_unit_id=orig_unit.id,
            original_unit_code_snapshot=orig_unit.unit_code,
            substitute_code_snapshot=sub_mat.material_code,
            substitute_name_snapshot=sub_mat.material_name,
            substitute_unit_id=sub_unit.id,
            substitute_unit_code_snapshot=sub_unit.unit_code,
            conversion_ratio=_q6(obj.conversion_ratio),
            priority=obj.priority,
            product_material_id=obj.product_material_id,
            operation_id=obj.operation_id,
            customer_id=obj.customer_id,
            customer_restriction_mode=obj.customer_restriction_mode,
            effective_from=obj.effective_from,
            effective_to=obj.effective_to,
            status=SubstituteRuleStatus.DRAFT,
            remark=obj.remark,
        )
        rule.created_by = SubstituteMaterialService._operator_id()
        db.add(rule)
        await db.flush()
        return SubstituteRuleDetail.model_validate(rule)

    @staticmethod
    async def submit_rule(db: AsyncSession, rule_id: int) -> SubstituteRuleDetail:
        rule = await db.scalar(
            select(MaterialSubstituteRule)
            .where(MaterialSubstituteRule.id == rule_id, MaterialSubstituteRule.deleted == 0)
            .with_for_update()
        )
        if not rule:
            raise errors.NotFoundError(msg='SUBSTITUTE_RULE_NOT_FOUND')
        if _enum_val(rule.status) not in (SubstituteRuleStatus.DRAFT.value, SubstituteRuleStatus.REJECTED.value):
            raise errors.ConflictError(msg='SUBSTITUTE_RULE_NOT_SUBMITTABLE')
        rule.status = SubstituteRuleStatus.PENDING_APPROVAL
        rule.submitted_by = SubstituteMaterialService._operator_id()
        rule.submitted_at = timezone.now()
        await db.flush()
        return SubstituteRuleDetail.model_validate(rule)

    @staticmethod
    async def approve_rule(
        db: AsyncSession, rule_id: int, obj: ApproveSubstituteRuleInput
    ) -> SubstituteRuleDetail:
        rule = await db.scalar(
            select(MaterialSubstituteRule)
            .where(MaterialSubstituteRule.id == rule_id, MaterialSubstituteRule.deleted == 0)
            .with_for_update()
        )
        if not rule:
            raise errors.NotFoundError(msg='SUBSTITUTE_RULE_NOT_FOUND')
        if _enum_val(rule.status) != SubstituteRuleStatus.PENDING_APPROVAL.value:
            raise errors.ConflictError(msg='SUBSTITUTE_RULE_NOT_PENDING')
        op_id = SubstituteMaterialService._operator_id()
        if rule.submitted_by is not None and op_id is not None and rule.submitted_by == op_id:
            raise errors.ConflictError(msg='SUBSTITUTE_APPROVAL_SOD_VIOLATION')
        rule.status = SubstituteRuleStatus.APPROVED if obj.approved else SubstituteRuleStatus.REJECTED
        rule.approved_by = op_id
        rule.approved_at = timezone.now()
        rule.approval_notes = obj.notes
        await db.flush()
        return SubstituteRuleDetail.model_validate(rule)

    @staticmethod
    async def disable_rule(db: AsyncSession, rule_id: int) -> SubstituteRuleDetail:
        rule = await db.scalar(
            select(MaterialSubstituteRule)
            .where(MaterialSubstituteRule.id == rule_id, MaterialSubstituteRule.deleted == 0)
            .with_for_update()
        )
        if not rule:
            raise errors.NotFoundError(msg='SUBSTITUTE_RULE_NOT_FOUND')
        rule.status = SubstituteRuleStatus.DISABLED
        rule.updated_by = SubstituteMaterialService._operator_id()
        await db.flush()
        return SubstituteRuleDetail.model_validate(rule)

    @staticmethod
    async def simulate_mrp_relief(
        db: AsyncSession, mrp_run_id: int, obj: SimulateMrpReliefInput | None = None
    ) -> MrpReliefSummary:
        from backend.plugin.planning.model.planning import MrpRequirement, MrpRun

        run = await db.scalar(select(MrpRun).where(MrpRun.id == mrp_run_id, MrpRun.deleted == 0))
        if not run:
            raise errors.NotFoundError(msg='MRP_RUN_NOT_FOUND')

        now = timezone.now()
        customer_id = obj.customer_id if obj else None

        # Soft-delete prior relief rows for clean re-simulation
        prior = (
            await db.scalars(
                select(MrpSubstituteRelief).where(
                    MrpSubstituteRelief.mrp_run_id == run.id, MrpSubstituteRelief.deleted == 0
                )
            )
        ).all()
        for row in prior:
            row.deleted = row.id
            row.deleted_time = now
        await db.flush()

        reqs = list(
            (
                await db.scalars(
                    select(MrpRequirement)
                    .where(MrpRequirement.mrp_run_id == run.id, MrpRequirement.deleted == 0)
                    .order_by(MrpRequirement.requirement_date, MrpRequirement.sequence_no)
                )
            ).all()
        )
        rules = list(
            (
                await db.scalars(
                    select(MaterialSubstituteRule)
                    .where(
                        MaterialSubstituteRule.status == SubstituteRuleStatus.APPROVED,
                        MaterialSubstituteRule.deleted == 0,
                    )
                    .order_by(MaterialSubstituteRule.priority, MaterialSubstituteRule.id)
                )
            ).all()
        )

        # Build shared mutable substitute pool once (deducting stock already allocated to itself in this MRP run)
        allocated_in_mrp: dict[int, Decimal] = {}
        for r in reqs:
            allocated_in_mrp[r.material_id] = _q6(
                allocated_in_mrp.get(r.material_id, ZERO) + Decimal(str(r.on_hand_allocated or 0))
            )

        sub_pool: dict[int, Decimal] = {}
        sub_code_map: dict[int, str] = {}
        for rule in rules:
            sub_id = rule.substitute_material_id
            sub_code_map[sub_id] = rule.substitute_code_snapshot
            if sub_id not in sub_pool:
                usable = await SubstituteMaterialService._usable_substitute_stock(db, sub_id, now)
                free = usable - allocated_in_mrp.get(sub_id, ZERO)
                sub_pool[sub_id] = _q6(free) if free > ZERO else ZERO

        relief_rows: list[MrpSubstituteRelief] = []
        total_shortage = ZERO
        total_relieved = ZERO
        total_remaining = ZERO

        for req in reqs:
            shortage = _q6(
                Decimal(str(req.uncovered_quantity))
                if Decimal(str(req.uncovered_quantity or 0)) > ZERO
                else Decimal(str(req.net_requirement or 0))
            )
            if shortage <= ZERO:
                continue
            total_shortage += shortage
            rem_shortage = shortage
            for rule in rules:
                if rem_shortage <= ZERO:
                    break
                err = SubstituteMaterialService._check_rule_applicability(
                    rule,
                    original_material_id=req.material_id,
                    product_material_id=req.parent_material_id,
                    operation_id=None,
                    customer_id=customer_id,
                    now=now,
                )
                if err is not None:
                    continue
                avail_sub = sub_pool.get(rule.substitute_material_id, ZERO)
                if avail_sub <= ZERO:
                    continue
                ratio = Decimal(str(rule.conversion_ratio))
                max_orig_coverable = _q6(avail_sub / ratio)
                if max_orig_coverable <= ZERO:
                    continue
                relieved_orig = min(rem_shortage, max_orig_coverable)
                alloc_sub = _q6(relieved_orig * ratio)
                if alloc_sub > avail_sub:
                    alloc_sub = avail_sub
                    relieved_orig = _q6(alloc_sub / ratio)
                sub_pool[rule.substitute_material_id] = _q6(avail_sub - alloc_sub)
                rem_shortage = _q6(rem_shortage - relieved_orig)
                total_relieved += relieved_orig

                rec = MrpSubstituteRelief(
                    mrp_run_id=run.id,
                    mrp_requirement_id=req.id,
                    rule_id=rule.id,
                    original_material_id=req.material_id,
                    substitute_material_id=rule.substitute_material_id,
                    original_code_snapshot=req.material_code_snapshot,
                    substitute_code_snapshot=rule.substitute_code_snapshot,
                    conversion_ratio_snapshot=ratio,
                    shortage_original_quantity=shortage,
                    relieved_original_quantity=relieved_orig,
                    allocated_substitute_quantity=alloc_sub,
                    remaining_shortage_quantity=rem_shortage,
                )
                db.add(rec)
                relief_rows.append(rec)
            total_remaining += rem_shortage

        await db.flush()
        return MrpReliefSummary(
            mrp_run_id=run.id,
            total_shortage_original=_q6(total_shortage),
            total_relieved_original=_q6(total_relieved),
            total_remaining_shortage=_q6(total_remaining),
            lines=[MrpReliefLineDetail.model_validate(r) for r in relief_rows],
            remaining_substitute_pool={sub_code_map[k]: v for k, v in sub_pool.items()},
        )

    @staticmethod
    async def list_mrp_relief(db: AsyncSession, mrp_run_id: int) -> list[MrpReliefLineDetail]:
        rows = (
            await db.scalars(
                select(MrpSubstituteRelief)
                .where(MrpSubstituteRelief.mrp_run_id == mrp_run_id, MrpSubstituteRelief.deleted == 0)
                .order_by(MrpSubstituteRelief.id)
            )
        ).all()
        return [MrpReliefLineDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_work_order_approvals(
        db: AsyncSession, work_order_id: int
    ) -> list[WorkOrderSubstituteApprovalDetail]:
        rows = (
            await db.scalars(
                select(WorkOrderSubstituteApproval)
                .where(
                    WorkOrderSubstituteApproval.work_order_id == work_order_id,
                    WorkOrderSubstituteApproval.deleted == 0,
                )
                .order_by(WorkOrderSubstituteApproval.id.desc())
            )
        ).all()
        return [WorkOrderSubstituteApprovalDetail.model_validate(r) for r in rows]

    @staticmethod
    async def freeze_for_work_order(
        db: AsyncSession, work_order_id: int, obj: FreezeWorkOrderSubstituteInput
    ) -> WorkOrderSubstituteApprovalDetail:
        from backend.plugin.production.enums import WorkOrderStatus
        from backend.plugin.production.model.production import (
            WorkOrder,
            WorkOrderMaterialRequirement,
            WorkOrderOperation,
        )

        order = await db.scalar(
            select(WorkOrder).where(WorkOrder.id == work_order_id, WorkOrder.deleted == 0).with_for_update()
        )
        if not order:
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')
        if _enum_val(order.status) not in (
            WorkOrderStatus.DRAFT.value,
            WorkOrderStatus.RELEASED.value,
            WorkOrderStatus.IN_PROGRESS.value,
        ):
            raise errors.ConflictError(msg='WORK_ORDER_NOT_SUBSTITUTABLE')

        req = await db.scalar(
            select(WorkOrderMaterialRequirement)
            .where(
                WorkOrderMaterialRequirement.id == obj.requirement_id,
                WorkOrderMaterialRequirement.work_order_id == order.id,
                WorkOrderMaterialRequirement.deleted == 0,
            )
            .with_for_update()
        )
        if not req:
            raise errors.NotFoundError(msg='WORK_ORDER_REQUIREMENT_NOT_FOUND')

        rule = await db.scalar(
            select(MaterialSubstituteRule).where(
                MaterialSubstituteRule.id == obj.rule_id, MaterialSubstituteRule.deleted == 0
            )
        )
        if not rule:
            raise errors.NotFoundError(msg='SUBSTITUTE_RULE_NOT_FOUND')

        op_id_for_req: int | None = None
        if req.work_order_operation_id is not None:
            wo_op = await db.scalar(
                select(WorkOrderOperation).where(
                    WorkOrderOperation.id == req.work_order_operation_id, WorkOrderOperation.deleted == 0
                )
            )
            op_id_for_req = wo_op.operation_id if wo_op else None

        now = timezone.now()
        err = SubstituteMaterialService._check_rule_applicability(
            rule,
            original_material_id=req.material_id,
            product_material_id=order.product_material_id,
            operation_id=op_id_for_req,
            customer_id=obj.customer_id,
            now=now,
        )
        if err is not None:
            raise errors.ConflictError(msg=err)

        # Ensure substitute material & unit are currently active
        await SubstituteMaterialService._require_active_material_and_unit(db, rule.substitute_material_id)

        existing_approved = await db.scalar(
            select(func.coalesce(func.sum(WorkOrderSubstituteApproval.approved_original_quantity), 0)).where(
                WorkOrderSubstituteApproval.work_order_id == order.id,
                WorkOrderSubstituteApproval.requirement_id == req.id,
                WorkOrderSubstituteApproval.status == WorkOrderSubstituteStatus.ACTIVE,
                WorkOrderSubstituteApproval.deleted == 0,
            )
        )
        req_qty = _q6(req.required_quantity)
        add_orig = _q6(obj.approved_original_quantity)
        if _q6(Decimal(str(existing_approved or 0)) + add_orig) > req_qty:
            raise errors.ConflictError(msg='SUBSTITUTE_APPROVAL_EXCEEDS_REQUIREMENT')

        ratio = _q6(rule.conversion_ratio)
        sub_qty = _q6(add_orig * ratio)
        approval = WorkOrderSubstituteApproval(
            approval_no=SubstituteMaterialService._doc_no('WOSUB'),
            work_order_id=order.id,
            requirement_id=req.id,
            rule_id=rule.id,
            original_material_id=req.material_id,
            substitute_material_id=rule.substitute_material_id,
            original_code_snapshot=rule.original_code_snapshot,
            original_name_snapshot=rule.original_name_snapshot,
            substitute_code_snapshot=rule.substitute_code_snapshot,
            substitute_name_snapshot=rule.substitute_name_snapshot,
            substitute_unit_code_snapshot=rule.substitute_unit_code_snapshot,
            conversion_ratio_snapshot=ratio,
            approved_original_quantity=add_orig,
            approved_substitute_quantity=sub_qty,
            reason=obj.reason.strip(),
            customer_id=obj.customer_id,
            status=WorkOrderSubstituteStatus.ACTIVE,
            approved_by=SubstituteMaterialService._operator_id(),
            approved_at=now,
        )
        db.add(approval)
        await db.flush()
        return WorkOrderSubstituteApprovalDetail.model_validate(approval)

    @staticmethod
    async def work_order_substitute_trace(
        db: AsyncSession, work_order_id: int
    ) -> WorkOrderSubstituteTraceReport:
        from backend.plugin.production.model.execution import MaterialConsumption
        from backend.plugin.production.model.production import (
            MaterialIssue,
            MaterialIssueLine,
            ProductionReport,
            WorkOrder,
            WorkOrderMaterialRequirement,
        )
        from backend.plugin.trace.model.trace import MaterialLot

        order = await db.scalar(
            select(WorkOrder).where(WorkOrder.id == work_order_id, WorkOrder.deleted == 0)
        )
        if not order:
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')

        reqs = list(
            (
                await db.scalars(
                    select(WorkOrderMaterialRequirement)
                    .where(
                        WorkOrderMaterialRequirement.work_order_id == order.id,
                        WorkOrderMaterialRequirement.deleted == 0,
                    )
                    .order_by(WorkOrderMaterialRequirement.line_no)
                )
            ).all()
        )
        approvals = list(
            (
                await db.scalars(
                    select(WorkOrderSubstituteApproval).where(
                        WorkOrderSubstituteApproval.work_order_id == order.id,
                        WorkOrderSubstituteApproval.deleted == 0,
                    )
                )
            ).all()
        )
        approval_by_id = {a.id: a for a in approvals}
        approvals_by_req: dict[int, list[WorkOrderSubstituteApproval]] = {}
        for a in approvals:
            approvals_by_req.setdefault(a.requirement_id, []).append(a)

        issue_ids = list(
            (
                await db.scalars(
                    select(MaterialIssue.id).where(
                        MaterialIssue.work_order_id == order.id, MaterialIssue.deleted == 0
                    )
                )
            ).all()
        )
        issue_lines: list[MaterialIssueLine] = []
        if issue_ids:
            issue_lines = list(
                (
                    await db.scalars(
                        select(MaterialIssueLine).where(
                            MaterialIssueLine.issue_id.in_(issue_ids), MaterialIssueLine.deleted == 0
                        )
                    )
                ).all()
            )

        req_ids = [r.id for r in reqs]
        consumptions: list[MaterialConsumption] = []
        if req_ids:
            consumptions = list(
                (
                    await db.scalars(
                        select(MaterialConsumption).where(
                            MaterialConsumption.requirement_id.in_(req_ids), MaterialConsumption.deleted == 0
                        )
                    )
                ).all()
            )
        consumed_by_issue_line: dict[int, Decimal] = {}
        for c in consumptions:
            if c.issue_line_id is not None:
                consumed_by_issue_line[c.issue_line_id] = _q6(
                    consumed_by_issue_line.get(c.issue_line_id, ZERO) + Decimal(str(c.quantity))
                )

        reports = list(
            (
                await db.scalars(
                    select(ProductionReport)
                    .where(ProductionReport.work_order_id == order.id, ProductionReport.deleted == 0)
                    .order_by(ProductionReport.id)
                )
            ).all()
        )

        mat_ids = {r.material_id for r in reqs} | {il.material_id for il in issue_lines}
        mat_code_map: dict[int, str] = {}
        if mat_ids:
            for m in (
                await db.scalars(select(Material).where(Material.id.in_(mat_ids), Material.deleted == 0))
            ).all():
                mat_code_map[m.id] = m.material_code

        lot_ids = {il.lot_id for il in issue_lines if il.lot_id is not None} | {
            rp.lot_id for rp in reports if rp.lot_id is not None
        }
        lot_no_map: dict[int, str] = {}
        if lot_ids:
            for lt in (
                await db.scalars(select(MaterialLot).where(MaterialLot.id.in_(lot_ids), MaterialLot.deleted == 0))
            ).all():
                lot_no_map[lt.id] = lt.lot_no

        lines_by_req: dict[int, list[MaterialIssueLine]] = {}
        for il in issue_lines:
            lines_by_req.setdefault(il.requirement_id, []).append(il)

        trace_rows: list[WorkOrderSubstituteTraceRow] = []
        for req in reqs:
            actuals: list[SubstituteTraceLotItem] = []
            for il in lines_by_req.get(req.id, []):
                app = approval_by_id.get(il.substitute_approval_id) if il.substitute_approval_id else None
                actuals.append(
                    SubstituteTraceLotItem(
                        material_id=il.material_id,
                        material_code=mat_code_map.get(il.material_id, str(il.material_id)),
                        lot_id=il.lot_id,
                        lot_no=lot_no_map.get(il.lot_id) if il.lot_id else None,
                        issued_quantity=_q6(il.quantity),
                        returned_quantity=_q6(il.returned_quantity),
                        consumed_quantity=consumed_by_issue_line.get(il.id, ZERO),
                        is_substitute=il.material_id != req.material_id or il.substitute_approval_id is not None,
                        approval_no=app.approval_no if app else None,
                        conversion_ratio=app.conversion_ratio_snapshot if app else None,
                    )
                )
            trace_rows.append(
                WorkOrderSubstituteTraceRow(
                    requirement_id=req.id,
                    line_no=req.line_no,
                    theoretical_material_id=req.material_id,
                    theoretical_material_code=req.material_code_snapshot,
                    theoretical_material_name=req.material_name_snapshot,
                    theoretical_required_quantity=_q6(req.required_quantity),
                    total_issued_equivalent_quantity=_q6(req.issued_quantity),
                    total_returned_equivalent_quantity=_q6(req.returned_quantity),
                    frozen_approvals=[
                        WorkOrderSubstituteApprovalDetail.model_validate(a)
                        for a in approvals_by_req.get(req.id, [])
                    ],
                    actual_materials=actuals,
                )
            )

        output_lots = [
            WorkOrderOutputLotSummary(
                report_no=rp.report_no,
                lot_id=rp.lot_id,
                lot_no=lot_no_map.get(rp.lot_id) if rp.lot_id else None,
                good_quantity=_q6(rp.good_quantity),
                scrap_quantity=_q6(rp.scrap_quantity),
            )
            for rp in reports
        ]

        return WorkOrderSubstituteTraceReport(
            work_order_id=order.id,
            work_order_no=order.work_order_no,
            product_material_id=order.product_material_id,
            product_code=order.product_code_snapshot,
            product_name=order.product_name_snapshot,
            bom_code=order.bom_code_snapshot,
            bom_version=order.bom_version_snapshot,
            requirements=trace_rows,
            output_lots=output_lots,
        )


substitute_service = SubstituteMaterialService()
