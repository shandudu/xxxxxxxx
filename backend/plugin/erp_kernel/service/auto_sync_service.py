"""Same-transaction automatic sync hooking legacy ERP/MES services directly into erp_kernel.

When an active KernelOrg exists in the database, every stock-affecting operation across
purchasing, inventory, production, and sales writes to ``erp_kernel_stock_wip_ledger`` and
``erp_kernel_universal_journal`` inside the EXACT SAME SQLAlchemy transaction (no async queue,
no manual bridging gap, atomic commit/rollback).

Idempotency keys deliberately reuse the ``BRIDGE:{org_id}:...`` scheme from
``KernelBridgeService`` so any subsequent manual bridge call is a safe no-op.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.plugin.erp_kernel.enums import AccountCategory, BalanceDirection, IssueMode, LocationKind
from backend.plugin.erp_kernel.model import (
    KernelAccountRule,
    KernelBackflushProfile,
    KernelGlAccount,
    KernelLocation,
    KernelOrg,
    KernelStockWipBalance,
)
from backend.plugin.erp_kernel.schema.bridge import BridgeSyncResult
from backend.plugin.erp_kernel.schema.erp_kernel import PostMovementRequest, ReportBackflushRequest
from backend.plugin.erp_kernel.service.kernel_service import ErpKernelService, _q
from backend.utils.timezone import timezone


class KernelAutoSyncService:
    @staticmethod
    async def _active_org_id(db: AsyncSession) -> int | None:
        """Return the active KernelOrg ID, or None if kernel is not initialized in this DB."""
        try:
            org_id = await db.scalar(
                select(KernelOrg.id)
                .where(KernelOrg.deleted == 0, KernelOrg.status == 'ACTIVE')
                .order_by(KernelOrg.id.asc())
                .limit(1)
            )
            return int(org_id) if org_id is not None else None
        except OperationalError as exc:
            msg = str(exc).lower()
            if 'no such table' in msg or 'no such column' in msg:
                return None
            raise

    @staticmethod
    def _business_date(record=None) -> date:
        created = getattr(record, 'created_time', None) if record is not None else None
        if created is not None and hasattr(created, 'date'):
            return created.date()
        return timezone.now().date()

    @staticmethod
    async def _resolve_warehouse_loc(db: AsyncSession, org_id: int, warehouse_id: int) -> KernelLocation:
        from backend.plugin.warehouse.model.warehouse import Warehouse

        wh = await db.scalar(select(Warehouse).where(Warehouse.id == warehouse_id, Warehouse.deleted == 0))
        code = (wh.warehouse_code if wh else f'WH-{warehouse_id}').strip().upper()
        name = (wh.warehouse_name if wh else f'仓库 {warehouse_id}')[:150]
        return await ErpKernelService._get_or_create_location(
            db,
            org_id,
            code,
            name,
            LocationKind.STORAGE.value,
            allow_negative=False,
        )

    @staticmethod
    async def _ensure_rule(
        db: AsyncSession,
        org_id: int,
        mt_code: str,
        val_cls: str,
        dr_code: str,
        cr_code: str,
        summary_tpl: str,
    ) -> None:
        exists = await db.scalar(
            select(KernelAccountRule.id).where(
                KernelAccountRule.org_id == org_id,
                KernelAccountRule.movement_type_code == mt_code,
                KernelAccountRule.valuation_class == val_cls,
                KernelAccountRule.deleted == 0,
            )
        )
        if exists:
            return
        dr = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == org_id,
                KernelGlAccount.code == dr_code,
                KernelGlAccount.deleted == 0,
            )
        )
        cr = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == org_id,
                KernelGlAccount.code == cr_code,
                KernelGlAccount.deleted == 0,
            )
        )
        if dr and cr:
            db.add(
                KernelAccountRule(
                    org_id=org_id,
                    movement_type_code=mt_code,
                    valuation_class=val_cls,
                    debit_account_id=dr.id,
                    credit_account_id=cr.id,
                    summary_template=summary_tpl,
                )
            )
            await db.flush()

    @staticmethod
    def _valuation_class(material) -> str:
        if material is None:
            return 'RAW'
        mtype = getattr(material.material_type, 'value', str(material.material_type))
        return 'FG' if mtype in ('FINISHED_PRODUCT', 'FINISHED_GOOD', 'SEMI_FINISHED') else 'RAW'

    @staticmethod
    async def _lot_no(db: AsyncSession, lot_id: int | None) -> str:
        if lot_id is None:
            return ''
        from backend.plugin.trace.model.trace import MaterialLot

        val = await db.scalar(select(MaterialLot.lot_no).where(MaterialLot.id == lot_id, MaterialLot.deleted == 0))
        return (val or '').strip().upper()

    @staticmethod
    async def _material(db: AsyncSession, material_id: int):
        from backend.plugin.material.model.material import Material

        return await db.scalar(select(Material).where(Material.id == material_id, Material.deleted == 0))

    # ---------------- Purchasing ----------------

    @staticmethod
    async def on_purchase_receipt(
        db: AsyncSession,
        receipt,
        receipt_lines: list,
        po_line_map: dict,
    ) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or not receipt_lines:
            return
        await ErpKernelService._lock_org(db, org_id)
        supplier_loc = await ErpKernelService._get_or_create_location(
            db,
            org_id,
            'VIRT-SUPPLIER',
            '外部供应商虚拟位',
            LocationKind.SUPPLIER_EXTERNAL.value,
            allow_negative=True,
        )
        bdate = KernelAutoSyncService._business_date(receipt)
        for line in receipt_lines:
            wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, line.warehouse_id)
            po_line = po_line_map.get(line.purchase_order_line_id)
            unit_cost = _q(
                po_line.unit_price
                if (po_line is not None and po_line.unit_price is not None)
                else Decimal('0')
            )
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='101',
                    material_code=line.material_code_snapshot,
                    material_name=line.material_name_snapshot,
                    valuation_class='RAW',
                    from_location_id=supplier_loc.id,
                    to_location_id=wh_loc.id,
                    quantity=line.quantity,
                    unit_cost=unit_cost,
                    lot_no=line.lot_no_snapshot or '',
                    partner_code=receipt.supplier_code_snapshot,
                    partner_name=receipt.supplier_name_snapshot,
                    reason_code='AUTO_PURCHASE_RECEIPT',
                    reference_type='SUPPLIER_RECEIPT',
                    reference_no=receipt.receipt_no,
                    idempotency_key=f'BRIDGE:{org_id}:PR:{receipt.id}:{line.id}',
                ),
            )

    # ---------------- Production ----------------

    @staticmethod
    async def on_work_order_released(db: AsyncSession, order) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        await ErpKernelService.ensure_wip_location(db, org_id, order.work_order_no)

    @staticmethod
    async def on_material_issue(
        db: AsyncSession,
        order,
        issue,
        issue_lines: list,
        req_map: dict,
    ) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or not issue_lines:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.work_order_no)
        bdate = KernelAutoSyncService._business_date(issue)
        for line in issue_lines:
            req = req_map.get(line.requirement_id)
            if not req:
                continue
            wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, line.warehouse_id)
            lot_no = await KernelAutoSyncService._lot_no(db, line.lot_id)
            mat_code = req.material_code_snapshot
            mat_name = req.material_name_snapshot
            reason_code = 'AUTO_MATERIAL_ISSUE'
            if line.material_id != req.material_id:
                sub_mat = await KernelAutoSyncService._material(db, line.material_id)
                if sub_mat is not None:
                    mat_code = sub_mat.material_code
                    mat_name = sub_mat.material_name
                    reason_code = 'AUTO_SUBSTITUTE_ISSUE'
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='261',
                    material_code=mat_code,
                    material_name=mat_name,
                    valuation_class='RAW',
                    from_location_id=wh_loc.id,
                    to_location_id=wip_loc.id,
                    quantity=line.quantity,
                    lot_no=lot_no,
                    work_order_no=order.work_order_no,
                    reason_code=reason_code,
                    reference_type='MATERIAL_ISSUE',
                    reference_no=issue.issue_no,
                    idempotency_key=f'BRIDGE:{org_id}:MI:{issue.id}:{line.id}',
                ),
            )

    @staticmethod
    async def on_material_return(
        db: AsyncSession,
        order,
        document,
        return_lines: list,
        issue_line_map: dict,
        req_map: dict,
    ) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or not return_lines:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.work_order_no)
        bdate = KernelAutoSyncService._business_date(document)
        for rline in return_lines:
            orig_iline = issue_line_map.get(rline.issue_line_id)
            if not orig_iline:
                continue
            req = req_map.get(orig_iline.requirement_id)
            if not req:
                continue
            wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, orig_iline.warehouse_id)
            lot_no = await KernelAutoSyncService._lot_no(db, orig_iline.lot_id)
            mat_code = req.material_code_snapshot
            mat_name = req.material_name_snapshot
            reason_code = 'AUTO_MATERIAL_RETURN'
            if orig_iline.material_id != req.material_id:
                sub_mat = await KernelAutoSyncService._material(db, orig_iline.material_id)
                if sub_mat is not None:
                    mat_code = sub_mat.material_code
                    mat_name = sub_mat.material_name
                    reason_code = 'AUTO_SUBSTITUTE_RETURN'
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='262',
                    material_code=mat_code,
                    material_name=mat_name,
                    valuation_class='RAW',
                    from_location_id=wip_loc.id,
                    to_location_id=wh_loc.id,
                    quantity=rline.quantity,
                    lot_no=lot_no,
                    work_order_no=order.work_order_no,
                    reason_code=reason_code,
                    reference_type='MATERIAL_RETURN',
                    reference_no=document.return_no,
                    idempotency_key=f'BRIDGE:{org_id}:MR:{document.id}:{rline.id}',
                ),
            )

    @staticmethod
    async def _feeding_consumed_qty_by_orig_code(db: AsyncSession, work_order_id: int) -> dict[str, Decimal]:
        """Return original-equivalent feeding auto-consumed qty keyed by original requirement material_code."""
        try:
            from sqlalchemy.exc import ProgrammingError
            from backend.plugin.production.model.feeding import FeedingTransaction, StationMaterialFeeding
            from backend.plugin.production.model.production import WorkOrderMaterialRequirement

            stmt = (
                select(
                    WorkOrderMaterialRequirement.material_code_snapshot,
                    StationMaterialFeeding.substitute_approval_id,
                    FeedingTransaction.quantity_delta,
                )
                .join(StationMaterialFeeding, StationMaterialFeeding.id == FeedingTransaction.feeding_id)
                .join(
                    WorkOrderMaterialRequirement,
                    WorkOrderMaterialRequirement.id == StationMaterialFeeding.requirement_id,
                )
                .where(
                    StationMaterialFeeding.work_order_id == work_order_id,
                    StationMaterialFeeding.deleted == 0,
                    FeedingTransaction.tx_type == 'AUTO_CONSUME',
                    FeedingTransaction.deleted == 0,
                )
            )
            rows = (await db.execute(stmt)).all()
            if not rows:
                return {}
            sub_ids = {r[1] for r in rows if r[1] is not None}
            ratio_map: dict[int, Decimal] = {}
            if sub_ids:
                from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

                for sub in (
                    await db.scalars(
                        select(WorkOrderSubstituteApproval).where(
                            WorkOrderSubstituteApproval.id.in_(sub_ids),
                            WorkOrderSubstituteApproval.deleted == 0,
                        )
                    )
                ).all():
                    if sub.conversion_ratio_snapshot and sub.conversion_ratio_snapshot > 0:
                        ratio_map[sub.id] = Decimal(str(sub.conversion_ratio_snapshot))
            totals: dict[str, Decimal] = {}
            for orig_code, sub_id, delta in rows:
                code = str(orig_code or '').strip().upper()
                if not code:
                    continue
                qty = abs(Decimal(str(delta or 0)))
                ratio = ratio_map.get(sub_id, Decimal('1')) if sub_id else Decimal('1')
                equiv = _q(qty / ratio)
                totals[code] = _q(totals.get(code, Decimal('0')) + equiv)
            return totals
        except Exception as exc:
            msg = str(exc).lower()
            if 'no such table' in msg or 'no such column' in msg or "doesn't exist" in msg:
                return {}
            raise

    @staticmethod
    async def on_operation_complete(
        db: AsyncSession,
        order,
        operation,
        execution,
        good_qty: Decimal,
        scrap_qty: Decimal,
        component_lots: dict[str, str] | None = None,
        excluded_material_codes: set[str] | None = None,
    ) -> list[str]:
        """Run BACKFLUSH_OP profiles inside the same transaction when an operation completes."""
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return []
        op_code = (operation.operation_code_snapshot or '').strip().upper()
        if not op_code:
            return []
        await ErpKernelService._lock_org(db, org_id)
        has_op_profile = await db.scalar(
            select(func.count())
            .select_from(KernelBackflushProfile)
            .where(
                KernelBackflushProfile.org_id == org_id,
                KernelBackflushProfile.product_code == order.product_code_snapshot.strip().upper(),
                KernelBackflushProfile.operation_code == op_code,
                KernelBackflushProfile.issue_mode == IssueMode.BACKFLUSH_OP.value,
                KernelBackflushProfile.status == 'ACTIVE',
                KernelBackflushProfile.deleted == 0,
            )
        )
        if not has_op_profile:
            return []
        excluded = {c.strip().upper() for c in (excluded_material_codes or set()) if c}
        bf_res = await ErpKernelService.report_and_backflush(
            db,
            ReportBackflushRequest(
                org_id=org_id,
                business_date=KernelAutoSyncService._business_date(execution),
                report_no=execution.execution_no,
                work_order_no=order.work_order_no,
                product_code=order.product_code_snapshot,
                product_name=order.product_name_snapshot,
                good_qty=good_qty,
                scrap_qty=scrap_qty,
                operation_code=op_code,
                component_lots=component_lots or {},
                excluded_component_codes=sorted(excluded),
                post_finished_receipt=False,
                idempotency_key=f'BRIDGE:{org_id}:OPRPT:{execution.id}',
            ),
        )
        return [log.component_code.strip().upper() for log in bf_res.logs]

    @staticmethod
    async def on_production_report(db: AsyncSession, order, report, lot) -> None:
        from backend.plugin.production.model.production import WorkOrderMaterialRequirement

        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.work_order_no)
        transform_loc = await ErpKernelService._get_or_create_location(
            db,
            org_id,
            'VIRT-TRANSFORM',
            '生产转化虚拟位',
            LocationKind.PRODUCTION_TRANSFORM.value,
            allow_negative=True,
        )
        fg_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, report.warehouse_id)
        fg_lot_no = (lot.lot_no.strip().upper() if (lot is not None and lot.lot_no) else '')
        bdate = KernelAutoSyncService._business_date(report)
        rpt_key = f'BRIDGE:{org_id}:RPT:{report.id}'

        # Compute proportional BOM consumption per material for clearing WIP -> VIRT-TRANSFORM (109)
        reqs = list(
            (
                await db.scalars(
                    select(WorkOrderMaterialRequirement).where(
                        WorkOrderMaterialRequirement.work_order_id == order.id,
                        WorkOrderMaterialRequirement.deleted == 0,
                    )
                )
            ).all()
        )
        ratio = (
            Decimal(str(report.good_quantity)) / Decimal(str(order.planned_quantity))
            if order.planned_quantity and order.planned_quantity > 0
            else Decimal('0')
        )
        remaining_target: dict[str, Decimal] = {}
        for req in reqs:
            mcode = req.material_code_snapshot.strip().upper()
            remaining_target[mcode] = _q(remaining_target.get(mcode, Decimal('0')) + Decimal(str(req.required_quantity)) * ratio)

        # Avoid double backflushing materials already covered by station feeding (keyed by original requirement code).
        feeding_consumed_map = await KernelAutoSyncService._feeding_consumed_qty_by_orig_code(db, order.id)
        excluded_complete_codes: set[str] = set()
        if feeding_consumed_map:
            for orig_code, consumed_equiv in feeding_consumed_map.items():
                req_target = remaining_target.get(orig_code, Decimal('0'))
                if consumed_equiv > 0 and (req_target <= 0 or consumed_equiv >= req_target):
                    excluded_complete_codes.add(orig_code)

        # Also map approved substitute materials on this WO so proportional WIP 109 clears accurately (never draining over-issued WIP).
        try:
            from backend.plugin.bom.model.substitute import WorkOrderSubstituteApproval

            sub_rows = (
                await db.scalars(
                    select(WorkOrderSubstituteApproval).where(
                        WorkOrderSubstituteApproval.work_order_id == order.id,
                        WorkOrderSubstituteApproval.deleted == 0,
                    )
                )
            ).all()
            for sr in sub_rows:
                sub_mat = await KernelAutoSyncService._material(db, sr.substitute_material_id)
                if sub_mat is not None:
                    scode = sub_mat.material_code.strip().upper()
                    # Target proportional to approved substitute quantity (linear across partial reports, never exponential decay)
                    sub_target = _q(Decimal(str(sr.approved_substitute_quantity)) * ratio)
                    if sub_target > 0:
                        remaining_target[scode] = _q(remaining_target.get(scode, Decimal('0')) + sub_target)
        except Exception as exc:
            msg = str(exc).lower()
            if 'no such table' not in msg and 'no such column' not in msg and "doesn't exist" not in msg:
                raise

        complete_profile_count = (
            await db.scalar(
                select(func.count())
                .select_from(KernelBackflushProfile)
                .where(
                    KernelBackflushProfile.org_id == org_id,
                    KernelBackflushProfile.product_code == order.product_code_snapshot.strip().upper(),
                    KernelBackflushProfile.status == 'ACTIVE',
                    KernelBackflushProfile.issue_mode == IssueMode.BACKFLUSH_COMPLETE.value,
                    KernelBackflushProfile.deleted == 0,
                )
            )
            or 0
        )

        if complete_profile_count > 0:
            # Backflush branch: run BACKFLUSH_COMPLETE profiles (excluding codes already covered by feeding)
            bf_res = await ErpKernelService.report_and_backflush(
                db,
                ReportBackflushRequest(
                    org_id=org_id,
                    business_date=bdate,
                    report_no=report.report_no,
                    work_order_no=order.work_order_no,
                    product_code=order.product_code_snapshot,
                    product_name=order.product_name_snapshot,
                    good_qty=report.good_quantity,
                    scrap_qty=report.scrap_quantity,
                    excluded_component_codes=sorted(excluded_complete_codes),
                    post_finished_receipt=(report.good_quantity > 0),
                    fg_location_id=fg_loc.id,
                    fg_lot_no=fg_lot_no,
                    idempotency_key=rpt_key,
                ),
            )
            # Clear backflushed qty + proportional direct/feeding/BACKFLUSH_OP/substitute WIP balances via 109 (strictly capped by need)
            for log in bf_res.logs:
                ccode = log.component_code.strip().upper()
                if log.flushed_qty and log.flushed_qty > 0:
                    remaining_target[ccode] = _q(max(remaining_target.get(ccode, Decimal('0')), Decimal(str(log.flushed_qty))))
            wip_bals = list(
                (
                    await db.scalars(
                        select(KernelStockWipBalance)
                        .where(
                            KernelStockWipBalance.org_id == org_id,
                            KernelStockWipBalance.location_id == wip_loc.id,
                            KernelStockWipBalance.quantity > 0,
                            KernelStockWipBalance.deleted == 0,
                        )
                        .order_by(KernelStockWipBalance.id)
                    )
                ).all()
            )
            for bal in wip_bals:
                need = remaining_target.get(bal.material_code, Decimal('0'))
                if need <= 0:
                    continue
                take = _q(min(Decimal(str(bal.quantity)), need))
                if take <= 0:
                    continue
                remaining_target[bal.material_code] = _q(need - take)
                await ErpKernelService.consume_wip_for_completion(
                    db,
                    PostMovementRequest(
                        org_id=org_id,
                        business_date=bdate,
                        movement_type_code='109',
                        material_code=bal.material_code,
                        material_name=bal.material_name,
                        valuation_class='RAW',
                        from_location_id=wip_loc.id,
                        to_location_id=transform_loc.id,
                        quantity=take,
                        unit_cost=bal.unit_cost,
                        lot_no=bal.lot_no,
                        work_order_no=order.work_order_no,
                        reason_code='AUTO_WIP_CONSUME',
                        reference_type='PRODUCTION_REPORT',
                        reference_no=report.report_no,
                        idempotency_key=f'{rpt_key}:WIP109:{bal.id}',
                    ),
                )
            return

        # Direct-issue / op-backflush / feeding branch: consume proportional WIP balances via 109 (strictly capped by need)
        consumed_value = Decimal('0')
        wip_bals = list(
            (
                await db.scalars(
                    select(KernelStockWipBalance)
                    .where(
                        KernelStockWipBalance.org_id == org_id,
                        KernelStockWipBalance.location_id == wip_loc.id,
                        KernelStockWipBalance.quantity > 0,
                        KernelStockWipBalance.deleted == 0,
                    )
                    .order_by(KernelStockWipBalance.id)
                )
            ).all()
        )
        for bal in wip_bals:
            need = remaining_target.get(bal.material_code, Decimal('0'))
            if need <= 0:
                continue
            take = _q(min(Decimal(str(bal.quantity)), need))
            if take <= 0:
                continue
            remaining_target[bal.material_code] = _q(need - take)
            bal_cost = _q(bal.unit_cost)
            await ErpKernelService.consume_wip_for_completion(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='109',
                    material_code=bal.material_code,
                    material_name=bal.material_name,
                    valuation_class='RAW',
                    from_location_id=wip_loc.id,
                    to_location_id=transform_loc.id,
                    quantity=take,
                    unit_cost=bal_cost,
                    lot_no=bal.lot_no,
                    work_order_no=order.work_order_no,
                    reason_code='AUTO_WIP_CONSUME',
                    reference_type='PRODUCTION_REPORT',
                    reference_no=report.report_no,
                    idempotency_key=f'{rpt_key}:WIP109:{bal.id}',
                ),
            )
            consumed_value = _q(consumed_value + _q(take * bal_cost))

        if report.good_quantity > 0:
            fg_unit_cost = _q(consumed_value / Decimal(str(report.good_quantity))) if consumed_value > 0 else Decimal('0')
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='101',
                    material_code=order.product_code_snapshot,
                    material_name=order.product_name_snapshot,
                    valuation_class='FG',
                    from_location_id=transform_loc.id,
                    to_location_id=fg_loc.id,
                    quantity=report.good_quantity,
                    unit_cost=fg_unit_cost,
                    lot_no=fg_lot_no,
                    work_order_no=order.work_order_no,
                    reason_code='AUTO_PRODUCTION_REPORT',
                    reference_type='PRODUCTION_REPORT',
                    reference_no=report.report_no,
                    idempotency_key=f'{rpt_key}:FG101',
                ),
            )

    # ---------------- Sales ----------------

    @staticmethod
    async def on_sales_shipment(
        db: AsyncSession,
        shipment,
        shipment_lines: list,
        so_line_map: dict,
    ) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or not shipment_lines:
            return
        await ErpKernelService._lock_org(db, org_id)
        cust_loc = await ErpKernelService._get_or_create_location(
            db,
            org_id,
            'VIRT-CUSTOMER',
            '外部客户虚拟位',
            LocationKind.CUSTOMER_EXTERNAL.value,
            allow_negative=True,
        )
        bdate = KernelAutoSyncService._business_date(shipment)
        for line in shipment_lines:
            so_line = so_line_map.get(line.sales_order_line_id)
            if not so_line:
                continue
            mat = await KernelAutoSyncService._material(db, line.material_id)
            val_cls = KernelAutoSyncService._valuation_class(mat)
            if val_cls == 'RAW':
                await KernelAutoSyncService._ensure_rule(
                    db, org_id, '601', 'RAW', '6401', '1403', '原料销售出库结转成本 {material_code}'
                )
            wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, line.warehouse_id)
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='601',
                    material_code=so_line.material_code_snapshot,
                    material_name=so_line.material_name_snapshot,
                    valuation_class=val_cls,
                    from_location_id=wh_loc.id,
                    to_location_id=cust_loc.id,
                    quantity=line.quantity,
                    lot_no=line.lot_no_snapshot or '',
                    partner_code=shipment.customer_code_snapshot,
                    partner_name=shipment.customer_name_snapshot,
                    reason_code='AUTO_SALES_SHIPMENT',
                    reference_type='SALES_SHIPMENT',
                    reference_no=shipment.shipment_no,
                    idempotency_key=f'BRIDGE:{org_id}:SHP:{shipment.id}:{line.id}',
                ),
            )

    # ---------------- Inventory Transfer / Adjustment / Scrap ----------------

    @staticmethod
    async def on_stock_transfer(db: AsyncSession, movement, lines: list) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or not lines:
            return
        await ErpKernelService._lock_org(db, org_id)
        bdate = KernelAutoSyncService._business_date(movement)
        for line in lines:
            if line.from_warehouse_id == line.to_warehouse_id:
                continue
            from_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, line.from_warehouse_id)
            to_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, line.to_warehouse_id)
            if from_loc.id == to_loc.id:
                continue
            mat = await KernelAutoSyncService._material(db, line.material_id)
            if not mat:
                continue
            lot_no = await KernelAutoSyncService._lot_no(db, line.lot_id)
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='311',
                    material_code=mat.material_code,
                    material_name=mat.material_name,
                    valuation_class=KernelAutoSyncService._valuation_class(mat),
                    from_location_id=from_loc.id,
                    to_location_id=to_loc.id,
                    quantity=line.quantity,
                    lot_no=lot_no,
                    reason_code='AUTO_STOCK_TRANSFER',
                    reference_type='STOCK_MOVEMENT',
                    reference_no=movement.movement_no,
                    idempotency_key=f'BRIDGE:{org_id}:MOV:{movement.id}:{line.id}',
                ),
            )

    @staticmethod
    async def on_stock_adjustment(db: AsyncSession, tx) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or tx.quantity_delta == 0:
            return
        await ErpKernelService._lock_org(db, org_id)
        mat = await KernelAutoSyncService._material(db, tx.material_id)
        if not mat:
            return
        val_cls = KernelAutoSyncService._valuation_class(mat)
        wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, tx.warehouse_id)
        lot_no = await KernelAutoSyncService._lot_no(db, tx.lot_id)
        bdate = KernelAutoSyncService._business_date(tx)
        qty = _q(abs(Decimal(str(tx.quantity_delta))))
        if tx.quantity_delta > 0:
            supplier_loc = await ErpKernelService._get_or_create_location(
                db, org_id, 'VIRT-SUPPLIER', '外部供应商虚拟位', LocationKind.SUPPLIER_EXTERNAL.value, allow_negative=True
            )
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='101',
                    material_code=mat.material_code,
                    material_name=mat.material_name,
                    valuation_class=val_cls,
                    from_location_id=supplier_loc.id,
                    to_location_id=wh_loc.id,
                    quantity=qty,
                    unit_cost=Decimal('0'),
                    lot_no=lot_no,
                    reason_code='AUTO_STOCK_ADJUST_IN',
                    reference_type='STOCK_ADJUSTMENT',
                    reference_no=tx.reference_no or tx.transaction_no,
                    idempotency_key=f'BRIDGE:{org_id}:ADJ:{tx.id}',
                ),
            )
        else:
            scrap_loc = await ErpKernelService._get_or_create_location(
                db, org_id, 'VIRT-SCRAP', '虚拟报废核销位', LocationKind.SCRAP.value, allow_negative=True
            )
            await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=bdate,
                    movement_type_code='551',
                    material_code=mat.material_code,
                    material_name=mat.material_name,
                    valuation_class=val_cls,
                    from_location_id=wh_loc.id,
                    to_location_id=scrap_loc.id,
                    quantity=qty,
                    lot_no=lot_no,
                    reason_code='AUTO_STOCK_ADJUST_OUT',
                    reference_type='STOCK_ADJUSTMENT',
                    reference_no=tx.reference_no or tx.transaction_no,
                    idempotency_key=f'BRIDGE:{org_id}:ADJ:{tx.id}',
                ),
            )

    @staticmethod
    async def on_stock_scrap(db: AsyncSession, tx) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None or tx.quantity_delta >= 0:
            return
        await ErpKernelService._lock_org(db, org_id)
        mat = await KernelAutoSyncService._material(db, tx.material_id)
        if not mat:
            return
        val_cls = KernelAutoSyncService._valuation_class(mat)
        wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, tx.warehouse_id)
        scrap_loc = await ErpKernelService._get_or_create_location(
            db, org_id, 'VIRT-SCRAP', '虚拟报废核销位', LocationKind.SCRAP.value, allow_negative=True
        )
        lot_no = await KernelAutoSyncService._lot_no(db, tx.lot_id)
        await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=KernelAutoSyncService._business_date(tx),
                movement_type_code='551',
                material_code=mat.material_code,
                material_name=mat.material_name,
                valuation_class=val_cls,
                from_location_id=wh_loc.id,
                to_location_id=scrap_loc.id,
                quantity=_q(abs(Decimal(str(tx.quantity_delta)))),
                lot_no=lot_no,
                reason_code='AUTO_STOCK_SCRAP',
                reference_type=tx.reference_type or 'SCRAP',
                reference_no=tx.reference_no or tx.transaction_no,
                idempotency_key=f'BRIDGE:{org_id}:SCRAP:{tx.id}',
            ),
        )

    # ---------------- One-click Opening Balance Alignment ----------------

    @staticmethod
    async def sync_opening_balances(
        db: AsyncSession,
        org_id: int,
        default_unit_cost: Decimal = Decimal('0'),
    ) -> BridgeSyncResult:
        from backend.plugin.erp_kernel.model import KernelStockWipLedger
        from backend.plugin.inventory.model.inventory import InventoryBalance

        await ErpKernelService._lock_org(db, org_id)
        supplier_loc = await ErpKernelService._get_or_create_location(
            db, org_id, 'VIRT-SUPPLIER', '外部供应商虚拟位', LocationKind.SUPPLIER_EXTERNAL.value, allow_negative=True
        )
        rows = list(
            (
                await db.scalars(
                    select(InventoryBalance)
                    .where(InventoryBalance.quantity > 0, InventoryBalance.deleted == 0)
                    .order_by(InventoryBalance.id)
                )
            ).all()
        )
        today = timezone.now().date()
        created_count = 0
        reused_count = 0
        ledger_ids: list[int] = []
        for bal in rows:
            idem_key = f'OPENING:{org_id}:{bal.id}'
            existed = await db.scalar(
                select(KernelStockWipLedger.id)
                .where(KernelStockWipLedger.idempotency_key == idem_key, KernelStockWipLedger.deleted == 0)
                .limit(1)
            )
            if existed is not None:
                ledger_ids.append(existed)
                reused_count += 1
                continue
            mat = await KernelAutoSyncService._material(db, bal.material_id)
            if not mat:
                continue
            wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, bal.warehouse_id)
            lot_no = await KernelAutoSyncService._lot_no(db, bal.lot_id)
            detail = await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=today,
                    movement_type_code='101',
                    material_code=mat.material_code,
                    material_name=mat.material_name,
                    valuation_class=KernelAutoSyncService._valuation_class(mat),
                    from_location_id=supplier_loc.id,
                    to_location_id=wh_loc.id,
                    quantity=bal.quantity,
                    unit_cost=_q(default_unit_cost),
                    lot_no=lot_no,
                    reason_code='OPENING_BALANCE_ALIGN',
                    reference_type='OPENING_BALANCE',
                    reference_no=f'BAL-{bal.id}',
                    idempotency_key=idem_key,
                ),
            )
            ledger_ids.append(detail.id)
            created_count += 1
        return BridgeSyncResult(
            source_type='OPENING_BALANCE',
            source_id=org_id,
            source_no=f'ORG-{org_id}',
            created_count=created_count,
            reused_count=reused_count,
            ledger_ids=ledger_ids,
            message=f'期初库存对齐完成：新增 {created_count} 条，复用 {reused_count} 条',
        )

    # ---------------- Subcontracting ----------------

    @staticmethod
    async def on_subcontract_confirmed(db: AsyncSession, order) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        await ErpKernelService.ensure_wip_location(db, org_id, order.order_no)

    @staticmethod
    async def on_subcontract_issue(db: AsyncSession, order, req, issue) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.order_no)
        wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, issue.warehouse_id)
        lot_no = (issue.lot_no_snapshot or '').strip().upper()
        await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=KernelAutoSyncService._business_date(issue),
                movement_type_code='261',
                material_code=req.material_code_snapshot,
                material_name=req.material_name_snapshot,
                valuation_class='RAW',
                from_location_id=wh_loc.id,
                to_location_id=wip_loc.id,
                quantity=issue.quantity,
                lot_no=lot_no,
                work_order_no=order.order_no,
                partner_code=order.supplier_code_snapshot,
                partner_name=order.supplier_name_snapshot,
                reason_code='SUBCONTRACT_ISSUE',
                reference_type='SUBCONTRACT_ISSUE',
                reference_no=issue.issue_no,
                idempotency_key=f'BRIDGE:{org_id}:SC_ISS:{issue.id}',
            ),
        )

    @staticmethod
    async def on_subcontract_receipt(
        db: AsyncSession,
        order,
        receipt,
        consumed_by_material: dict[str, Decimal],
        lot_no: str = '',
    ) -> None:
        from backend.plugin.erp_kernel.model import KernelUniversalJournal

        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.order_no)
        transform_loc = await ErpKernelService._get_or_create_location(
            db,
            org_id,
            'VIRT-TRANSFORM',
            '生产转化虚拟位',
            LocationKind.PRODUCTION_TRANSFORM.value,
            allow_negative=True,
        )
        fg_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, receipt.warehouse_id)
        bdate = KernelAutoSyncService._business_date(receipt)

        # 1. Consume company-owned materials from vendor WIP:<ORDER_NO> via 109
        remaining = {k.strip().upper(): _q(v) for k, v in consumed_by_material.items() if v > 0}
        consumed_mat_cost = Decimal('0')
        if remaining:
            wip_bals = list(
                (
                    await db.scalars(
                        select(KernelStockWipBalance)
                        .where(
                            KernelStockWipBalance.org_id == org_id,
                            KernelStockWipBalance.location_id == wip_loc.id,
                            KernelStockWipBalance.quantity > 0,
                            KernelStockWipBalance.deleted == 0,
                        )
                        .order_by(KernelStockWipBalance.id)
                    )
                ).all()
            )
            for bal in wip_bals:
                need = remaining.get(bal.material_code, Decimal('0'))
                if need <= 0:
                    continue
                take = _q(min(Decimal(str(bal.quantity)), need))
                if take <= 0:
                    continue
                bal_cost = _q(bal.unit_cost)
                await ErpKernelService.consume_wip_for_completion(
                    db,
                    PostMovementRequest(
                        org_id=org_id,
                        business_date=bdate,
                        movement_type_code='109',
                        material_code=bal.material_code,
                        material_name=bal.material_name,
                        valuation_class='RAW',
                        from_location_id=wip_loc.id,
                        to_location_id=transform_loc.id,
                        quantity=take,
                        unit_cost=bal_cost,
                        lot_no=bal.lot_no,
                        work_order_no=order.order_no,
                        partner_code=order.supplier_code_snapshot,
                        partner_name=order.supplier_name_snapshot,
                        reason_code='SUBCONTRACT_CONSUME',
                        reference_type='SUBCONTRACT_RECEIPT',
                        reference_no=receipt.receipt_no,
                        idempotency_key=f'BRIDGE:{org_id}:SC_RCV:{receipt.id}:109:{bal.id}',
                    ),
                )
                consumed_mat_cost = _q(consumed_mat_cost + _q(take * bal_cost))
                remaining[bal.material_code] = _q(need - take)

        # 2. Accrue subcontract processing fee: Dr 5001 生产成本 / Cr 2202 应付账款-暂估应付
        fee_amt = _q(receipt.processing_fee_amount)
        if fee_amt > 0:
            period = await ErpKernelService._period_for_date(db, org_id, bdate, require_open=True)
            vno = f'SCF-{receipt.id}'
            exists_v = await db.scalar(
                select(KernelUniversalJournal.id)
                .where(
                    KernelUniversalJournal.org_id == org_id,
                    KernelUniversalJournal.voucher_no == vno,
                    KernelUniversalJournal.deleted == 0,
                )
                .limit(1)
            )
            if not exists_v:
                acct_5001 = await ErpKernelService._ensure_account(
                    db, org_id, '5001', '生产成本-基本生产', AccountCategory.COST.value, BalanceDirection.DEBIT.value
                )
                acct_2202 = await ErpKernelService._ensure_account(
                    db,
                    org_id,
                    '2202',
                    '应付账款-暂估应付',
                    AccountCategory.LIABILITY.value,
                    BalanceDirection.CREDIT.value,
                )
                await ErpKernelService._post_journal_pair(
                    db,
                    org_id=org_id,
                    period_id=period.id,
                    posting_date=bdate,
                    debit_account=acct_5001,
                    credit_account=acct_2202,
                    amount=fee_amt,
                    quantity=receipt.good_quantity,
                    material_code=order.product_code_snapshot,
                    work_order_no=order.order_no,
                    partner_code=order.supplier_code_snapshot,
                    summary=f'委外加工费暂估 {order.order_no} ({order.process_name})',
                    voucher_no=vno,
                )

        # 3. Receive processed FG at (consumed material + processing fee) / good_qty
        fg_unit_cost = (
            _q((consumed_mat_cost + fee_amt) / Decimal(str(receipt.good_quantity)))
            if receipt.good_quantity > 0
            else Decimal('0')
        )
        await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=bdate,
                movement_type_code='101',
                material_code=order.product_code_snapshot,
                material_name=order.product_name_snapshot,
                valuation_class='FG',
                from_location_id=transform_loc.id,
                to_location_id=fg_loc.id,
                quantity=receipt.good_quantity,
                unit_cost=fg_unit_cost,
                lot_no=(lot_no or '').strip().upper(),
                work_order_no=order.order_no,
                partner_code=order.supplier_code_snapshot,
                partner_name=order.supplier_name_snapshot,
                reason_code='SUBCONTRACT_RECEIPT',
                reference_type='SUBCONTRACT_RECEIPT',
                reference_no=receipt.receipt_no,
                idempotency_key=f'BRIDGE:{org_id}:SC_RCV:{receipt.id}',
            ),
        )

    @staticmethod
    async def on_subcontract_return(db: AsyncSession, order, req, doc) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.order_no)
        wh_loc = await KernelAutoSyncService._resolve_warehouse_loc(db, org_id, doc.warehouse_id)
        await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=KernelAutoSyncService._business_date(doc),
                movement_type_code='262',
                material_code=req.material_code_snapshot,
                material_name=req.material_name_snapshot,
                valuation_class='RAW',
                from_location_id=wip_loc.id,
                to_location_id=wh_loc.id,
                quantity=doc.quantity,
                lot_no=(doc.lot_no_snapshot or '').strip().upper(),
                work_order_no=order.order_no,
                partner_code=order.supplier_code_snapshot,
                partner_name=order.supplier_name_snapshot,
                reason_code='SUBCONTRACT_RETURN',
                reference_type='SUBCONTRACT_RETURN',
                reference_no=doc.doc_no,
                idempotency_key=f'BRIDGE:{org_id}:SC_RET:{doc.id}',
            ),
        )

    @staticmethod
    async def on_subcontract_scrap(db: AsyncSession, order, req, doc) -> None:
        org_id = await KernelAutoSyncService._active_org_id(db)
        if org_id is None:
            return
        await ErpKernelService._lock_org(db, org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, org_id, order.order_no)
        scrap_loc = await ErpKernelService._get_or_create_location(
            db, org_id, 'VIRT-SCRAP', '虚拟报废核销位', LocationKind.SCRAP.value, allow_negative=True
        )
        await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=KernelAutoSyncService._business_date(doc),
                movement_type_code='551',
                material_code=req.material_code_snapshot,
                material_name=req.material_name_snapshot,
                valuation_class='RAW',
                from_location_id=wip_loc.id,
                to_location_id=scrap_loc.id,
                quantity=doc.quantity,
                lot_no=(doc.lot_no_snapshot or '').strip().upper(),
                work_order_no=order.order_no,
                partner_code=order.supplier_code_snapshot,
                partner_name=order.supplier_name_snapshot,
                reason_code='SUBCONTRACT_SCRAP',
                reference_type='SUBCONTRACT_SCRAP',
                reference_no=doc.doc_no,
                idempotency_key=f'BRIDGE:{org_id}:SC_SCR:{doc.id}',
            ),
        )


kernel_auto_sync = KernelAutoSyncService()
