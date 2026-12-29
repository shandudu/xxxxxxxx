from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker


@compiles(BigInteger, 'sqlite')
def _render_bigint_sqlite(type_, compiler, **kw):
    return 'INTEGER'


@compiles(LONGTEXT, 'sqlite')
def _render_longtext_sqlite(type_, compiler, **kw):
    return 'TEXT'


from backend.plugin.erp_kernel.model import (
    KernelAccountRule,
    KernelBackflushLog,
    KernelBackflushProfile,
    KernelGlAccount,
    KernelLocation,
    KernelMovementType,
    KernelOrg,
    KernelPeriod,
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
from backend.plugin.erp_kernel.service.bridge_service import kernel_bridge_service as bridge_svc
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as svc
from backend.plugin.production.model.production import (
    MaterialIssue,
    MaterialIssueLine,
    MaterialReturn,
    MaterialReturnLine,
    ProductionReport,
    WorkOrder,
    WorkOrderMaterialRequirement,
)
from backend.plugin.purchasing.model.purchasing import (
    PurchaseOrderLine,
    SupplierReceipt,
    SupplierReceiptLine,
)
from backend.plugin.sales.model.sales import SalesOrderLine, Shipment, ShipmentLine
from backend.plugin.trace.enums import LotType
from backend.plugin.trace.model.trace import MaterialLot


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


def _make_bridge_db() -> Session:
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
        PurchaseOrderLine.__table__,
        SupplierReceipt.__table__,
        SupplierReceiptLine.__table__,
        SalesOrderLine.__table__,
        Shipment.__table__,
        ShipmentLine.__table__,
        WorkOrder.__table__,
        WorkOrderMaterialRequirement.__table__,
        MaterialIssue.__table__,
        MaterialIssueLine.__table__,
        MaterialReturn.__table__,
        MaterialReturnLine.__table__,
        ProductionReport.__table__,
        MaterialLot.__table__,
    ]
    for tbl in tables:
        tbl.create(bind=engine)
    return sessionmaker(bind=engine)()


def test_bridge_receipt_production_shipment_idempotent_and_balanced() -> None:
    session = _make_bridge_db()
    db = _SyncAsAsyncSession(session)
    today = date.today()

    async def scenario():
        boot = await svc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=False))
        org_id = boot.org.id

        # 1. Seed legacy PurchaseOrderLine + SupplierReceipt + SupplierReceiptLine (with 180-char name)
        long_name = '硅钢卷' * 60  # 180 chars (legacy column allows 200)
        po_line = PurchaseOrderLine(
            purchase_order_id=10,
            line_no=1,
            material_id=101,
            unit_id=1,
            ordered_quantity=Decimal('100'),
            material_code_snapshot='RM-LEG-01',
            material_name_snapshot=long_name,
            unit_code_snapshot='KG',
            unit_name_snapshot='千克',
            unit_price=Decimal('15.50'),
        )
        session.add(po_line)
        session.flush()

        receipt = SupplierReceipt(
            receipt_no='REC-LEG-001',
            purchase_order_id=10,
            supplier_id=1,
            supplier_code_snapshot='SUP-LEG',
            supplier_name_snapshot='测试供应商',
        )
        session.add(receipt)
        session.flush()

        rec_line = SupplierReceiptLine(
            supplier_receipt_id=receipt.id,
            purchase_order_line_id=po_line.id,
            line_no=1,
            material_id=101,
            warehouse_id=1,
            location_id=1,
            quantity=Decimal('100'),
            material_code_snapshot='RM-LEG-01',
            material_name_snapshot=long_name,
            warehouse_code_snapshot='WH-RAW',
            location_code_snapshot='A-01',
            stock_transaction_id=9001,
            lot_no_snapshot='LOT-SS-01',
        )
        session.add(rec_line)
        session.flush()

        r1 = await bridge_svc.sync_purchase_receipt(
            db, BridgeReceiptRequest(org_id=org_id, receipt_id=receipt.id, business_date=today)
        )
        assert r1.created_count == 1
        assert r1.reused_count == 0
        r2 = await bridge_svc.sync_purchase_receipt(
            db, BridgeReceiptRequest(org_id=org_id, receipt_id=receipt.id, business_date=today)
        )
        assert r2.created_count == 0
        assert r2.reused_count == 1
        assert r2.ledger_ids == r1.ledger_ids

        # 2. Seed legacy WorkOrder + MaterialIssue + ProductionReport (no backflush profile for FG-LEG-01)
        lot = MaterialLot(
            material_id=101,
            lot_no='LOT-SS-01',
            lot_type=next(iter(LotType)),
            quantity=Decimal('100'),
        )
        session.add(lot)
        session.flush()

        wo = WorkOrder(
            work_order_no='WO-LEG-001',
            product_material_id=201,
            bom_id=1,
            routing_id=1,
            planned_quantity=Decimal('10'),
            product_code_snapshot='FG-LEG-01',
            product_name_snapshot='铁芯成品',
            bom_code_snapshot='BOM-1',
            bom_version_snapshot='V1',
            routing_code_snapshot='RT-1',
            routing_version_snapshot='V1',
        )
        session.add(wo)
        session.flush()

        req = WorkOrderMaterialRequirement(
            work_order_id=wo.id,
            line_no=1,
            bom_item_id=1,
            material_id=101,
            unit_id=1,
            required_quantity=Decimal('40'),
            material_code_snapshot='RM-LEG-01',
            material_name_snapshot='硅钢卷',
        )
        session.add(req)
        session.flush()

        issue = MaterialIssue(issue_no='ISS-LEG-001', work_order_id=wo.id)
        session.add(issue)
        session.flush()

        issue_line = MaterialIssueLine(
            issue_id=issue.id,
            requirement_id=req.id,
            material_id=101,
            warehouse_id=1,
            location_id=1,
            quantity=Decimal('40'),
            stock_transaction_id=9002,
            lot_id=lot.id,
        )
        session.add(issue_line)
        session.flush()

        # Add a MaterialReturn (262) of 5 kg
        mat_ret = MaterialReturn(return_no='RET-LEG-001', work_order_id=wo.id)
        session.add(mat_ret)
        session.flush()
        mat_ret_line = MaterialReturnLine(
            return_id=mat_ret.id,
            issue_line_id=issue_line.id,
            quantity=Decimal('5'),
            stock_transaction_id=9005,
        )
        session.add(mat_ret_line)
        session.flush()

        # FG lot on ProductionReport propagates to bridged ShipmentLine with lot_no_snapshot
        fg_lot = MaterialLot(
            material_id=201,
            lot_no='LOT-FG-01',
            lot_type=next(iter(LotType)),
            quantity=Decimal('10'),
        )
        session.add(fg_lot)
        session.flush()

        report = ProductionReport(
            report_no='RPT-LEG-001',
            work_order_id=wo.id,
            good_quantity=Decimal('10'),
            scrap_quantity=Decimal('0'),
            warehouse_id=2,
            location_id=2,
            stock_transaction_id=9003,
            lot_id=fg_lot.id,
        )
        session.add(report)
        session.flush()

        p1 = await bridge_svc.sync_production_report(
            db,
            BridgeProductionReportRequest(
                org_id=org_id,
                report_id=report.id,
                business_date=today,
                fg_unit_cost=Decimal('62.00'),
            ),
        )
        assert p1.created_count == 3  # 261 issue + 262 return + 101 FG receipt
        assert p1.reused_count == 0

        p2 = await bridge_svc.sync_production_report(
            db,
            BridgeProductionReportRequest(
                org_id=org_id,
                report_id=report.id,
                business_date=today,
                fg_unit_cost=Decimal('62.00'),
            ),
        )
        assert p2.created_count == 0
        assert p2.reused_count == 3
        assert p2.ledger_ids == p1.ledger_ids

        # Adding a backflush profile after bridging must NOT create a duplicate 101 FG receipt on retry
        session.add(
            KernelBackflushProfile(
                org_id=org_id,
                product_code='FG-LEG-01',
                product_name='铁芯成品',
                component_code='CMP-EXTRA',
                component_name='辅料',
                issue_mode='BACKFLUSH_COMPLETE',
                qty_per_unit=Decimal('1'),
                valuation_class='RAW',
                standard_unit_cost=Decimal('1'),
                line_side_location_id=session.query(KernelLocation).filter_by(org_id=org_id, code='LS-STAMP-01').one().id,
            )
        )
        session.flush()
        p3 = await bridge_svc.sync_production_report(
            db,
            BridgeProductionReportRequest(
                org_id=org_id,
                report_id=report.id,
                business_date=today,
                fg_unit_cost=Decimal('62.00'),
            ),
        )
        fg_101_count = (
            session.query(KernelStockWipLedger)
            .filter_by(org_id=org_id, movement_type_code='101', material_code='FG-LEG-01')
            .count()
        )
        assert fg_101_count == 1

        # 3. Seed legacy SalesOrderLine + Shipment + ShipmentLine
        so_line = SalesOrderLine(
            sales_order_id=20,
            line_no=1,
            material_id=201,
            unit_id=1,
            ordered_quantity=Decimal('5'),
            material_code_snapshot='FG-LEG-01',
            material_name_snapshot='铁芯成品',
            unit_code_snapshot='PCS',
        )
        session.add(so_line)
        session.flush()

        shipment = Shipment(
            shipment_no='SHP-LEG-001',
            sales_order_id=20,
            customer_id=1,
            customer_code_snapshot='CUS-LEG',
            customer_name_snapshot='测试客户',
        )
        session.add(shipment)
        session.flush()

        shp_line = ShipmentLine(
            shipment_id=shipment.id,
            sales_order_line_id=so_line.id,
            line_no=1,
            material_id=201,
            warehouse_id=2,
            location_id=2,
            quantity=Decimal('5'),
            stock_transaction_id=9004,
            lot_id=fg_lot.id,
            lot_no_snapshot='LOT-FG-01',
        )
        session.add(shp_line)
        session.flush()

        s1 = await bridge_svc.sync_sales_shipment(
            db, BridgeShipmentRequest(org_id=org_id, shipment_id=shipment.id, business_date=today)
        )
        assert s1.created_count == 1
        assert s1.reused_count == 0

        s2 = await bridge_svc.sync_sales_shipment(
            db, BridgeShipmentRequest(org_id=org_id, shipment_id=shipment.id, business_date=today)
        )
        assert s2.created_count == 0
        assert s2.reused_count == 1

        # 4. Verify Mini-ACDOCA trial balance is strictly balanced
        tb = await svc.trial_balance(db, org_id)
        assert tb.balanced is True
        assert tb.difference == Decimal('0.000000')
        assert tb.total_debit > 0

    try:
        asyncio.run(scenario())
    finally:
        session.close()
