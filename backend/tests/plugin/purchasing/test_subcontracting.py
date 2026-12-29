from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from unittest.mock import patch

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


from backend.common.enums import PluginLevelType
from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.plugin.core import load_plugin_config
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
from backend.plugin.erp_kernel.schema.erp_kernel import BootstrapDiscreteDemoRequest, PostMovementRequest
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as ksvc
from backend.plugin.inventory.model.inventory import InventoryBalance, StockTransaction
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.purchasing.api.v1.erp.subcontract import router as sub_router
from backend.plugin.purchasing.enums import SubcontractOrderStatus
from backend.plugin.purchasing.model import (
    SubcontractIssue,
    SubcontractMaterialReq,
    SubcontractOrder,
    SubcontractReceipt,
    SubcontractReturnScrap,
)
from backend.plugin.purchasing.schema.subcontract import (
    CreateSubcontractOrder,
    SubcontractConsumptionInput,
    SubcontractIssueInput,
    SubcontractReceiveInput,
    SubcontractReqInput,
    SubcontractReturnInput,
    SubcontractScrapInput,
)
from backend.plugin.purchasing.service.subcontract_service import subcontract_service
from backend.plugin.sales.model.hu_shipping import HuShippingPolicy
from backend.plugin.supplier.enums import CompanyType, SupplierType
from backend.plugin.supplier.model.supplier import Supplier, SupplierCategory
from backend.plugin.trace.model.trace import MaterialLot
from backend.plugin.validator import validate_plugin_config
from backend.plugin.warehouse.enums import LocationType, WarehouseType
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
        HuShippingPolicy.__table__,
        SupplierCategory.__table__,
        Supplier.__table__,
        SubcontractOrder.__table__,
        SubcontractMaterialReq.__table__,
        SubcontractIssue.__table__,
        SubcontractReceipt.__table__,
        SubcontractReturnScrap.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def test_subcontract_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('purchasing')
    assert validate_plugin_config('purchasing', cfg) == PluginLevelType.extend
    assert cfg['api']['subcontract']['prefix'] == '/subcontract'
    routes = {(r.path, frozenset(r.methods or set())) for r in sub_router.routes}
    for expected in (
        ('/orders', frozenset({'GET'})),
        ('/orders', frozenset({'POST'})),
        ('/vendor-stock', frozenset({'GET'})),
        ('/orders/{order_id}/confirm', frozenset({'POST'})),
        ('/orders/{order_id}/issue', frozenset({'POST'})),
        ('/orders/{order_id}/receive', frozenset({'POST'})),
        ('/orders/{order_id}/return-material', frozenset({'POST'})),
        ('/orders/{order_id}/record-scrap', frozenset({'POST'})),
        ('/orders/{order_id}/close', frozenset({'POST'})),
    ):
        assert expected in routes
    for route in sub_router.routes:
        assert len(route.dependencies) == 3


def test_subcontract_full_closed_loop_with_erp_kernel() -> None:
    """Issue 105 @ 22 -> Receive 100 w/ fee 500 -> hold 5 blocks close -> Return 3 + Scrap 2 -> close -> 5001 == 0."""
    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def noop_sqm(*_args, **_kwargs):
        return None

    async def run() -> None:
        today = date.today()
        boot = await ksvc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=False))
        org_id = boot.org.id
        period_id = boot.period.id

        wh_raw = Warehouse(warehouse_code='WH-RAW', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
        wh_fg = Warehouse(warehouse_code='WH-FG', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
        unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
        mcat = MaterialCategory(category_code='M1', category_name='分类')
        scat = SupplierCategory(category_code='S1', category_name='外协厂')
        session.add_all([wh_raw, wh_fg, unit, mcat, scat])
        session.flush()

        a_raw = Area(area_code='A1', area_name='A1', warehouse_id=wh_raw.id)
        a_fg = Area(area_code='A1', area_name='A1', warehouse_id=wh_fg.id)
        session.add_all([a_raw, a_fg])
        session.flush()

        loc_raw = Location(
            location_code='L-RAW', location_name='LR', warehouse_id=wh_raw.id,
            area_id=a_raw.id, location_type=LocationType.BIN, storage_enabled=True,
        )
        loc_fg = Location(
            location_code='L-FG', location_name='LF', warehouse_id=wh_fg.id,
            area_id=a_fg.id, location_type=LocationType.BIN, storage_enabled=True,
        )
        rm = Material(
            material_code='RM-BLANK-01', material_name='壳体毛坯', material_type='RAW_MATERIAL',
            category_id=mcat.id, base_unit_id=unit.id, purchasable=True,
        )
        fg = Material(
            material_code='FG-ANOD-01', material_name='阳极氧化壳体', material_type='FINISHED_GOOD',
            category_id=mcat.id, base_unit_id=unit.id, producible=True,
        )
        sup = Supplier(
            supplier_code='SUP-SUB-01', supplier_name='华东阳极氧化厂', category_id=scat.id,
            supplier_type=SupplierType.MATERIAL, company_type=CompanyType.COMPANY,
        )
        session.add_all([loc_raw, loc_fg, rm, fg, sup])
        session.flush()

        # Seed 200 raw blanks in both legacy InventoryBalance and erp_kernel WH-RAW @ 22.00
        session.add(
            InventoryBalance(
                balance_key=f'{rm.id}:0:{wh_raw.id}:{loc_raw.id}',
                material_id=rm.id, lot_id=None, warehouse_id=wh_raw.id,
                location_id=loc_raw.id, quantity=Decimal('200'),
            )
        )
        session.flush()
        locs = {l.code: l for l in await ksvc.list_locations(db, org_id)}
        await ksvc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='101',
                material_code=rm.material_code, material_name=rm.material_name, valuation_class='RAW',
                from_location_id=locs['VIRT-SUPPLIER'].id, to_location_id=locs['WH-RAW'].id,
                quantity=Decimal('200'), unit_cost=Decimal('22.00'), idempotency_key='SUB-SEED-200',
            ),
        )

        # 1. Create & confirm subcontract order
        with patch('backend.plugin.quality.service.sqm_service.sqm_service.ensure_supplier_purchasable', side_effect=noop_sqm):
            order = await subcontract_service.create_order(
                db,
                CreateSubcontractOrder(
                    supplier_id=sup.id,
                    product_material_id=fg.id,
                    process_name='阳极氧化',
                    planned_quantity=Decimal('100'),
                    processing_unit_fee=Decimal('5.00'),
                    materials=[SubcontractReqInput(material_id=rm.id, required_quantity=Decimal('100'))],
                ),
            )
            assert order.status == SubcontractOrderStatus.DRAFT.value
            order = await subcontract_service.confirm_order(db, order.id)
        req_id = order.requirements[0].id

        # 2. Issue 105 blanks (5 extra) -> Dr 5001 2310 / Cr 1403 2310
        order = await subcontract_service.issue_material(
            db,
            order.id,
            SubcontractIssueInput(
                req_id=req_id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('105')
            ),
        )
        assert order.requirements[0].vendor_held_quantity == Decimal('105.000000')

        # 3. Receive 100 anodized shells w/ consume 100 + fee 500 -> FG unit cost MUST be (2200+500)/100 = 27.00!
        order = await subcontract_service.receive_goods(
            db,
            order.id,
            SubcontractReceiveInput(
                warehouse_id=wh_fg.id,
                location_id=loc_fg.id,
                good_quantity=Decimal('100'),
                consumptions=[SubcontractConsumptionInput(req_id=req_id, consumed_quantity=Decimal('100'))],
            ),
        )
        assert order.total_processing_fee == Decimal('500.000000')
        assert order.requirements[0].vendor_held_quantity == Decimal('5.000000')
        vendor_rows = await subcontract_service.list_vendor_stock(db, sup.id)
        assert len(vendor_rows) == 1 and vendor_rows[0].vendor_held_quantity == Decimal('5.000000')

        # Close MUST be blocked while vendor still holds 5 blanks
        with pytest.raises(errors.ConflictError, match='SUBCONTRACT_VENDOR_STOCK_NOT_ZERO'):
            await subcontract_service.close_order(db, order.id)

        # 4. Return 3 + approved scrap 2 -> vendor holds 0
        order = await subcontract_service.return_material(
            db,
            order.id,
            SubcontractReturnInput(
                req_id=req_id, warehouse_id=wh_raw.id, location_id=loc_raw.id,
                quantity=Decimal('3'), reason='余料回厂',
            ),
        )
        order = await subcontract_service.record_scrap(
            db,
            order.id,
            SubcontractScrapInput(req_id=req_id, quantity=Decimal('2'), reason='氧化挂具损耗报废'),
        )
        assert order.requirements[0].vendor_held_quantity == Decimal('0.000000')

        # 5. Close succeeds cleanly!
        closed = await subcontract_service.close_order(db, order.id)
        assert closed.status == SubcontractOrderStatus.COMPLETED.value

        # 6. Verify erp_kernel ledger & GL precision: 5001 == 0, FG == 27.00, TB & BS balanced!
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

        fg_bal = next(
            b
            for b in await ksvc.list_balances(db, org_id)
            if b.material_code == fg.material_code and b.location_kind == 'STORAGE'
        )
        assert fg_bal.quantity == Decimal('100.000000')
        assert fg_bal.unit_cost == Decimal('27.000000')

        tb = await ksvc.trial_balance(db, org_id, period_id)
        bs = await ksvc.balance_sheet(db, org_id, period_id)
        assert tb.balanced is True and tb.difference == Decimal('0')
        assert bs.balanced is True and bs.difference == Decimal('0')

    asyncio.run(run())
