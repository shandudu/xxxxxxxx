"""Idempotent bridge service pushing legacy purchasing, sales, and production documents into erp_kernel."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.common.exception import errors
from backend.plugin.erp_kernel.enums import BackflushStatus, IssueMode, LocationKind
from backend.plugin.erp_kernel.model import (
    KernelBackflushLog,
    KernelBackflushProfile,
    KernelStockWipBalance,
    KernelStockWipLedger,
)
from backend.plugin.erp_kernel.schema.bridge import (
    BridgeProductionReportRequest,
    BridgeReceiptRequest,
    BridgeShipmentRequest,
    BridgeSyncResult,
)
from backend.plugin.erp_kernel.schema.erp_kernel import PostMovementRequest, ReportBackflushRequest
from backend.plugin.erp_kernel.service.kernel_service import ErpKernelService, _kernel_conflicts, _q
from backend.utils.timezone import timezone


class KernelBridgeService:
    """Adapter bridging existing ERP/MES plugins into the unified erp_kernel ledger."""

    @staticmethod
    async def _ledger_exists(db: AsyncSession, idempotency_key: str) -> bool:
        existing_id = await db.scalar(
            select(KernelStockWipLedger.id)
            .where(KernelStockWipLedger.idempotency_key == idempotency_key, KernelStockWipLedger.deleted == 0)
            .limit(1)
        )
        return existing_id is not None

    @staticmethod
    @_kernel_conflicts
    async def sync_purchase_receipt(db: AsyncSession, obj: BridgeReceiptRequest) -> BridgeSyncResult:
        from backend.plugin.purchasing.model.purchasing import (
            PurchaseOrderLine,
            SupplierReceipt,
            SupplierReceiptLine,
        )

        receipt = await db.scalar(
            select(SupplierReceipt).where(SupplierReceipt.id == obj.receipt_id, SupplierReceipt.deleted == 0)
        )
        if not receipt:
            raise errors.NotFoundError(msg='SUPPLIER_RECEIPT_NOT_FOUND')

        lines = list(
            (
                await db.scalars(
                    select(SupplierReceiptLine)
                    .where(
                        SupplierReceiptLine.supplier_receipt_id == receipt.id,
                        SupplierReceiptLine.deleted == 0,
                    )
                    .order_by(SupplierReceiptLine.line_no)
                )
            ).all()
        )
        if not lines:
            raise errors.ConflictError(msg='BRIDGE_EMPTY_RECEIPT_LINES')

        po_line_ids = {ln.purchase_order_line_id for ln in lines}
        po_lines = {
            row.id: row
            for row in (
                await db.scalars(
                    select(PurchaseOrderLine).where(
                        PurchaseOrderLine.id.in_(po_line_ids), PurchaseOrderLine.deleted == 0
                    )
                )
            ).all()
        }

        await ErpKernelService._lock_org(db, obj.org_id)
        supplier_loc = await ErpKernelService._get_or_create_location(
            db,
            obj.org_id,
            'VIRT-SUPPLIER',
            '供应商外部虚拟位',
            LocationKind.SUPPLIER_EXTERNAL.value,
            allow_negative=True,
        )
        raw_loc = await ErpKernelService._get_or_create_location(
            db,
            obj.org_id,
            obj.target_location_code,
            f'原料仓库 {obj.target_location_code}',
            LocationKind.STORAGE.value,
            allow_negative=False,
        )

        bdate = obj.business_date or (
            receipt.created_time.date() if getattr(receipt, 'created_time', None) else timezone.now().date()
        )

        created_count = 0
        reused_count = 0
        ledger_ids: list[int] = []
        for line in lines:
            po_line = po_lines.get(line.purchase_order_line_id)
            unit_cost = _q(
                po_line.unit_price
                if (po_line is not None and po_line.unit_price is not None)
                else obj.default_unit_cost
            )
            idem_key = f'BRIDGE:{obj.org_id}:PR:{receipt.id}:{line.id}'
            existed = await KernelBridgeService._ledger_exists(db, idem_key)
            detail = await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=obj.org_id,
                    business_date=bdate,
                    movement_type_code='101',
                    material_code=line.material_code_snapshot,
                    material_name=line.material_name_snapshot,
                    valuation_class='RAW',
                    from_location_id=supplier_loc.id,
                    to_location_id=raw_loc.id,
                    quantity=line.quantity,
                    unit_cost=unit_cost,
                    lot_no=line.lot_no_snapshot or '',
                    partner_code=receipt.supplier_code_snapshot,
                    partner_name=receipt.supplier_name_snapshot,
                    reason_code='BRIDGE_PURCHASE_RECEIPT',
                    reference_type='SUPPLIER_RECEIPT',
                    reference_no=receipt.receipt_no,
                    idempotency_key=idem_key,
                ),
            )
            ledger_ids.append(detail.id)
            if existed:
                reused_count += 1
            else:
                created_count += 1

        return BridgeSyncResult(
            source_type='SUPPLIER_RECEIPT',
            source_id=receipt.id,
            source_no=receipt.receipt_no,
            created_count=created_count,
            reused_count=reused_count,
            ledger_ids=ledger_ids,
            message=f'收货单 {receipt.receipt_no} 已桥接：新增 {created_count} 条，复用 {reused_count} 条',
        )

    @staticmethod
    @_kernel_conflicts
    async def sync_sales_shipment(db: AsyncSession, obj: BridgeShipmentRequest) -> BridgeSyncResult:
        from backend.plugin.sales.model.sales import SalesOrderLine, Shipment, ShipmentLine

        shipment = await db.scalar(select(Shipment).where(Shipment.id == obj.shipment_id, Shipment.deleted == 0))
        if not shipment:
            raise errors.NotFoundError(msg='SHIPMENT_NOT_FOUND')

        lines = list(
            (
                await db.scalars(
                    select(ShipmentLine)
                    .where(ShipmentLine.shipment_id == shipment.id, ShipmentLine.deleted == 0)
                    .order_by(ShipmentLine.line_no)
                )
            ).all()
        )
        if not lines:
            raise errors.ConflictError(msg='BRIDGE_EMPTY_SHIPMENT_LINES')

        so_line_ids = {ln.sales_order_line_id for ln in lines}
        so_lines = {
            row.id: row
            for row in (
                await db.scalars(
                    select(SalesOrderLine).where(
                        SalesOrderLine.id.in_(so_line_ids), SalesOrderLine.deleted == 0
                    )
                )
            ).all()
        }

        await ErpKernelService._lock_org(db, obj.org_id)
        fg_loc = await ErpKernelService._get_or_create_location(
            db,
            obj.org_id,
            obj.source_location_code,
            f'成品仓库 {obj.source_location_code}',
            LocationKind.STORAGE.value,
            allow_negative=False,
        )
        cust_loc = await ErpKernelService._get_or_create_location(
            db,
            obj.org_id,
            'VIRT-CUSTOMER',
            '客户外部虚拟位',
            LocationKind.CUSTOMER_EXTERNAL.value,
            allow_negative=True,
        )

        bdate = obj.business_date or (
            shipment.delivered_at.date()
            if shipment.delivered_at
            else (shipment.created_time.date() if getattr(shipment, 'created_time', None) else timezone.now().date())
        )

        created_count = 0
        reused_count = 0
        ledger_ids: list[int] = []
        for line in lines:
            so_line = so_lines.get(line.sales_order_line_id)
            if not so_line:
                raise errors.NotFoundError(msg=f'SALES_ORDER_LINE_NOT_FOUND:{line.sales_order_line_id}')
            idem_key = f'BRIDGE:{obj.org_id}:SHP:{shipment.id}:{line.id}'
            existed = await KernelBridgeService._ledger_exists(db, idem_key)
            detail = await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=obj.org_id,
                    business_date=bdate,
                    movement_type_code='601',
                    material_code=so_line.material_code_snapshot,
                    material_name=so_line.material_name_snapshot,
                    valuation_class='FG',
                    from_location_id=fg_loc.id,
                    to_location_id=cust_loc.id,
                    quantity=line.quantity,
                    unit_cost=obj.default_unit_cost,
                    lot_no=line.lot_no_snapshot or '',
                    partner_code=shipment.customer_code_snapshot,
                    partner_name=shipment.customer_name_snapshot,
                    reason_code='BRIDGE_SALES_SHIPMENT',
                    reference_type='SALES_SHIPMENT',
                    reference_no=shipment.shipment_no,
                    idempotency_key=idem_key,
                ),
            )
            ledger_ids.append(detail.id)
            if existed:
                reused_count += 1
            else:
                created_count += 1

        return BridgeSyncResult(
            source_type='SALES_SHIPMENT',
            source_id=shipment.id,
            source_no=shipment.shipment_no,
            created_count=created_count,
            reused_count=reused_count,
            ledger_ids=ledger_ids,
            message=f'发货单 {shipment.shipment_no} 已桥接：新增 {created_count} 条，复用 {reused_count} 条',
        )

    @staticmethod
    @_kernel_conflicts
    async def sync_production_report(db: AsyncSession, obj: BridgeProductionReportRequest) -> BridgeSyncResult:
        from backend.plugin.production.model.production import (
            MaterialIssue,
            MaterialIssueLine,
            MaterialReturn,
            MaterialReturnLine,
            ProductionReport,
            WorkOrder,
            WorkOrderMaterialRequirement,
        )
        from backend.plugin.trace.model.trace import MaterialLot

        report = await db.scalar(
            select(ProductionReport).where(ProductionReport.id == obj.report_id, ProductionReport.deleted == 0)
        )
        if not report:
            raise errors.NotFoundError(msg='PRODUCTION_REPORT_NOT_FOUND')

        wo = await db.scalar(select(WorkOrder).where(WorkOrder.id == report.work_order_id, WorkOrder.deleted == 0))
        if not wo:
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')

        await ErpKernelService._lock_org(db, obj.org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, obj.org_id, wo.work_order_no)
        raw_loc = await ErpKernelService._get_or_create_location(
            db,
            obj.org_id,
            obj.source_location_code,
            f'原料仓库 {obj.source_location_code}',
            LocationKind.STORAGE.value,
            allow_negative=False,
        )
        fg_loc = await ErpKernelService._get_or_create_location(
            db,
            obj.org_id,
            obj.fg_location_code,
            f'成品仓库 {obj.fg_location_code}',
            LocationKind.STORAGE.value,
            allow_negative=False,
        )

        bdate = obj.business_date or (
            report.created_time.date() if getattr(report, 'created_time', None) else timezone.now().date()
        )

        created_count = 0
        reused_count = 0
        ledger_ids: list[int] = []
        backlog_count = 0

        if obj.include_material_issues:
            issues = list(
                (
                    await db.scalars(
                        select(MaterialIssue)
                        .where(MaterialIssue.work_order_id == wo.id, MaterialIssue.deleted == 0)
                        .order_by(MaterialIssue.id)
                    )
                ).all()
            )
            issue_map = {row.id: row for row in issues}
            if issue_map:
                issue_lines = list(
                    (
                        await db.scalars(
                            select(MaterialIssueLine)
                            .where(
                                MaterialIssueLine.issue_id.in_(issue_map.keys()),
                                MaterialIssueLine.deleted == 0,
                            )
                            .order_by(MaterialIssueLine.id)
                        )
                    ).all()
                )
                req_ids = {ln.requirement_id for ln in issue_lines}
                req_map = (
                    {
                        row.id: row
                        for row in (
                            await db.scalars(
                                select(WorkOrderMaterialRequirement).where(
                                    WorkOrderMaterialRequirement.id.in_(req_ids),
                                    WorkOrderMaterialRequirement.deleted == 0,
                                )
                            )
                        ).all()
                    }
                    if req_ids
                    else {}
                )
                lot_ids = {ln.lot_id for ln in issue_lines if ln.lot_id is not None}
                lot_map = (
                    {
                        row.id: row.lot_no
                        for row in (
                            await db.scalars(
                                select(MaterialLot).where(MaterialLot.id.in_(lot_ids), MaterialLot.deleted == 0)
                            )
                        ).all()
                    }
                    if lot_ids
                    else {}
                )
                for line in issue_lines:
                    issue = issue_map[line.issue_id]
                    req = req_map.get(line.requirement_id)
                    if not req:
                        continue
                    mat_code = req.material_code_snapshot
                    mat_name = req.material_name_snapshot
                    lot_no = lot_map.get(line.lot_id, '') if line.lot_id else ''
                    idem_key = f'BRIDGE:{obj.org_id}:MI:{issue.id}:{line.id}'
                    existed = await KernelBridgeService._ledger_exists(db, idem_key)
                    existing_bal = await db.scalar(
                        select(KernelStockWipBalance.unit_cost).where(
                            KernelStockWipBalance.org_id == obj.org_id,
                            KernelStockWipBalance.location_id == raw_loc.id,
                            KernelStockWipBalance.material_code == mat_code.strip().upper(),
                            KernelStockWipBalance.lot_no == lot_no.strip().upper(),
                            KernelStockWipBalance.deleted == 0,
                        )
                    )
                    unit_cost = None if (existing_bal is not None and existing_bal > 0) else obj.default_raw_unit_cost
                    detail = await ErpKernelService.post_movement(
                        db,
                        PostMovementRequest(
                            org_id=obj.org_id,
                            business_date=bdate,
                            movement_type_code='261',
                            material_code=mat_code,
                            material_name=mat_name,
                            valuation_class='RAW',
                            from_location_id=raw_loc.id,
                            to_location_id=wip_loc.id,
                            quantity=line.quantity,
                            unit_cost=unit_cost,
                            lot_no=lot_no,
                            work_order_no=wo.work_order_no,
                            reason_code='BRIDGE_MATERIAL_ISSUE',
                            reference_type='MATERIAL_ISSUE',
                            reference_no=issue.issue_no,
                            idempotency_key=idem_key,
                        ),
                    )
                    ledger_ids.append(detail.id)
                    if existed:
                        reused_count += 1
                    else:
                        created_count += 1

                # Also bridge any material returns (262) linked to this work order's issues
                returns = list(
                    (
                        await db.scalars(
                            select(MaterialReturn)
                            .where(MaterialReturn.work_order_id == wo.id, MaterialReturn.deleted == 0)
                            .order_by(MaterialReturn.id)
                        )
                    ).all()
                )
                return_map = {row.id: row for row in returns}
                issue_line_map = {ln.id: ln for ln in issue_lines}
                if return_map:
                    ret_lines = list(
                        (
                            await db.scalars(
                                select(MaterialReturnLine)
                                .where(
                                    MaterialReturnLine.return_id.in_(return_map.keys()),
                                    MaterialReturnLine.deleted == 0,
                                )
                                .order_by(MaterialReturnLine.id)
                            )
                        ).all()
                    )
                    for rline in ret_lines:
                        ret_hdr = return_map[rline.return_id]
                        orig_iline = issue_line_map.get(rline.issue_line_id)
                        if not orig_iline:
                            continue
                        req = req_map.get(orig_iline.requirement_id)
                        if not req:
                            continue
                        lot_no = lot_map.get(orig_iline.lot_id, '') if orig_iline.lot_id else ''
                        ret_key = f'BRIDGE:{obj.org_id}:MR:{ret_hdr.id}:{rline.id}'
                        ret_existed = await KernelBridgeService._ledger_exists(db, ret_key)
                        ret_detail = await ErpKernelService.post_movement(
                            db,
                            PostMovementRequest(
                                org_id=obj.org_id,
                                business_date=bdate,
                                movement_type_code='262',
                                material_code=req.material_code_snapshot,
                                material_name=req.material_name_snapshot,
                                valuation_class='RAW',
                                from_location_id=wip_loc.id,
                                to_location_id=raw_loc.id,
                                quantity=rline.quantity,
                                lot_no=lot_no,
                                work_order_no=wo.work_order_no,
                                reason_code='BRIDGE_MATERIAL_RETURN',
                                reference_type='MATERIAL_RETURN',
                                reference_no=ret_hdr.return_no,
                                idempotency_key=ret_key,
                            ),
                        )
                        ledger_ids.append(ret_detail.id)
                        if ret_existed:
                            reused_count += 1
                        else:
                            created_count += 1

        # Resolve FG lot_no from ProductionReport.lot_id so downstream lot-specific shipments match
        fg_lot_no = ''
        if report.lot_id is not None:
            fg_lot_row = await db.scalar(
                select(MaterialLot.lot_no).where(MaterialLot.id == report.lot_id, MaterialLot.deleted == 0)
            )
            fg_lot_no = (fg_lot_row or '').strip().upper()

        profile_count = await db.scalar(
            select(func.count())
            .select_from(KernelBackflushProfile)
            .where(
                KernelBackflushProfile.org_id == obj.org_id,
                KernelBackflushProfile.product_code == wo.product_code_snapshot.strip().upper(),
                KernelBackflushProfile.status == 'ACTIVE',
                KernelBackflushProfile.issue_mode.in_(
                    [IssueMode.BACKFLUSH_OP.value, IssueMode.BACKFLUSH_COMPLETE.value]
                ),
                KernelBackflushProfile.deleted == 0,
            )
        )
        rpt_key = f'BRIDGE:{obj.org_id}:RPT:{report.id}'
        fg_key = f'{rpt_key}:FG101'
        if profile_count and profile_count > 0:
            fg_existed = await KernelBridgeService._ledger_exists(db, fg_key)
            existing_bf_keys = set(
                (
                    await db.scalars(
                        select(KernelBackflushLog.idempotency_key).where(
                            KernelBackflushLog.idempotency_key.like(f'{rpt_key}:BF:%'),
                            KernelBackflushLog.deleted == 0,
                        )
                    )
                ).all()
            )
            result = await ErpKernelService.report_and_backflush(
                db,
                ReportBackflushRequest(
                    org_id=obj.org_id,
                    business_date=bdate,
                    report_no=report.report_no,
                    work_order_no=wo.work_order_no,
                    product_code=wo.product_code_snapshot,
                    product_name=wo.product_name_snapshot,
                    good_qty=report.good_quantity,
                    scrap_qty=report.scrap_quantity,
                    operation_code=obj.operation_code,
                    component_lots=obj.component_lots,
                    post_finished_receipt=True,
                    fg_location_id=fg_loc.id,
                    fg_lot_no=fg_lot_no,
                    fg_standard_unit_cost=obj.fg_unit_cost,
                    idempotency_key=rpt_key,
                ),
            )
            for log in result.logs:
                if log.stock_ledger_id is not None:
                    ledger_ids.append(log.stock_ledger_id)
                    bf_key = f'{rpt_key}:BF:{log.component_code}'
                    if bf_key in existing_bf_keys:
                        reused_count += 1
                    else:
                        created_count += 1
                if log.status == BackflushStatus.PARTIAL_BACKLOG.value:
                    backlog_count += 1
            if result.fg_ledger is not None:
                ledger_ids.append(result.fg_ledger.id)
                if fg_existed:
                    reused_count += 1
                else:
                    created_count += 1
            elif fg_existed:
                reused_count += 1
        elif report.good_quantity > 0:
            transform_loc = await ErpKernelService._get_or_create_location(
                db,
                obj.org_id,
                'VIRT-TRANSFORM',
                '生产转化虚拟位',
                LocationKind.PRODUCTION_TRANSFORM.value,
                allow_negative=True,
            )
            fg_existed = await KernelBridgeService._ledger_exists(db, fg_key)
            fg_detail = await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=obj.org_id,
                    business_date=bdate,
                    movement_type_code='101',
                    material_code=wo.product_code_snapshot,
                    material_name=wo.product_name_snapshot,
                    valuation_class='FG',
                    from_location_id=transform_loc.id,
                    to_location_id=fg_loc.id,
                    quantity=report.good_quantity,
                    unit_cost=obj.fg_unit_cost if obj.fg_unit_cost is not None else Decimal('0'),
                    lot_no=fg_lot_no,
                    work_order_no=wo.work_order_no,
                    reason_code='BRIDGE_PRODUCTION_REPORT',
                    reference_type='PRODUCTION_REPORT',
                    reference_no=report.report_no,
                    idempotency_key=fg_key,
                ),
            )
            ledger_ids.append(fg_detail.id)
            if fg_existed:
                reused_count += 1
            else:
                created_count += 1

        # Deduplicate ledger IDs while preserving order
        seen: set[int] = set()
        unique_ledger_ids: list[int] = []
        for lid in ledger_ids:
            if lid not in seen:
                seen.add(lid)
                unique_ledger_ids.append(lid)

        return BridgeSyncResult(
            source_type='PRODUCTION_REPORT',
            source_id=report.id,
            source_no=report.report_no,
            created_count=created_count,
            reused_count=reused_count,
            ledger_ids=unique_ledger_ids,
            backflush_backlog_count=backlog_count,
            message=f'报工单 {report.report_no} 已桥接：新增 {created_count} 条，复用 {reused_count} 条，挂账 {backlog_count} 条',
        )


kernel_bridge_service = KernelBridgeService()
