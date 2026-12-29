from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine, event, func, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

@compiles(BigInteger, 'sqlite')
def _render_bigint_sqlite(type_, compiler, **kw):
    return 'INTEGER'


@compiles(LONGTEXT, 'sqlite')
def _render_longtext_sqlite(type_, compiler, **kw):
    return 'TEXT'


from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.plugin.erp_kernel.model import (
    KernelAccountRule,
    KernelBackflushLog,
    KernelBackflushProfile,
    KernelGlAccount,
    KernelLocation,
    KernelMovementType,
    KernelOrg,
    KernelPartnerInvoice,
    KernelPartnerInvoiceLine,
    KernelPaymentSettlement,
    KernelPeriod,
    KernelReconciliationLine,
    KernelReconciliationStatement,
    KernelSettlementAllocation,
    KernelStockWipBalance,
    KernelStockWipLedger,
    KernelUniversalJournal,
    KernelWorkOrderSettlement,
)
from backend.plugin.erp_kernel.schema.bridge import (
    BridgeProductionReportRequest,
    BridgeReceiptRequest,
    BridgeShipmentRequest,
)
from backend.plugin.erp_kernel.schema.erp_kernel import BootstrapDiscreteDemoRequest
from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync
from backend.plugin.erp_kernel.service.bridge_service import kernel_bridge_service
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as svc
from backend.plugin.inventory.model.inventory import InventoryBalance, StockMovement, StockMovementLine, StockTransaction
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.model.production import (
    MaterialIssue,
    MaterialIssueLine,
    MaterialReturn,
    MaterialReturnLine,
    ProductionReport,
    WorkOrder,
    WorkOrderMaterialRequirement,
)
from backend.plugin.purchasing.model.purchasing import PurchaseOrderLine, SupplierReceipt, SupplierReceiptLine
from backend.plugin.sales.model.sales import SalesOrderLine, Shipment, ShipmentLine
from backend.plugin.trace.enums import LotType
from backend.plugin.trace.model.trace import MaterialLot
from backend.plugin.warehouse.enums import WarehouseType
from backend.plugin.warehouse.model.area import Area
from backend.plugin.warehouse.model.location import Location
from backend.plugin.warehouse.model.warehouse import Warehouse


class _SyncAsAsyncSession:
    def __init__(self, session: Session) -> None:
        self._s = session

    async def scalar(self, stmt):
        return self._s.scalar(stmt)

    async def scalars(self, stmt):
        return self._s.scalars(stmt)

    async def execute(self, stmt):
        return self._s.execute(stmt)

    async def get(self, model, pk):
        return self._s.get(model, pk)

    def add(self, obj) -> None:
        self._s.add(obj)

    def add_all(self, objs) -> None:
        self._s.add_all(objs)

    async def flush(self) -> None:
        self._s.flush()


def _make_memory_db() -> Session:
    engine = create_engine('sqlite:///:memory:')

    @event.listens_for(engine, 'connect')
    def _fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute('PRAGMA foreign_keys=OFF')
        cursor.close()

    tables = [
        KernelOrg.__table__,
        KernelPeriod.__table__,
        KernelLocation.__table__,
        KernelMovementType.__table__,
        KernelStockWipLedger.__table__,
        KernelStockWipBalance.__table__,
        KernelGlAccount.__table__,
        KernelAccountRule.__table__,
        KernelUniversalJournal.__table__,
        KernelBackflushProfile.__table__,
        KernelBackflushLog.__table__,
        KernelWorkOrderSettlement.__table__,
        KernelReconciliationStatement.__table__,
        KernelReconciliationLine.__table__,
        KernelPartnerInvoice.__table__,
        KernelPartnerInvoiceLine.__table__,
        KernelPaymentSettlement.__table__,
        KernelSettlementAllocation.__table__,
        Warehouse.__table__,
        Area.__table__,
        Location.__table__,
        UnitOfMeasure.__table__,
        MaterialCategory.__table__,
        Material.__table__,
        MaterialLot.__table__,
        InventoryBalance.__table__,
        StockTransaction.__table__,
        StockMovement.__table__,
        StockMovementLine.__table__,
        PurchaseOrderLine.__table__,
        SupplierReceipt.__table__,
        SupplierReceiptLine.__table__,
        WorkOrder.__table__,
        WorkOrderMaterialRequirement.__table__,
        MaterialIssue.__table__,
        MaterialIssueLine.__table__,
        MaterialReturn.__table__,
        MaterialReturnLine.__table__,
        ProductionReport.__table__,
        SalesOrderLine.__table__,
        Shipment.__table__,
        ShipmentLine.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def test_auto_sync_same_transaction_closed_loop_zero_wip_and_period_lock() -> None:
    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        boot = await svc.bootstrap_discrete_demo(
            db, BootstrapDiscreteDemoRequest(seed_initial_stock=False)
        )
        org_id = boot.org.id
        period_id = boot.period.id

        # Seed master records matching warehouse codes
        wh_raw = Warehouse(warehouse_code='WH-RAW', warehouse_name='主原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
        wh_fg = Warehouse(warehouse_code='WH-FG', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
        unit = UnitOfMeasure(unit_code='KG', unit_name='千克')
        cat = MaterialCategory(category_code='MAT', category_name='物料')
        session.add_all([wh_raw, wh_fg, unit, cat])
        session.flush()

        rm = Material(
            material_code='RM-ALU-01', material_name='铝卷主材', material_type='RAW_MATERIAL',
            category_id=cat.id, base_unit_id=unit.id,
        )
        fg = Material(
            material_code='FG-SHELL-01', material_name='电池壳体', material_type='FINISHED_GOOD',
            category_id=cat.id, base_unit_id=unit.id, producible=True,
        )
        session.add_all([rm, fg])
        session.flush()

        lot_rm = MaterialLot(material_id=rm.id, lot_no='LOT-RM-01', lot_type=LotType.SUPPLIER, quantity=Decimal('200'))
        lot_fg = MaterialLot(material_id=fg.id, lot_no='LOT-FG-01', lot_type=LotType.FINISHED, quantity=Decimal('100'))
        session.add_all([lot_rm, lot_fg])
        session.flush()

        # 1. Purchase receipt: 200 kg @ 22.00 = 4,400.00 -> auto posts 101
        po_line = PurchaseOrderLine(
            purchase_order_id=1, line_no=1, material_id=rm.id, unit_id=unit.id,
            ordered_quantity=Decimal('200'), material_code_snapshot=rm.material_code,
            material_name_snapshot=rm.material_name, unit_code_snapshot='KG', unit_name_snapshot='千克',
            unit_price=Decimal('22.00'),
        )
        session.add(po_line)
        session.flush()
        receipt = SupplierReceipt(
            receipt_no='RCV-AUTO-001', purchase_order_id=1, supplier_id=1,
            supplier_code_snapshot='SUP-A', supplier_name_snapshot='华东铝业',
        )
        session.add(receipt)
        session.flush()
        rec_line = SupplierReceiptLine(
            supplier_receipt_id=receipt.id, purchase_order_line_id=po_line.id, line_no=1,
            material_id=rm.id, lot_id=lot_rm.id, warehouse_id=wh_raw.id, location_id=1,
            quantity=Decimal('200'), material_code_snapshot=rm.material_code,
            material_name_snapshot=rm.material_name, lot_no_snapshot='LOT-RM-01',
            warehouse_code_snapshot='WH-RAW', location_code_snapshot='A-01', stock_transaction_id=1,
        )
        session.add(rec_line)
        session.flush()
        await kernel_auto_sync.on_purchase_receipt(db, receipt, [rec_line], {po_line.id: po_line})

        # 2. Release WO -> creates WIP:WO-AUTO-001 automatically
        wo = WorkOrder(
            work_order_no='WO-AUTO-001', product_material_id=fg.id, bom_id=1, routing_id=1,
            planned_quantity=Decimal('100'), product_code_snapshot=fg.material_code,
            product_name_snapshot=fg.material_name, bom_code_snapshot='BOM-1', bom_version_snapshot='V1',
            routing_code_snapshot='RT-1', routing_version_snapshot='V1',
        )
        session.add(wo)
        session.flush()
        req = WorkOrderMaterialRequirement(
            work_order_id=wo.id, line_no=1, bom_item_id=1, material_id=rm.id, unit_id=unit.id,
            required_quantity=Decimal('100'), material_code_snapshot=rm.material_code,
            material_name_snapshot=rm.material_name,
        )
        session.add(req)
        session.flush()
        await kernel_auto_sync.on_work_order_released(db, wo)

        # 3. Issue 105 kg (5 kg over BOM) -> auto posts 261 (Dr 5001 2310 / Cr 1403 2310)
        issue = MaterialIssue(issue_no='ISS-AUTO-001', work_order_id=wo.id)
        session.add(issue)
        session.flush()
        iline = MaterialIssueLine(
            issue_id=issue.id, requirement_id=req.id, material_id=rm.id, lot_id=lot_rm.id,
            warehouse_id=wh_raw.id, location_id=1, quantity=Decimal('105'), stock_transaction_id=2,
        )
        session.add(iline)
        session.flush()
        await kernel_auto_sync.on_material_issue(db, wo, issue, [iline], {req.id: req})

        # 4. Report 100 pcs -> auto consumes 100 kg via 109 and receives 100 pcs FG via 101 @ 22.00
        report = ProductionReport(
            report_no='RPT-AUTO-001', work_order_id=wo.id, good_quantity=Decimal('100'),
            scrap_quantity=Decimal('0'), warehouse_id=wh_fg.id, location_id=2,
            lot_id=lot_fg.id, stock_transaction_id=3,
        )
        session.add(report)
        session.flush()
        await kernel_auto_sync.on_production_report(db, wo, report, lot_fg)

        # Verify WIP holds exact 5 kg AND 5001 holds exact 110.00!
        wip_rows = await svc.list_wip_summary(db, org_id)
        wo_wip = next(r for r in wip_rows if r.work_order_no == 'WO-AUTO-001')
        assert wo_wip.total_qty == Decimal('5.000000')
        dr_5001, cr_5001 = session.execute(
            select(
                func.coalesce(func.sum(KernelUniversalJournal.debit_amount), 0),
                func.coalesce(func.sum(KernelUniversalJournal.credit_amount), 0),
            ).where(
                KernelUniversalJournal.org_id == org_id,
                KernelUniversalJournal.account_code == '5001',
            )
        ).one()
        assert Decimal(str(dr_5001)) - Decimal(str(cr_5001)) == Decimal('110.000000')

        # 5. Return excess 5 kg -> auto posts 262 -> WIP == 0 AND 5001 == 0!
        ret_doc = MaterialReturn(return_no='RET-AUTO-001', work_order_id=wo.id)
        session.add(ret_doc)
        session.flush()
        rline = MaterialReturnLine(
            return_id=ret_doc.id, issue_line_id=iline.id, quantity=Decimal('5'), stock_transaction_id=4
        )
        session.add(rline)
        session.flush()
        await kernel_auto_sync.on_material_return(db, wo, ret_doc, [rline], {iline.id: iline}, {req.id: req})

        wip_rows2 = await svc.list_wip_summary(db, org_id)
        wo_wip2 = next(r for r in wip_rows2 if r.work_order_no == 'WO-AUTO-001')
        assert wo_wip2.total_qty == Decimal('0.000000')
        assert wo_wip2.can_settle is True
        dr_5001, cr_5001 = session.execute(
            select(
                func.coalesce(func.sum(KernelUniversalJournal.debit_amount), 0),
                func.coalesce(func.sum(KernelUniversalJournal.credit_amount), 0),
            ).where(
                KernelUniversalJournal.org_id == org_id,
                KernelUniversalJournal.account_code == '5001',
            )
        ).one()
        assert Decimal(str(dr_5001)) - Decimal(str(cr_5001)) == Decimal('0.000000')

        # 6. Sales shipment: 60 pcs -> auto posts 601 (COGS 6401 = 60 * 22 = 1320)
        so_line = SalesOrderLine(
            sales_order_id=1, line_no=1, material_id=fg.id, unit_id=unit.id,
            ordered_quantity=Decimal('60'), material_code_snapshot=fg.material_code,
            material_name_snapshot=fg.material_name, unit_code_snapshot='KG', unit_price=Decimal('35.00'),
        )
        session.add(so_line)
        session.flush()
        shipment = Shipment(
            shipment_no='SHP-AUTO-001', sales_order_id=1, customer_id=1,
            customer_code_snapshot='CUS-A', customer_name_snapshot='测试客户',
        )
        session.add(shipment)
        session.flush()
        sline = ShipmentLine(
            shipment_id=shipment.id, sales_order_line_id=so_line.id, line_no=1, material_id=fg.id,
            warehouse_id=wh_fg.id, location_id=2, quantity=Decimal('60'), stock_transaction_id=5,
            lot_id=lot_fg.id, lot_no_snapshot='LOT-FG-01',
        )
        session.add(sline)
        session.flush()
        await kernel_auto_sync.on_sales_shipment(db, shipment, [sline], {so_line.id: so_line})

        # Verify COGS, trial balance, and balance sheet are ALL strictly balanced!
        inc = await svc.income_statement(db, org_id, period_id)
        assert inc.cost_of_goods_sold == Decimal('1320.000000')
        tb = await svc.trial_balance(db, org_id, period_id)
        assert tb.balanced is True and tb.difference == Decimal('0')
        bs = await svc.balance_sheet(db, org_id, period_id)
        assert bs.balanced is True and bs.difference == Decimal('0')

        # 7. Calling manual bridge afterward MUST create 0 duplicates!
        b_pr = await kernel_bridge_service.sync_purchase_receipt(
            db, BridgeReceiptRequest(org_id=org_id, receipt_id=receipt.id)
        )
        b_shp = await kernel_bridge_service.sync_sales_shipment(
            db, BridgeShipmentRequest(org_id=org_id, shipment_id=shipment.id)
        )
        b_rpt = await kernel_bridge_service.sync_production_report(
            db, BridgeProductionReportRequest(org_id=org_id, report_id=report.id)
        )
        assert b_pr.created_count == 0 and b_pr.reused_count == 1
        assert b_shp.created_count == 0 and b_shp.reused_count == 1
        assert b_rpt.created_count == 0

        # 8. Opening balance alignment is idempotent
        ob = InventoryBalance(
            balance_key='OB-1', material_id=rm.id, lot_id=lot_rm.id,
            warehouse_id=wh_raw.id, location_id=1, quantity=Decimal('10'),
        )
        session.add(ob)
        session.flush()
        o1 = await kernel_auto_sync.sync_opening_balances(db, org_id, Decimal('20'))
        o2 = await kernel_auto_sync.sync_opening_balances(db, org_id, Decimal('20'))
        assert o1.created_count == 1 and o2.created_count == 0 and o2.reused_count == 1

        # 9. Closed period hard-blocks legacy receipt auto-sync!
        await svc.close_period(db, period_id, carry_forward_pnl=True)
        receipt2 = SupplierReceipt(
            receipt_no='RCV-AUTO-002', purchase_order_id=1, supplier_id=1,
            supplier_code_snapshot='SUP-A', supplier_name_snapshot='华东铝业',
        )
        session.add(receipt2)
        session.flush()
        rec_line2 = SupplierReceiptLine(
            supplier_receipt_id=receipt2.id, purchase_order_line_id=po_line.id, line_no=1,
            material_id=rm.id, lot_id=lot_rm.id, warehouse_id=wh_raw.id, location_id=1,
            quantity=Decimal('10'), material_code_snapshot=rm.material_code,
            material_name_snapshot=rm.material_name, lot_no_snapshot='LOT-RM-01',
            warehouse_code_snapshot='WH-RAW', location_code_snapshot='A-01', stock_transaction_id=6,
        )
        session.add(rec_line2)
        session.flush()
        with pytest.raises(errors.ConflictError, match='FINANCE_PERIOD_CLOSED'):
            await kernel_auto_sync.on_purchase_receipt(db, receipt2, [rec_line2], {po_line.id: po_line})

    asyncio.run(run())
