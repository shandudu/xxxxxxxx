"""Offline tests covering Wave 1 P2/RBAC/planning/SPC/mold/performance/subcontracting/RFQ hardening."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session


@compiles(BigInteger, 'sqlite')
def _render_bigint_sqlite(type_, compiler, **kw):
    return 'INTEGER'


@compiles(LONGTEXT, 'sqlite')
def _render_longtext_sqlite(type_, compiler, **kw):
    return 'TEXT'


from backend.common.exception import errors
from backend.plugin.config.api.v1.sys.config import router as config_router
from backend.plugin.equipment.enums import MoldCostType
from backend.plugin.equipment.model import MoldAsset, MoldCostLedger
from backend.plugin.equipment.service.mold_service import mold_service
from backend.plugin.inventory.enums import LotHoldReason, LotHoldStatus
from backend.plugin.inventory.model.inventory import InventoryBalance
from backend.plugin.inventory.model.shelf_life import LotQualityHold
from backend.plugin.inventory.service.replenishment_service import replenishment_service
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.performance.service.performance_service import PerformanceService
from backend.plugin.planning.model import MrpRun
from backend.plugin.planning.service.planning_service import _MrpCalculator
from backend.plugin.production.enums import (
    FeedingShortagePolicy,
    FeedingSourceMode,
    StationFeedingStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    FeedingTransaction,
    StationMaterialFeeding,
    WorkOrder,
    WorkstationFeederSlot,
)
from backend.plugin.production.schema.feeding import OverrideFeedingShortageInput
from backend.plugin.production.service.feeding_service import FeedingService, feeding_service
from backend.plugin.purchasing.enums import PurchaseOrderStatus, RfqStatus, SubcontractOrderStatus
from backend.plugin.purchasing.model import PurchaseOrder, PurchaseOrderLine
from backend.plugin.purchasing.model.rfq import PurchaseRfq, PurchaseRfqLine, SupplierQuotation, SupplierQuotationLine
from backend.plugin.purchasing.model.subcontract import (
    SubcontractIssue,
    SubcontractMaterialReq,
    SubcontractOrder,
)
from backend.plugin.purchasing.schema.rfq import CreateQuotationInput, CreateQuotationLineInput
from backend.plugin.purchasing.schema.subcontract import SubcontractReturnInput, SubcontractScrapInput
from backend.plugin.purchasing.service.rfq_service import rfq_service
from backend.plugin.purchasing.service.subcontract_service import subcontract_service
from backend.plugin.quality.service.spc_service import SpcService
from backend.plugin.sales.model.sales import SalesOrder, SalesOrderLine
from backend.plugin.sales.service.promise_service import promise_service
from backend.plugin.supplier.enums import CompanyType, SupplierType
from backend.plugin.supplier.model import Supplier
from backend.plugin.trace.enums import LotStatus, LotType, QualityStatus
from backend.plugin.trace.model.trace import MaterialLot
from backend.plugin.warehouse.enums import LocationType, WarehouseType
from backend.plugin.warehouse.model.area import Area
from backend.plugin.warehouse.model.location import Location
from backend.plugin.warehouse.model.warehouse import Warehouse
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

    def add_all(self, objs) -> None:
        self._s.add_all(objs)

    async def flush(self) -> None:
        self._s.flush()

    async def refresh(self, obj) -> None:
        self._s.refresh(obj)


def _sqlite_session(*tables) -> Session:
    engine = create_engine('sqlite:///:memory:')

    @event.listens_for(engine, 'connect')
    def _fk_off(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute('PRAGMA foreign_keys=OFF')
        cur.close()

    for t in tables:
        t.create(engine, checkfirst=True)
    return Session(engine)


def test_config_bulk_update_permission_typo_fixed() -> None:
    put_route = next(r for r in config_router.routes if 'PUT' in getattr(r, 'methods', set()) and r.path == '')
    perm_strings = []
    for dep in put_route.dependencies:
        call = dep.dependency
        if hasattr(call, 'value'):
            perm_strings.append(call.value)
    assert 'sys:config:edit' in perm_strings
    assert 'sys.config.edits' not in perm_strings


def test_feeding_override_shortage_sod_and_audit() -> None:
    async def _run() -> None:
        sess = _sqlite_session(WorkstationFeederSlot.__table__, StationMaterialFeeding.__table__, FeedingTransaction.__table__)
        db = _SyncAsAsyncSession(sess)
        slot = WorkstationFeederSlot(
            workstation_id=1,
            slot_code='S-01',
            slot_name='槽位1',
            shortage_policy=FeedingShortagePolicy.STRICT,
        )
        sess.add(slot)
        sess.flush()
        feeding = StationMaterialFeeding(
            feeding_no='FD-TEST-1',
            workstation_id=1,
            feeder_slot_id=slot.id,
            work_order_id=1,
            work_order_operation_id=1,
            requirement_id=1,
            material_id=1,
            source_mode=FeedingSourceMode.LINE_SIDE_STOCK,
            loaded_quantity=Decimal('10'),
            remaining_quantity=Decimal('10'),
            fifo_seq=1,
            status=StationFeedingStatus.ACTIVE,
            loaded_at=timezone.now(),
            loaded_by=101,
        )
        sess.add(feeding)
        sess.flush()

        with patch.object(FeedingService, '_operator_id', return_value=101):
            with pytest.raises(errors.ConflictError, match='FEEDING_OVERRIDE_SOD_VIOLATION'):
                await feeding_service.override_shortage(
                    db, feeding.id, OverrideFeedingShortageInput(temporary_policy=FeedingShortagePolicy.BACKLOG, reason_code='LINE_OK')
                )

        with patch.object(FeedingService, '_operator_id', return_value=202), patch.object(
            FeedingService, '_feeding_detail', new=AsyncMock(return_value=SimpleNamespace(id=feeding.id))
        ):
            await feeding_service.override_shortage(
                db, feeding.id, OverrideFeedingShortageInput(temporary_policy=FeedingShortagePolicy.BACKLOG, reason_code='URGENT_RUN')
            )
        assert slot.shortage_policy == FeedingShortagePolicy.BACKLOG
        txs = sess.query(FeedingTransaction).all()
        assert len(txs) == 1
        assert txs[0].reason_code == 'OVERRIDE:URGENT_RUN'
        assert txs[0].operator_id == 202
        sess.close()

    asyncio.run(_run())


def test_mrp_promise_replenishment_exclude_unusable_lots_and_draft_supply() -> None:
    async def _run() -> None:
        now = timezone.now()
        sess = _sqlite_session(
            UnitOfMeasure.__table__,
            MaterialCategory.__table__,
            Material.__table__,
            Warehouse.__table__,
            Area.__table__,
            Location.__table__,
            MaterialLot.__table__,
            LotQualityHold.__table__,
            InventoryBalance.__table__,
            PurchaseOrder.__table__,
            PurchaseOrderLine.__table__,
            SalesOrder.__table__,
            SalesOrderLine.__table__,
            WorkOrder.__table__,
            MrpRun.__table__,
        )
        db = _SyncAsAsyncSession(sess)
        u = UnitOfMeasure(unit_code='EA', unit_name='件')
        cat = MaterialCategory(category_code='CAT', category_name='类别')
        wh = Warehouse(warehouse_code='WH', warehouse_name='仓', warehouse_type=WarehouseType.RAW_MATERIAL)
        sess.add_all([u, cat, wh])
        sess.flush()
        area = Area(warehouse_id=wh.id, area_code='A1', area_name='区')
        mat = Material(material_code='M-1', material_name='物料', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', batch_control=True)
        sess.add_all([area, mat])
        sess.flush()
        loc = Location(warehouse_id=wh.id, area_id=area.id, location_code='L1', location_name='位', location_type=LocationType.BIN, storage_enabled=True)
        sess.add(loc)
        sess.flush()

        lot_ok = MaterialLot(lot_no='LOT-OK', material_id=mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=30))
        lot_hold = MaterialLot(lot_no='LOT-HOLD', material_id=mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.HOLD, expiry_date=now + timedelta(days=30))
        lot_exp = MaterialLot(lot_no='LOT-EXP', material_id=mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now - timedelta(days=1))
        lot_qhold = MaterialLot(lot_no='LOT-QHOLD', material_id=mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=30))
        sess.add_all([lot_ok, lot_hold, lot_exp, lot_qhold])
        sess.flush()

        sess.add(
            LotQualityHold(
                hold_no='QH-1',
                lot_id=lot_qhold.id,
                reason=LotHoldReason.MANUAL,
                held_at=now,
                status=LotHoldStatus.OPEN,
            )
        )
        for idx, (lt, qty) in enumerate([(lot_ok, Decimal('10')), (lot_hold, Decimal('20')), (lot_exp, Decimal('30')), (lot_qhold, Decimal('40'))], start=1):
            sess.add(InventoryBalance(balance_key=f'K-{idx}', warehouse_id=wh.id, location_id=loc.id, material_id=mat.id, lot_id=lt.id, quantity=qty, reserved_quantity=Decimal('0')))

        po_draft = PurchaseOrder(purchase_order_no='PO-D', supplier_id=1, supplier_code_snapshot='S1', supplier_name_snapshot='供1', status=PurchaseOrderStatus.DRAFT)
        po_conf = PurchaseOrder(purchase_order_no='PO-C', supplier_id=1, supplier_code_snapshot='S1', supplier_name_snapshot='供1', status=PurchaseOrderStatus.CONFIRMED)
        sess.add_all([po_draft, po_conf])
        sess.flush()
        sess.add_all([
            PurchaseOrderLine(purchase_order_id=po_draft.id, line_no=1, material_id=mat.id, unit_id=u.id, ordered_quantity=Decimal('100'), received_quantity=Decimal('0'), material_code_snapshot='M-1', material_name_snapshot='物料', unit_code_snapshot='EA', unit_name_snapshot='件'),
            PurchaseOrderLine(purchase_order_id=po_conf.id, line_no=1, material_id=mat.id, unit_id=u.id, ordered_quantity=Decimal('15'), received_quantity=Decimal('5'), material_code_snapshot='M-1', material_name_snapshot='物料', unit_code_snapshot='EA', unit_name_snapshot='件'),
        ])
        sess.add_all([
            WorkOrder(work_order_no='WO-D', product_material_id=mat.id, bom_id=1, routing_id=1, product_code_snapshot='M-1', product_name_snapshot='物料', bom_code_snapshot='B', bom_version_snapshot='1', routing_code_snapshot='R', routing_version_snapshot='1', planned_quantity=Decimal('200'), completed_quantity=Decimal('0'), status=WorkOrderStatus.DRAFT),
            WorkOrder(work_order_no='WO-R', product_material_id=mat.id, bom_id=1, routing_id=1, product_code_snapshot='M-1', product_name_snapshot='物料', bom_code_snapshot='B', bom_version_snapshot='1', routing_code_snapshot='R', routing_version_snapshot='1', planned_quantity=Decimal('25'), completed_quantity=Decimal('5'), status=WorkOrderStatus.RELEASED),
        ])
        sess.flush()

        atp, open_po, open_wo = await promise_service._supply(db, mat.id)
        assert atp == Decimal('10')
        assert open_po == Decimal('10')
        assert open_wo == Decimal('20')

        on_hand, reserved, r_po, r_wo, _demand = await replenishment_service._supply_and_demand(db, mat.id)
        assert on_hand == Decimal('10')
        assert reserved == Decimal('0')
        assert r_po == Decimal('10')
        assert r_wo == Decimal('20')

        run_obj = SimpleNamespace(include_inventory=True, include_open_purchase=True, include_open_production=True)
        calc = _MrpCalculator(db, run_obj)
        bucket = await calc._supply(mat.id)
        assert bucket.on_hand == Decimal('10')
        assert bucket.open_purchase == Decimal('10')
        assert bucket.open_production == Decimal('20')
        sess.close()

    asyncio.run(_run())


def test_spc_lcl_r_rule_violation() -> None:
    plan = SimpleNamespace(limits_locked=True, min_subgroups_for_capability=5, lcl_r=Decimal('2.0'), ucl_r=Decimal('10.0'), ucl_x=Decimal('20.0'), lcl_x=Decimal('10.0'), cl_x=Decimal('15.0'), cl_r=Decimal('6.0'), sigma_within=Decimal('1.0'), control_chart_type='XBAR_R')
    sg = SimpleNamespace(x_bar=Decimal('15.0'), r_value=Decimal('1.2'), spec_violation=False)
    stats = {'ucl_x': Decimal('20.0'), 'cl_x': Decimal('15.0'), 'lcl_x': Decimal('10.0'), 'ucl_r': Decimal('10.0'), 'cl_r': Decimal('6.0'), 'lcl_r': Decimal('2.0'), 'sigma_within': Decimal('1.0')}
    rules = SpcService._evaluate_subgroup_rules(plan, [sg], sg, stats)
    assert 'WE1_BEYOND_LCL_R' in rules


def test_mold_cost_analysis_subtracts_scrap_residual() -> None:
    async def _run() -> None:
        sess = _sqlite_session(MoldAsset.__table__, MoldCostLedger.__table__)
        db = _SyncAsAsyncSession(sess)
        mold = MoldAsset(
            mold_code='MD-1',
            mold_name='模具',
            tool_equipment_id=1,
            product_material_id=1,
            mold_type='STAMPING',
            cavity_count=2,
            designed_life_shots=10000,
            maintenance_interval_shots=2000,
        )
        sess.add(mold)
        sess.flush()
        now = timezone.now()
        sess.add_all([
            MoldCostLedger(entry_no='MC-1', mold_id=mold.id, cost_type=MoldCostType.ACQUISITION, amount=Decimal('1000'), occurred_at=now),
            MoldCostLedger(entry_no='MC-2', mold_id=mold.id, cost_type=MoldCostType.REPAIR, amount=Decimal('200'), occurred_at=now),
            MoldCostLedger(entry_no='MC-3', mold_id=mold.id, cost_type=MoldCostType.SCRAP, amount=Decimal('150'), occurred_at=now),
        ])
        sess.flush()
        analysis = await mold_service.cost_analysis(db, mold.id)
        assert analysis.total_lifecycle_cost == Decimal('1050.0000')
        sess.close()

    asyncio.run(_run())


def test_performance_dashboard_mtbf_divides_by_parallel_capacity() -> None:
    from datetime import date

    row = SimpleNamespace(
        calendar_minutes=Decimal('480'),
        planned_downtime_minutes=Decimal('0'),
        planned_production_minutes=Decimal('480'),
        unplanned_downtime_minutes=Decimal('0'),
        operating_minutes=Decimal('480'),
        actual_run_minutes=Decimal('400'),
        idle_capacity_minutes=Decimal('80'),
        parallel_capacity=4,
        good_quantity=Decimal('100'),
        scrap_quantity=Decimal('0'),
        ideal_run_minutes=Decimal('400'),
        oee_target=Decimal('85'),
        oee_on_target=False,
        failure_count=2,
        mttr_minutes=Decimal('10'),
        source_execution_count=1,
    )
    dash = PerformanceService._dashboard_from_rows([row], date(2026, 12, 1), date(2026, 12, 31))
    assert dash.mtbf_minutes == Decimal('60.0000')


def test_subcontract_cancel_completed_and_lot_guards() -> None:
    async def _run() -> None:
        sess = _sqlite_session(
            UnitOfMeasure.__table__,
            MaterialCategory.__table__,
            Material.__table__,
            Warehouse.__table__,
            Area.__table__,
            Location.__table__,
            MaterialLot.__table__,
            SubcontractOrder.__table__,
            SubcontractMaterialReq.__table__,
            SubcontractIssue.__table__,
        )
        db = _SyncAsAsyncSession(sess)
        u = UnitOfMeasure(unit_code='EA', unit_name='件')
        cat = MaterialCategory(category_code='C', category_name='类')
        wh = Warehouse(warehouse_code='W', warehouse_name='仓', warehouse_type=WarehouseType.RAW_MATERIAL)
        sess.add_all([u, cat, wh])
        sess.flush()
        area = Area(warehouse_id=wh.id, area_code='A', area_name='区')
        mat = Material(material_code='RM-SC', material_name='原料', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', batch_control=True)
        sess.add_all([area, mat])
        sess.flush()
        loc = Location(warehouse_id=wh.id, area_id=area.id, location_code='L', location_name='位', location_type=LocationType.BIN, storage_enabled=True)
        lot_issued = MaterialLot(lot_no='LOT-ISS', material_id=mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS)
        lot_other = MaterialLot(lot_no='LOT-OTH', material_id=mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS)
        sess.add_all([loc, lot_issued, lot_other])
        sess.flush()

        sc_done = SubcontractOrder(order_no='SC-DONE', supplier_id=1, supplier_code_snapshot='S1', supplier_name_snapshot='供1', product_material_id=mat.id, product_code_snapshot='RM-SC', product_name_snapshot='原料', unit_id=u.id, process_name='电镀', planned_quantity=Decimal('10'), status=SubcontractOrderStatus.COMPLETED)
        sc_open = SubcontractOrder(order_no='SC-OPEN', supplier_id=1, supplier_code_snapshot='S1', supplier_name_snapshot='供1', product_material_id=mat.id, product_code_snapshot='RM-SC', product_name_snapshot='原料', unit_id=u.id, process_name='电镀', planned_quantity=Decimal('10'), status=SubcontractOrderStatus.IN_PROGRESS)
        sess.add_all([sc_done, sc_open])
        sess.flush()
        req = SubcontractMaterialReq(subcontract_order_id=sc_open.id, line_no=1, material_id=mat.id, unit_id=u.id, material_code_snapshot='RM-SC', material_name_snapshot='原料', required_quantity=Decimal('10'), issued_quantity=Decimal('10'), consumed_quantity=Decimal('0'), returned_quantity=Decimal('0'), scrap_quantity=Decimal('0'))
        sess.add(req)
        sess.flush()
        sess.add(SubcontractIssue(issue_no='SI-1', subcontract_order_id=sc_open.id, req_id=req.id, material_id=mat.id, warehouse_id=wh.id, location_id=loc.id, quantity=Decimal('10'), stock_transaction_id=1, lot_id=lot_issued.id, lot_no_snapshot=lot_issued.lot_no))
        sess.flush()

        with pytest.raises(errors.ConflictError, match='SUBCONTRACT_ORDER_COMPLETED'):
            await subcontract_service.cancel_order(db, sc_done.id)

        with pytest.raises(errors.RequestError, match='SUBCONTRACT_LOT_REQUIRED'):
            await subcontract_service.return_material(
                db, sc_open.id, SubcontractReturnInput(req_id=req.id, warehouse_id=wh.id, location_id=loc.id, quantity=Decimal('1'))
            )

        with pytest.raises(errors.ConflictError, match='SUBCONTRACT_LOT_NOT_ISSUED'):
            await subcontract_service.record_scrap(
                db, sc_open.id, SubcontractScrapInput(req_id=req.id, lot_id=lot_other.id, quantity=Decimal('1'), reason='damage')
            )
        sess.close()

    asyncio.run(_run())


def test_rfq_deadline_base_currency_rate_and_same_unit_factor_guards() -> None:
    async def _run() -> None:
        now = timezone.now()
        sess = _sqlite_session(
            UnitOfMeasure.__table__,
            MaterialCategory.__table__,
            Material.__table__,
            Supplier.__table__,
            PurchaseRfq.__table__,
            PurchaseRfqLine.__table__,
            SupplierQuotation.__table__,
            SupplierQuotationLine.__table__,
        )
        db = _SyncAsAsyncSession(sess)
        u = UnitOfMeasure(unit_code='EA', unit_name='件')
        cat = MaterialCategory(category_code='C', category_name='类')
        sup = Supplier(supplier_code='SUP-1', supplier_name='供应商', category_id=1, supplier_type=SupplierType.MATERIAL, company_type=CompanyType.COMPANY)
        sess.add_all([u, cat, sup])
        sess.flush()
        mat = Material(material_code='RM-RFQ', material_name='原料', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL')
        sess.add(mat)
        sess.flush()

        rfq_exp = PurchaseRfq(rfq_no='RFQ-EXP', title='过期', base_currency='CNY', status=RfqStatus.OPEN, deadline_at=now - timedelta(hours=1))
        rfq_ok = PurchaseRfq(rfq_no='RFQ-OK', title='正常', base_currency='CNY', status=RfqStatus.OPEN, deadline_at=now + timedelta(days=5))
        sess.add_all([rfq_exp, rfq_ok])
        sess.flush()
        ln_exp = PurchaseRfqLine(rfq_id=rfq_exp.id, line_no=1, material_id=mat.id, unit_id=u.id, requested_quantity=Decimal('10'), material_code_snapshot='RM-RFQ', material_name_snapshot='原料', unit_code_snapshot='EA', unit_name_snapshot='件')
        ln_ok = PurchaseRfqLine(rfq_id=rfq_ok.id, line_no=1, material_id=mat.id, unit_id=u.id, requested_quantity=Decimal('10'), material_code_snapshot='RM-RFQ', material_name_snapshot='原料', unit_code_snapshot='EA', unit_name_snapshot='件')
        sess.add_all([ln_exp, ln_ok])
        sess.flush()

        with pytest.raises(errors.ConflictError, match='RFQ_DEADLINE_PASSED'):
            await rfq_service.submit_quotation(
                db, rfq_exp.id,
                CreateQuotationInput(supplier_id=sup.id, currency='CNY', exchange_rate=Decimal('1'), valid_until=now + timedelta(days=3), lines=[CreateQuotationLineInput(rfq_line_id=ln_exp.id, unit_price=Decimal('10'))]),
            )

        with pytest.raises(errors.RequestError, match='RFQ_BASE_CURRENCY_RATE_INVALID'):
            await rfq_service.submit_quotation(
                db, rfq_ok.id,
                CreateQuotationInput(supplier_id=sup.id, currency='CNY', exchange_rate=Decimal('7.2'), valid_until=now + timedelta(days=3), lines=[CreateQuotationLineInput(rfq_line_id=ln_ok.id, unit_price=Decimal('10'))]),
            )

        with pytest.raises(errors.RequestError, match='RFQ_SAME_UNIT_FACTOR_INVALID'):
            await rfq_service.submit_quotation(
                db, rfq_ok.id,
                CreateQuotationInput(supplier_id=sup.id, currency='CNY', exchange_rate=Decimal('1'), valid_until=now + timedelta(days=3), lines=[CreateQuotationLineInput(rfq_line_id=ln_ok.id, quote_unit_id=u.id, unit_conversion_factor=Decimal('1000'), unit_price=Decimal('10'))]),
            )
        sess.close()

    asyncio.run(_run())
