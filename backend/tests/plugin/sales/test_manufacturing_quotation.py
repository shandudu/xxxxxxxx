from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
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


from backend.common.enums import PluginLevelType
from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.core import load_plugin_config
from backend.plugin.costing.model.costing import CostPeriod, WorkOrderCost
from backend.plugin.customer.enums import CustomerType
from backend.plugin.customer.model import Customer, CustomerCategory
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.model.production import WorkOrder
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.sales.api.v1.erp.quotation import router as quote_router
from backend.plugin.sales.model import (
    ManufacturingQuotation,
    ManufacturingQuotationTier,
    SalesOrder,
    SalesOrderLine,
    Shipment,
)
from backend.plugin.sales.schema.quotation import (
    ApproveQuotationInput,
    ConvertQuotationToSoInput,
    CreateManufacturingQuotationInput,
    QuotationTierInput,
)
from backend.plugin.sales.service.quotation_service import (
    ManufacturingQuotationService,
    manufacturing_quotation_service,
)
from backend.plugin.validator import validate_plugin_config
from backend.utils.timezone import timezone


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

    async def flush(self) -> None:
        self._s.flush()


@pytest.fixture()
def session() -> Session:
    engine = create_engine('sqlite:///:memory:', future=True)

    @event.listens_for(engine, 'connect')
    def _fk(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA foreign_keys=OFF')
        cursor.close()

    tables = [
        UnitOfMeasure.__table__,
        MaterialCategory.__table__,
        Material.__table__,
        CustomerCategory.__table__,
        Customer.__table__,
        Operation.__table__,
        WorkCenter.__table__,
        Bom.__table__,
        BomItem.__table__,
        Routing.__table__,
        RoutingOperation.__table__,
        WorkOrder.__table__,
        CostPeriod.__table__,
        WorkOrderCost.__table__,
        SalesOrder.__table__,
        SalesOrderLine.__table__,
        Shipment.__table__,
        ManufacturingQuotation.__table__,
        ManufacturingQuotationTier.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with factory() as sess:
        yield sess
    engine.dispose()


def test_quotation_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('sales')
    assert validate_plugin_config('sales', cfg) == PluginLevelType.extend
    assert cfg['api']['quotation']['prefix'] == '/quotation'
    paths = {r.path for r in quote_router.routes}
    assert '/{quote_id}/approve' in paths
    assert '/{quote_id}/convert-so' in paths
    assert '/{quote_id}/margin-lookback' in paths


def test_manufacturing_quotation_versions_sod_tier_so_and_margin_lookback(session: Session) -> None:
    db = _SyncAsAsyncSession(session)
    now = timezone.now()

    unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
    mcat = MaterialCategory(category_code='FG', category_name='成品')
    ccat = CustomerCategory(category_code='VIP', category_name='大客户')
    op = Operation(operation_code='OP-CNC', operation_name='CNC加工')
    wc = WorkCenter(work_center_code='WC-CNC', work_center_name='CNC中心')
    session.add_all([unit, mcat, ccat, op, wc])
    session.flush()

    rm = Material(material_code='RM-AL', material_name='铝锭', material_type='RAW_MATERIAL', category_id=mcat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
    fg = Material(material_code='FG-SHELL', material_name='精密壳体', material_type='FINISHED_PRODUCT', category_id=mcat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True)
    cust = Customer(customer_code='CUST-01', customer_name='新能源汽车客户', customer_type=CustomerType.ENTERPRISE, category_id=ccat.id)
    session.add_all([rm, fg, cust])
    session.flush()

    bom = Bom(bom_code='BOM-SH', product_material_id=fg.id, bom_version='V1.0', base_quantity=Decimal('1'), status=BomStatus.ACTIVE)
    rt = Routing(routing_code='RT-SH', routing_name='壳体工艺', product_material_id=fg.id, routing_version='V1.0', status=RoutingStatus.ACTIVE)
    session.add_all([bom, rt])
    session.flush()
    session.add(BomItem(bom_id=bom.id, line_no=10, component_material_id=rm.id, unit_id=unit.id, quantity=Decimal('1')))
    session.add(RoutingOperation(routing_id=rt.id, sequence_no=10, operation_id=op.id, work_center_id=wc.id, operation_name_snapshot='CNC加工'))

    # Seed actual WorkOrderCost = 35.00/unit (vs estimated 30.00/unit -> cost overrun +5/unit!)
    wo = WorkOrder(
        work_order_no='WO-SH-01', product_material_id=fg.id, bom_id=bom.id, routing_id=rt.id,
        planned_quantity=Decimal('500'), product_code_snapshot='FG-SHELL', product_name_snapshot='精密壳体',
        bom_code_snapshot='BOM-SH', bom_version_snapshot='V1.0', routing_code_snapshot='RT-SH', routing_version_snapshot='V1.0',
    )
    cp = CostPeriod(period_code='2026-12', start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))
    session.add_all([wo, cp])
    session.flush()
    session.add(
        WorkOrderCost(
            period_id=cp.id, work_order_id=wo.id, work_order_no_snapshot='WO-SH-01',
            product_material_id=fg.id, product_code_snapshot='FG-SHELL', product_name_snapshot='精密壳体',
            good_quantity=Decimal('500'), total_cost=Decimal('17500'), unit_cost=Decimal('35.000000'),
        )
    )
    session.flush()

    async def run() -> None:
        # Create v1 then revise to v2 in same group (v1 auto-superseded)
        with patch.object(ManufacturingQuotationService, '_operator_id', return_value=1):
            q1 = await manufacturing_quotation_service.create_quotation(
                db,
                CreateManufacturingQuotationInput(
                    quote_group_code='MQ-SHELL-01',
                    customer_id=cust.id,
                    product_material_id=fg.id,
                    valid_until=now + timedelta(days=30),
                    bom_id=bom.id,
                    routing_id=rt.id,
                    material_unit_cost=Decimal('18'),
                    labor_unit_cost=Decimal('5'),
                    overhead_unit_cost=Decimal('4'),
                    subcontract_unit_cost=Decimal('2'),
                    tooling_amortized_unit_cost=Decimal('1'),
                    target_margin_rate=Decimal('0.25'),  # est_cost=30 -> base price=40
                    tiers=[
                        QuotationTierInput(min_quantity=Decimal('100'), max_quantity=Decimal('499'), quoted_unit_price=Decimal('42')),
                        QuotationTierInput(min_quantity=Decimal('500'), quoted_unit_price=Decimal('40')),
                    ],
                ),
            )
            q2 = await manufacturing_quotation_service.create_quotation(
                db,
                CreateManufacturingQuotationInput(
                    quote_group_code='MQ-SHELL-01',
                    customer_id=cust.id,
                    product_material_id=fg.id,
                    valid_until=now + timedelta(days=30),
                    bom_id=bom.id,
                    routing_id=rt.id,
                    material_unit_cost=Decimal('18'),
                    labor_unit_cost=Decimal('5'),
                    overhead_unit_cost=Decimal('4'),
                    subcontract_unit_cost=Decimal('2'),
                    tooling_amortized_unit_cost=Decimal('1'),
                    tiers=[
                        QuotationTierInput(min_quantity=Decimal('100'), max_quantity=Decimal('499'), quoted_unit_price=Decimal('42')),
                        QuotationTierInput(min_quantity=Decimal('500'), quoted_unit_price=Decimal('40')),
                    ],
                ),
            )
            assert q2.version_no == 2
            assert q2.estimated_total_unit_cost == Decimal('30.000000')
            assert q2.bom_routing_snapshot['bom_version'] == 'V1.0'
            assert session.get(ManufacturingQuotation, q1.id).status == 'SUPERSEDED'

            q2 = await manufacturing_quotation_service.submit_quotation(db, q2.id)
            # SoD: submitter cannot approve own quote
            with pytest.raises(errors.ConflictError) as exc_sod:
                await manufacturing_quotation_service.approve_quotation(db, q2.id, ApproveQuotationInput(approved=True))
            assert 'QUOTATION_APPROVAL_SOD_VIOLATION' in str(exc_sod.value.msg)

        # Approver approves
        with patch.object(ManufacturingQuotationService, '_operator_id', return_value=2):
            q2 = await manufacturing_quotation_service.approve_quotation(db, q2.id, ApproveQuotationInput(approved=True, notes='OK'))
            assert q2.status == 'APPROVED'

        # Convert 500 units -> hits Tier 2 price 40.00!
        converted = await manufacturing_quotation_service.convert_to_sales_order(
            db, q2.id, ConvertQuotationToSoInput(order_quantity=Decimal('500'))
        )
        assert converted.status == 'CONVERTED'
        assert converted.sales_order_id is not None
        assert converted.converted_unit_price == Decimal('40.000000')

        # Duplicate conversion blocked
        with pytest.raises(errors.ConflictError):
            await manufacturing_quotation_service.convert_to_sales_order(
                db, q2.id, ConvertQuotationToSoInput(order_quantity=Decimal('500'))
            )

        # Margin lookback: Revenue = 20000, Est Cost = 15000 (25%), Actual Cost = 17500 (12.5%), Var = +2500 / -12.50 pp!
        lb = await manufacturing_quotation_service.margin_lookback(db, q2.id, actual_work_order_id=wo.id)
        assert lb.actual_cost_source == 'WORK_ORDER_COST'
        assert lb.estimated_revenue == Decimal('20000.000000')
        assert lb.estimated_total_cost == Decimal('15000.000000')
        assert lb.actual_total_cost == Decimal('17500.000000')
        assert lb.cost_variance == Decimal('2500.000000')
        assert lb.estimated_margin_rate == Decimal('0.2500')
        assert lb.actual_margin_rate == Decimal('0.1250')
        assert lb.margin_rate_variance_pct == Decimal('-12.50')

    asyncio.run(run())
