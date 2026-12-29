from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import BigInteger, create_engine, event, select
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
from backend.plugin.bom.api.v1.mes.substitute import router as sub_router
from backend.plugin.bom.enums import BomStatus, CustomerRestrictionMode, SubstituteRuleStatus
from backend.plugin.bom.model import (
    Bom,
    BomItem,
    MaterialSubstituteRule,
    MrpSubstituteRelief,
    WorkOrderSubstituteApproval,
)
from backend.plugin.bom.schema.substitute import (
    ApproveSubstituteRuleInput,
    CreateSubstituteRuleInput,
    FreezeWorkOrderSubstituteInput,
    SimulateMrpReliefInput,
)
from backend.plugin.bom.service.substitute_service import SubstituteMaterialService, substitute_service
from backend.plugin.core import load_plugin_config
from backend.plugin.customer.enums import CustomerType
from backend.plugin.customer.model import Customer, CustomerCategory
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
from backend.plugin.equipment.model.mold import MoldAsset, MoldMountRecord, MoldUsageRecord
from backend.plugin.inventory.model.inventory import InventoryBalance, StockTransaction
from backend.plugin.inventory.model.shelf_life import (
    LotExpiryAlert,
    LotQualityHold,
    LotRecall,
    LotRecallItem,
    ShelfLifePolicy,
)
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.operation_material.model import OperationMaterialPlan, OperationMaterialRequirement
from backend.plugin.planning.enums import MpsDemandType, MpsPlanStatus, MrpRunStatus
from backend.plugin.planning.model.planning import MpsDemand, MpsPlan, MrpRequirement, MrpRun
from backend.plugin.production.enums import WorkOrderStatus
from backend.plugin.production.model.engineering import (
    EngineeringAction,
    EngineeringChange,
    EngineeringImpact,
    EngineeringPolicy,
)
from backend.plugin.production.model.esop import (
    EsopConfirmation,
    EsopDocument,
    FirstArticleInspection,
    WorkOrderOperationEsop,
)
from backend.plugin.production.model.execution import MaterialConsumption, ProductionExecution
from backend.plugin.production.model import (
    MaterialIssue,
    MaterialIssueLine,
    MaterialReturn,
    MaterialReturnLine,
    ProductionReport,
    WorkOrder,
    WorkOrderMaterialAllocation,
    WorkOrderMaterialRequirement,
    WorkOrderOperation,
)
from backend.plugin.production.schema.execution import RecordMaterialConsumption, StartProductionExecution
from backend.plugin.production.schema.production import (
    CreateMaterialIssue,
    CreateProductionReport,
    CreateWorkOrder,
    MaterialIssueLineConfig,
)
from backend.plugin.production.service.execution_service import production_execution_service
from backend.plugin.production.service.production_service import production_service
from backend.plugin.quality.model import QualityInspection, QualityInspectionTemplate
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.sales.model.hu_shipping import HuShippingPolicy
from backend.plugin.scheduling.model import (
    PositionQualificationRule,
    WorkerAuthorization,
    WorkerCertificate,
    WorkerRoster,
    WorkerSkill,
)
from backend.plugin.trace.enums import LotStatus, LotType, QualityStatus
from backend.plugin.trace.model.trace import MaterialLot
from backend.plugin.validator import validate_plugin_config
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
        Warehouse.__table__,
        Area.__table__,
        Location.__table__,
        MaterialLot.__table__,
        InventoryBalance.__table__,
        StockTransaction.__table__,
        ShelfLifePolicy.__table__,
        LotExpiryAlert.__table__,
        LotQualityHold.__table__,
        LotRecall.__table__,
        LotRecallItem.__table__,
        CustomerCategory.__table__,
        Customer.__table__,
        Operation.__table__,
        WorkCenter.__table__,
        Routing.__table__,
        RoutingOperation.__table__,
        Bom.__table__,
        BomItem.__table__,
        OperationMaterialPlan.__table__,
        OperationMaterialRequirement.__table__,
        MpsPlan.__table__,
        MpsDemand.__table__,
        MrpRun.__table__,
        MrpRequirement.__table__,
        MaterialSubstituteRule.__table__,
        WorkOrder.__table__,
        WorkOrderOperation.__table__,
        WorkOrderMaterialRequirement.__table__,
        WorkOrderMaterialAllocation.__table__,
        WorkOrderSubstituteApproval.__table__,
        MrpSubstituteRelief.__table__,
        MaterialIssue.__table__,
        MaterialIssueLine.__table__,
        MaterialReturn.__table__,
        MaterialReturnLine.__table__,
        ProductionExecution.__table__,
        MaterialConsumption.__table__,
        ProductionReport.__table__,
        MoldAsset.__table__,
        MoldMountRecord.__table__,
        MoldUsageRecord.__table__,
        EngineeringPolicy.__table__,
        EngineeringChange.__table__,
        EngineeringAction.__table__,
        EngineeringImpact.__table__,
        HuShippingPolicy.__table__,
        EsopDocument.__table__,
        WorkOrderOperationEsop.__table__,
        EsopConfirmation.__table__,
        FirstArticleInspection.__table__,
        QualityInspectionTemplate.__table__,
        QualityInspection.__table__,
        PositionQualificationRule.__table__,
        WorkerAuthorization.__table__,
        WorkerCertificate.__table__,
        WorkerRoster.__table__,
        WorkerSkill.__table__,
        KernelOrg.__table__,
        KernelPeriod.__table__,
        KernelGlAccount.__table__,
        KernelMovementType.__table__,
        KernelAccountRule.__table__,
        KernelLocation.__table__,
        KernelStockWipBalance.__table__,
        KernelStockWipLedger.__table__,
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
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with factory() as sess:
        yield sess
    engine.dispose()


def test_substitute_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('bom')
    assert validate_plugin_config('bom', cfg) == PluginLevelType.extend
    assert cfg['api']['substitute']['prefix'] == '/substitute'
    paths = {r.path for r in sub_router.routes}
    assert '/rules' in paths
    assert '/mrp-runs/{mrp_run_id}/simulate-relief' in paths
    assert '/work-orders/{work_order_id}/approve' in paths
    assert '/work-orders/{work_order_id}/trace' in paths


def test_directional_rule_sod_customer_mrp_no_double_count(session: Session) -> None:
    now = timezone.now()
    db = _SyncAsAsyncSession(session)

    unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
    cat = MaterialCategory(category_code='C1', category_name='电子件')
    wh = Warehouse(warehouse_code='WH1', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
    ccat = CustomerCategory(category_code='CC1', category_name='大客户')
    session.add_all([unit, cat, wh, ccat])
    session.flush()

    area = Area(warehouse_id=wh.id, area_code='A1', area_name='A区')
    session.add(area)
    session.flush()
    loc = Location(warehouse_id=wh.id, area_id=area.id, location_code='L1', location_name='L1', location_type=LocationType.BIN, storage_enabled=True)
    rm_a = Material(material_code='RM-A', material_name='主料A', material_type='RAW_MATERIAL', category_id=cat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
    sub_b = Material(material_code='SUB-B', material_name='替代料B', material_type='RAW_MATERIAL', category_id=cat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
    fg = Material(material_code='FG-1', material_name='成品1', material_type='FINISHED_PRODUCT', category_id=cat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True)
    cust_forbid = Customer(customer_code='CUST-X', customer_name='禁替代客户', customer_type=CustomerType.ENTERPRISE, category_id=ccat.id)
    session.add_all([loc, rm_a, sub_b, fg, cust_forbid])
    session.flush()

    # Seed SUB-B lots: 100 PASS (valid), 50 HOLD (unqualified), 40 EXPIRED -> usable MUST be strictly 100!
    lot_pass = MaterialLot(lot_no='LOT-SUB-PASS', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.PASS, status=LotStatus.ACTIVE, expiry_date=now + timedelta(days=30))
    lot_hold = MaterialLot(lot_no='LOT-SUB-HOLD', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.HOLD, status=LotStatus.ACTIVE, expiry_date=now + timedelta(days=30))
    lot_exp = MaterialLot(lot_no='LOT-SUB-EXP', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.PASS, status=LotStatus.ACTIVE, expiry_date=now - timedelta(days=1))
    session.add_all([lot_pass, lot_hold, lot_exp])
    session.flush()
    for lt, qty in ((lot_pass, Decimal('100')), (lot_hold, Decimal('50')), (lot_exp, Decimal('40'))):
        session.add(
            InventoryBalance(
                balance_key=f'{sub_b.id}:{lt.id}:{wh.id}:{loc.id}',
                material_id=sub_b.id, warehouse_id=wh.id, location_id=loc.id, lot_id=lt.id, quantity=qty,
            )
        )

    # Seed MRP run with 2 shortage rows for RM-A (40 and 30) + 1 reverse shortage row for SUB-B (10)
    plan = MpsPlan(plan_no='MPS-1', plan_name='P1', horizon_start=date.today(), horizon_end=date.today() + timedelta(days=30), status=MpsPlanStatus.CONFIRMED)
    session.add(plan)
    session.flush()
    demand = MpsDemand(mps_plan_id=plan.id, line_no=1, material_id=fg.id, unit_id=unit.id, demand_date=date.today(), quantity=Decimal('100'), material_code_snapshot='FG-1', material_name_snapshot='成品1', unit_code_snapshot='PCS', demand_type=MpsDemandType.MANUAL)
    run_rec = MrpRun(run_no='MRP-1', mps_plan_id=plan.id, status=MrpRunStatus.COMPLETED)
    session.add_all([demand, run_rec])
    session.flush()

    req1 = MrpRequirement(mrp_run_id=run_rec.id, sequence_no=1, mps_demand_id=demand.id, level_no=1, material_id=rm_a.id, requirement_date=date.today(), gross_requirement=Decimal('40'), net_requirement=Decimal('40'), uncovered_quantity=Decimal('40'), material_code_snapshot='RM-A', material_name_snapshot='主料A', unit_code_snapshot='PCS', source_path='FG-1>RM-A', parent_material_id=fg.id)
    req2 = MrpRequirement(mrp_run_id=run_rec.id, sequence_no=2, mps_demand_id=demand.id, level_no=1, material_id=rm_a.id, requirement_date=date.today() + timedelta(days=1), gross_requirement=Decimal('30'), net_requirement=Decimal('30'), uncovered_quantity=Decimal('30'), material_code_snapshot='RM-A', material_name_snapshot='主料A', unit_code_snapshot='PCS', source_path='FG-1>RM-A', parent_material_id=fg.id)
    req_rev = MrpRequirement(mrp_run_id=run_rec.id, sequence_no=3, mps_demand_id=demand.id, level_no=1, material_id=sub_b.id, requirement_date=date.today() + timedelta(days=2), gross_requirement=Decimal('10'), net_requirement=Decimal('10'), uncovered_quantity=Decimal('10'), material_code_snapshot='SUB-B', material_name_snapshot='替代料B', unit_code_snapshot='PCS', source_path='FG-1>SUB-B', parent_material_id=fg.id)
    session.add_all([req1, req2, req_rev])
    session.flush()

    async def run() -> None:
        with patch.object(SubstituteMaterialService, '_operator_id', return_value=10):
            rule = await substitute_service.create_rule(
                db,
                CreateSubstituteRuleInput(
                    original_material_id=rm_a.id,
                    substitute_material_id=sub_b.id,
                    conversion_ratio=Decimal('2'),  # 1 RM-A = 2 SUB-B
                    customer_restriction_mode=CustomerRestrictionMode.FORBID,
                    customer_id=cust_forbid.id,
                ),
            )
            rule = await substitute_service.submit_rule(db, rule.id)
            # SoD: same operator cannot approve own submission
            with pytest.raises(errors.ConflictError) as exc_sod:
                await substitute_service.approve_rule(db, rule.id, ApproveSubstituteRuleInput(approved=True))
            assert 'SUBSTITUTE_APPROVAL_SOD_VIOLATION' in str(exc_sod.value.msg)

        # Different approver approves
        with patch.object(SubstituteMaterialService, '_operator_id', return_value=20):
            rule = await substitute_service.approve_rule(db, rule.id, ApproveSubstituteRuleInput(approved=True, notes='OK'))
            assert rule.status == SubstituteRuleStatus.APPROVED.value

        # Forbidden customer gets 0 relief
        forbid_res = await substitute_service.simulate_mrp_relief(
            db, run_rec.id, SimulateMrpReliefInput(customer_id=cust_forbid.id)
        )
        assert forbid_res.total_relieved_original == Decimal('0.000000')

        # Normal simulation: usable pool is 100 SUB-B (= 50 RM-A).
        # Row 1 (40) takes 80 SUB-B -> relieved 40, rem 0.
        # Row 2 (30) gets ONLY remaining 20 SUB-B -> relieved 10, rem 20! (No double counting!)
        # Row 3 (SUB-B shortage) gets 0 because rule is directional RM-A -> SUB-B ONLY!
        res = await substitute_service.simulate_mrp_relief(db, run_rec.id)
        assert len(res.lines) == 2
        assert res.lines[0].relieved_original_quantity == Decimal('40.000000')
        assert res.lines[0].allocated_substitute_quantity == Decimal('80.000000')
        assert res.lines[0].remaining_shortage_quantity == Decimal('0.000000')
        assert res.lines[1].relieved_original_quantity == Decimal('10.000000')
        assert res.lines[1].allocated_substitute_quantity == Decimal('20.000000')
        assert res.lines[1].remaining_shortage_quantity == Decimal('20.000000')
        assert res.remaining_substitute_pool['SUB-B'] == Decimal('0.000000')
        # Total shortage = 40 + 30 + 10 = 80; total relieved = 50; total remaining = 30 (20 RM-A + 10 SUB-B)
        assert res.total_relieved_original == Decimal('50.000000')
        assert res.total_remaining_shortage == Decimal('30.000000')

    asyncio.run(run())


def test_work_order_freeze_actual_issue_consumption_kernel_and_trace(session: Session) -> None:
    now = timezone.now()
    db = _SyncAsAsyncSession(session)

    unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
    cat = MaterialCategory(category_code='C2', category_name='结构件')
    wh_raw = Warehouse(warehouse_code='WH-RAW', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
    wh_fg = Warehouse(warehouse_code='WH-FG', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
    session.add_all([unit, cat, wh_raw, wh_fg])
    session.flush()

    a1 = Area(warehouse_id=wh_raw.id, area_code='A1', area_name='A1')
    a2 = Area(warehouse_id=wh_fg.id, area_code='A2', area_name='A2')
    session.add_all([a1, a2])
    session.flush()
    loc_raw = Location(warehouse_id=wh_raw.id, area_id=a1.id, location_code='LR1', location_name='LR1', location_type=LocationType.BIN, storage_enabled=True)
    loc_fg = Location(warehouse_id=wh_fg.id, area_id=a2.id, location_code='LF1', location_name='LF1', location_type=LocationType.BIN, storage_enabled=True)

    rm_a = Material(material_code='RM-ORIG', material_name='原铁芯', material_type='RAW_MATERIAL', category_id=cat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
    sub_b = Material(material_code='RM-SUB', material_name='替代铁芯', material_type='RAW_MATERIAL', category_id=cat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
    fg = Material(material_code='FG-CORE', material_name='成品组件', material_type='FINISHED_PRODUCT', category_id=cat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True, batch_control=False, quality_inspection_required=False)
    op = Operation(operation_code='OP10', operation_name='装配')
    wc = WorkCenter(work_center_code='WC1', work_center_name='装配线')
    session.add_all([loc_raw, loc_fg, rm_a, sub_b, fg, op, wc])
    session.flush()

    bom = Bom(bom_code='BOM-CORE', product_material_id=fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE, is_default=True)
    routing = Routing(routing_code='RT-CORE', routing_name='主工艺', product_material_id=fg.id, routing_version='V1', status=RoutingStatus.ACTIVE, is_default=True)
    session.add_all([bom, routing])
    session.flush()
    session.add(BomItem(bom_id=bom.id, line_no=10, component_material_id=rm_a.id, unit_id=unit.id, quantity=Decimal('1')))
    session.add(RoutingOperation(routing_id=routing.id, sequence_no=10, operation_id=op.id, work_center_id=wc.id, operation_name_snapshot='装配'))

    lot_pass = MaterialLot(lot_no='LOT-SUB-OK', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.PASS, status=LotStatus.ACTIVE, expiry_date=now + timedelta(days=60))
    lot_hold = MaterialLot(lot_no='LOT-SUB-BAD', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.HOLD, status=LotStatus.ACTIVE, expiry_date=now + timedelta(days=60))
    lot_exp = MaterialLot(lot_no='LOT-SUB-OLD', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.PASS, status=LotStatus.ACTIVE, expiry_date=now - timedelta(days=2))
    session.add_all([lot_pass, lot_hold, lot_exp])
    session.flush()
    for lt, qty in ((lot_pass, Decimal('30')), (lot_hold, Decimal('10')), (lot_exp, Decimal('10'))):
        session.add(InventoryBalance(balance_key=f'{sub_b.id}:{lt.id}:{wh_raw.id}:{loc_raw.id}', material_id=sub_b.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, lot_id=lt.id, quantity=qty))
    session.flush()

    async def run() -> None:
        # Bootstrap erp_kernel & seed RM-SUB stock in WH-RAW
        boot = await ksvc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=False))
        org_id = boot.org.id
        sup_loc = await ksvc._get_or_create_location(db, org_id, 'VIRT-SUPPLIER', '供应商', 'SUPPLIER_EXTERNAL', allow_negative=True)
        wh_k_loc = await ksvc._get_or_create_location(db, org_id, wh_raw.warehouse_code, wh_raw.warehouse_name, 'STORAGE')
        await ksvc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=date.today(), movement_type_code='101',
                material_code=sub_b.material_code, material_name=sub_b.material_name, valuation_class='RAW',
                from_location_id=sup_loc.id, to_location_id=wh_k_loc.id, quantity=Decimal('30'), unit_cost=Decimal('15'),
                lot_no=lot_pass.lot_no, idempotency_key='INIT-SUB-STOCK-001',
            ),
        )

        # Create & approve directional rule RM-ORIG -> RM-SUB (ratio 1:2)
        with patch.object(SubstituteMaterialService, '_operator_id', return_value=1):
            rule = await substitute_service.create_rule(
                db, CreateSubstituteRuleInput(original_material_id=rm_a.id, substitute_material_id=sub_b.id, conversion_ratio=Decimal('2'))
            )
            rule = await substitute_service.submit_rule(db, rule.id)
        with patch.object(SubstituteMaterialService, '_operator_id', return_value=2):
            rule = await substitute_service.approve_rule(db, rule.id, ApproveSubstituteRuleInput(approved=True))

        # Create & release work order for 10 FG (theoretical BOM requirement: 10 RM-ORIG)
        wo = await production_service.create_order(
            db, CreateWorkOrder(product_material_id=fg.id, bom_id=bom.id, routing_id=routing.id, planned_quantity=Decimal('10'))
        )
        wo = await production_service.release_order(db, wo.id)
        req_id = wo.requirements[0].id
        wo_op_id = wo.operations[0].id

        # Freeze substitute approval on work order (10 RM-ORIG -> 20 RM-SUB), then disable master rule
        with patch.object(SubstituteMaterialService, '_operator_id', return_value=2):
            approval = await substitute_service.freeze_for_work_order(
                db, wo.id, FreezeWorkOrderSubstituteInput(requirement_id=req_id, rule_id=rule.id, approved_original_quantity=Decimal('10'), reason='主料缺货临时替代')
            )
            assert approval.approved_substitute_quantity == Decimal('20.000000')
            await substitute_service.disable_rule(db, rule.id)

        # HOLD & EXPIRED substitute lots MUST be blocked
        with pytest.raises(errors.ConflictError) as exc_q:
            await production_service.issue_material(
                db, CreateMaterialIssue(work_order_id=wo.id, lines=[MaterialIssueLineConfig(requirement_id=req_id, lot_id=lot_hold.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('2'), substitute_approval_id=approval.id)])
            )
        assert 'SUBSTITUTE_LOT_QUALITY_INVALID' in str(exc_q.value.msg)

        with pytest.raises(errors.ConflictError) as exc_e:
            await production_service.issue_material(
                db, CreateMaterialIssue(work_order_id=wo.id, lines=[MaterialIssueLineConfig(requirement_id=req_id, lot_id=lot_exp.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('2'), substitute_approval_id=approval.id)])
            )
        assert 'SUBSTITUTE_LOT_EXPIRED' in str(exc_e.value.msg)

        # Issue 20 PASS RM-SUB (frozen approval still works even after master rule disabled!)
        issue = await production_service.issue_material(
            db, CreateMaterialIssue(work_order_id=wo.id, lines=[MaterialIssueLineConfig(requirement_id=req_id, lot_id=lot_pass.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('20'), substitute_approval_id=approval.id)])
        )
        assert issue.lines[0].material_id == sub_b.id
        assert issue.lines[0].substitute_approval_id == approval.id

        # Verify erp_kernel synced 261 on RM-SUB (WIP holds 20 RM-SUB @ 15 = 300)
        wip_bal = next(b for b in await ksvc.list_balances(db, org_id) if b.material_code == sub_b.material_code and b.location_kind == 'WIP_ORDER')
        assert wip_bal.quantity == Decimal('20.000000')

        # Start execution, record consumption of 20 RM-SUB, and report 10 FG with lot
        exe = await production_execution_service.start(db, wo.id, wo_op_id, StartProductionExecution())
        con = await production_execution_service.consume(
            db, exe.id, RecordMaterialConsumption(requirement_id=req_id, issue_line_id=issue.lines[0].id, quantity=Decimal('20'))
        )
        assert con.material_id == sub_b.id
        assert con.lot_id == lot_pass.id

        await production_service.report_completion(
            db, CreateProductionReport(work_order_id=wo.id, good_quantity=Decimal('10'), warehouse_id=wh_fg.id, location_id=loc_fg.id, lot_no='FG-LOT-001', idempotency_key='RPT-SUB-001')
        )

        # Trace restores BOTH BOM theoretical RM-ORIG (10) AND actual substitute RM-SUB (20, LOT-SUB-OK) + FG-LOT-001!
        trace = await substitute_service.work_order_substitute_trace(db, wo.id)
        assert trace.requirements[0].theoretical_material_code == 'RM-ORIG'
        assert trace.requirements[0].theoretical_required_quantity == Decimal('10.000000')
        assert trace.requirements[0].total_issued_equivalent_quantity == Decimal('10.000000')
        actual = trace.requirements[0].actual_materials[0]
        assert actual.is_substitute is True
        assert actual.material_code == 'RM-SUB'
        assert actual.lot_no == 'LOT-SUB-OK'
        assert actual.issued_quantity == Decimal('20.000000')
        assert actual.consumed_quantity == Decimal('20.000000')
        assert trace.output_lots[0].lot_no == 'FG-LOT-001'

    asyncio.run(run())
