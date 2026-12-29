"""Offline SQLite tests covering shopfloor material feeding PRD ACC-FEED-01..05."""

from __future__ import annotations

import asyncio
from datetime import timedelta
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


from backend.app.admin.model.user import User
from backend.common.enums import PluginLevelType
from backend.common.exception import errors
from backend.plugin.bom.enums import BomStatus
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
)
from backend.plugin.bom.service.substitute_service import SubstituteMaterialService, substitute_service
from backend.plugin.core import load_plugin_config
from backend.plugin.equipment.enums import EquipmentType
from backend.plugin.equipment.model import (
    Equipment,
    EquipmentCategory,
    MoldAsset,
    MoldMountRecord,
    MoldUsageRecord,
)
from backend.plugin.equipment.model.iot import IotDeviceEndpoint, IotRawEvent
from backend.plugin.equipment.schema.iot import CreateIotEndpointInput, IngestIotEventInput
from backend.plugin.equipment.service.iot_service import iot_device_service
from backend.plugin.erp_kernel.enums import IssueMode, LocationKind, ShortagePolicy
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
from backend.plugin.erp_kernel.schema.erp_kernel import (
    BootstrapDiscreteDemoRequest,
    PostMovementRequest,
)
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as ksvc
from backend.plugin.inventory.enums import LotHoldReason, LotHoldStatus
from backend.plugin.inventory.model.inventory import InventoryBalance, StockTransaction
from backend.plugin.inventory.model.shelf_life import (
    LotExpiryAlert,
    LotQualityHold,
    LotRecall,
    LotRecallItem,
    ShelfLifePolicy,
)
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.operation_material.enums import OperationMaterialPlanStatus
from backend.plugin.operation_material.model import OperationMaterialPlan, OperationMaterialRequirement
from backend.plugin.production.api.v1.mes.feeding import router as feeding_router
from backend.plugin.production.enums import (
    AndonEventType,
    FeedingShortagePolicy,
    FeedingSourceMode,
    FeedingTxType,
    SpliceResidualAction,
    StationFeedingStatus,
)
from backend.plugin.production.model import (
    EngineeringAction,
    EngineeringChange,
    EngineeringImpact,
    EngineeringPolicy,
    EsopConfirmation,
    EsopDocument,
    FeedingTransaction,
    FirstArticleInspection,
    MaterialConsumption,
    MaterialIssue,
    MaterialIssueLine,
    MaterialReturn,
    MaterialReturnLine,
    ProductionAndonAction,
    ProductionAndonAssignment,
    ProductionAndonEvent,
    ProductionExecution,
    ProductionReport,
    StationMaterialFeeding,
    WorkOrder,
    WorkOrderMaterialAllocation,
    WorkOrderMaterialRequirement,
    WorkOrderOperation,
    WorkOrderOperationEsop,
    WorkstationFeederSlot,
)
from backend.plugin.production.schema.execution import (
    CompleteProductionExecution,
    StartProductionExecution,
)
from backend.plugin.production.schema.feeding import (
    AdjustFeedingInput,
    CreateFeederSlotInput,
    FeedingPrecheckInput,
    LoadFeedingInput,
    SpliceFeedingInput,
    TransferFeedingInput,
    UnloadFeedingInput,
)
from backend.plugin.production.schema.production import (
    CreateMaterialIssue,
    CreateProductionReport,
    CreateWorkOrder,
    MaterialIssueLineConfig,
)
from backend.plugin.production.service.execution_service import production_execution_service
from backend.plugin.production.service.feeding_service import feeding_service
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
    Workstation,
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

    def begin_nested(self):
        session = self._s

        class _NestedCtx:
            async def __aenter__(self_inner):
                self_inner._tx = session.begin_nested()
                return self_inner._tx

            async def __aexit__(self_inner, exc_type, exc, tb):
                if exc_type is not None:
                    self_inner._tx.rollback()
                else:
                    self_inner._tx.commit()
                return False

        return _NestedCtx()


def _make_memory_db() -> Session:
    engine = create_engine('sqlite:///:memory:')

    @event.listens_for(engine, 'connect')
    def _fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute('PRAGMA foreign_keys=OFF')
        cursor.close()

    tables = [
        User.__table__,
        UnitOfMeasure.__table__,
        MaterialCategory.__table__,
        Material.__table__,
        Warehouse.__table__,
        Area.__table__,
        Location.__table__,
        InventoryBalance.__table__,
        StockTransaction.__table__,
        ShelfLifePolicy.__table__,
        LotExpiryAlert.__table__,
        LotQualityHold.__table__,
        LotRecall.__table__,
        LotRecallItem.__table__,
        QualityInspectionTemplate.__table__,
        QualityInspection.__table__,
        MaterialLot.__table__,
        Bom.__table__,
        BomItem.__table__,
        MaterialSubstituteRule.__table__,
        MrpSubstituteRelief.__table__,
        WorkOrderSubstituteApproval.__table__,
        WorkCenter.__table__,
        Operation.__table__,
        Routing.__table__,
        RoutingOperation.__table__,
        OperationMaterialPlan.__table__,
        OperationMaterialRequirement.__table__,
        EngineeringPolicy.__table__,
        EngineeringChange.__table__,
        EngineeringAction.__table__,
        EngineeringImpact.__table__,
        HuShippingPolicy.__table__,
        EquipmentCategory.__table__,
        Equipment.__table__,
        MoldAsset.__table__,
        MoldMountRecord.__table__,
        MoldUsageRecord.__table__,
        Workstation.__table__,
        PositionQualificationRule.__table__,
        WorkerAuthorization.__table__,
        WorkerCertificate.__table__,
        WorkerRoster.__table__,
        WorkerSkill.__table__,
        IotDeviceEndpoint.__table__,
        IotRawEvent.__table__,
        WorkOrder.__table__,
        WorkOrderOperation.__table__,
        WorkOrderMaterialRequirement.__table__,
        WorkOrderMaterialAllocation.__table__,
        EsopDocument.__table__,
        WorkOrderOperationEsop.__table__,
        EsopConfirmation.__table__,
        FirstArticleInspection.__table__,
        MaterialIssue.__table__,
        MaterialIssueLine.__table__,
        MaterialReturn.__table__,
        MaterialReturnLine.__table__,
        ProductionReport.__table__,
        ProductionExecution.__table__,
        MaterialConsumption.__table__,
        ProductionAndonEvent.__table__,
        ProductionAndonAssignment.__table__,
        ProductionAndonAction.__table__,
        WorkstationFeederSlot.__table__,
        StationMaterialFeeding.__table__,
        FeedingTransaction.__table__,
        KernelOrg.__table__,
        KernelPeriod.__table__,
        KernelLocation.__table__,
        KernelMovementType.__table__,
        KernelGlAccount.__table__,
        KernelAccountRule.__table__,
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
    for tbl in tables:
        tbl.create(engine, checkfirst=True)
    return sessionmaker(bind=engine)()


async def _seed_base(db: _SyncAsAsyncSession):
    now = timezone.now()
    boot = await ksvc.bootstrap_discrete_demo(
        db,
        BootstrapDiscreteDemoRequest(company_code='FD-CO', plant_code='FD-PL', seed_initial_stock=False),
    )
    org_id = boot.org.id
    ls_loc = await ksvc._get_or_create_location(
        db, org_id, 'LS-FD-01', '冲压线边仓', LocationKind.LINE_SIDE.value, allow_negative=False
    )
    sup_loc = await ksvc._get_or_create_location(
        db, org_id, 'VIRT-SUPPLIER', '外部供应商虚拟位', LocationKind.SUPPLIER_EXTERNAL.value, allow_negative=True
    )
    wh_raw_loc = await ksvc._get_or_create_location(
        db, org_id, 'WH-RAW-FD', '原料仓', LocationKind.STORAGE.value, allow_negative=False
    )

    u = UnitOfMeasure(unit_code='PCS', unit_name='件')
    cat = MaterialCategory(category_code='CAT-FD', category_name='结构件')
    eq_cat = EquipmentCategory(category_code='EQC-FD', category_name='冲压设备')
    wh_raw = Warehouse(warehouse_code='WH-RAW-FD', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
    wh_fg = Warehouse(warehouse_code='WH-FG-FD', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
    wc1 = WorkCenter(work_center_code='WC-STAMP', work_center_name='冲压中心')
    wc2 = WorkCenter(work_center_code='WC-ASM', work_center_name='装配中心')
    op1 = Operation(operation_code='OP-STAMP', operation_name='冲压')
    op2 = Operation(operation_code='OP-ASM', operation_name='装配')
    db.add_all([u, cat, eq_cat, wh_raw, wh_fg, wc1, wc2, op1, op2])
    await db.flush()

    ar = Area(warehouse_id=wh_raw.id, area_code='A-RAW', area_name='原料区')
    af = Area(warehouse_id=wh_fg.id, area_code='A-FG', area_name='成品区')
    db.add_all([ar, af])
    await db.flush()
    loc_raw = Location(warehouse_id=wh_raw.id, area_id=ar.id, location_code='L-RAW-1', location_name='原料库位', location_type=LocationType.BIN, storage_enabled=True)
    loc_fg = Location(warehouse_id=wh_fg.id, area_id=af.id, location_code='L-FG-1', location_name='成品库位', location_type=LocationType.BIN, storage_enabled=True)
    eq1 = Equipment(equipment_code='EQ-PRESS-1', equipment_name='冲床1#', category_id=eq_cat.id, equipment_type=EquipmentType.PRODUCTION, production_enabled=True)
    db.add_all([loc_raw, loc_fg, eq1])
    await db.flush()

    ws1 = Workstation(workstation_code='WS-STAMP-1', workstation_name='冲压工位1', work_center_id=wc1.id, equipment_id=eq1.id)
    ws2 = Workstation(workstation_code='WS-ASM-1', workstation_name='装配工位1', work_center_id=wc2.id)
    mat_fg = Material(material_code='FG-CAP', material_name='电池顶盖', category_id=cat.id, base_unit_id=u.id, material_type='FINISHED_PRODUCT', producible=True, sellable=True, batch_control=False)
    mat_alu = Material(material_code='RM-ALU', material_name='铝卷', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=True)
    mat_sub = Material(material_code='RM-ALU-SUB', material_name='替代铝卷', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=True)
    mat_valve = Material(material_code='CMP-VALVE', material_name='防爆阀', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=True)
    mat_seal = Material(material_code='CMP-SEAL', material_name='密封圈', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=False)
    db.add_all([ws1, ws2, mat_fg, mat_alu, mat_sub, mat_valve, mat_seal])
    await db.flush()

    # Lots
    lot_a = MaterialLot(lot_no='LOT-ALU-A', material_id=mat_alu.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
    lot_b = MaterialLot(lot_no='LOT-ALU-B', material_id=mat_alu.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
    lot_exp = MaterialLot(lot_no='LOT-ALU-EXP', material_id=mat_alu.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now - timedelta(days=1))
    lot_hold = MaterialLot(lot_no='LOT-ALU-HOLD', material_id=mat_alu.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
    lot_sub = MaterialLot(lot_no='LOT-SUB-1', material_id=mat_sub.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
    lot_valve = MaterialLot(lot_no='LOT-VALVE-1', material_id=mat_valve.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
    db.add_all([lot_a, lot_b, lot_exp, lot_hold, lot_sub, lot_valve])
    await db.flush()
    db.add(LotQualityHold(hold_no='H-001', lot_id=lot_hold.id, reason=LotHoldReason.MANUAL, held_at=now, status=LotHoldStatus.OPEN))

    # BOM + Routing + Operation-level BOM plan
    bom = Bom(bom_code='BOM-CAP', product_material_id=mat_fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE, is_default=True)
    rt = Routing(routing_code='RT-CAP', routing_name='顶盖工艺', product_material_id=mat_fg.id, routing_version='V1', status=RoutingStatus.ACTIVE, is_default=True)
    db.add_all([bom, rt])
    await db.flush()
    bi_alu = BomItem(bom_id=bom.id, line_no=1, component_material_id=mat_alu.id, quantity=Decimal('1'), unit_id=u.id)
    bi_valve = BomItem(bom_id=bom.id, line_no=2, component_material_id=mat_valve.id, quantity=Decimal('1'), unit_id=u.id)
    bi_seal = BomItem(bom_id=bom.id, line_no=3, component_material_id=mat_seal.id, quantity=Decimal('2'), unit_id=u.id)
    ro1 = RoutingOperation(routing_id=rt.id, sequence_no=10, operation_id=op1.id, work_center_id=wc1.id)
    ro2 = RoutingOperation(routing_id=rt.id, sequence_no=20, operation_id=op2.id, work_center_id=wc2.id)
    db.add_all([bi_alu, bi_valve, bi_seal, ro1, ro2])
    await db.flush()

    om_plan = OperationMaterialPlan(plan_code='OMP-CAP', bom_id=bom.id, routing_id=rt.id, status=OperationMaterialPlanStatus.ACTIVE)
    db.add(om_plan)
    await db.flush()
    db.add_all([
        OperationMaterialRequirement(plan_id=om_plan.id, bom_item_id=bi_alu.id, routing_operation_id=ro1.id, quantity=Decimal('1')),
        OperationMaterialRequirement(plan_id=om_plan.id, bom_item_id=bi_valve.id, routing_operation_id=ro2.id, quantity=Decimal('1')),
        OperationMaterialRequirement(plan_id=om_plan.id, bom_item_id=bi_seal.id, routing_operation_id=ro2.id, quantity=Decimal('2')),
    ])
    await db.flush()

    # Warehouse stock & kernel balances
    for mat_obj, lot_obj, qty in [
        (mat_alu, lot_a, Decimal('100')),
        (mat_alu, lot_b, Decimal('100')),
        (mat_sub, lot_sub, Decimal('100')),
    ]:
        db.add(InventoryBalance(
            balance_key=f'{mat_obj.id}:{lot_obj.id}:{wh_raw.id}:{loc_raw.id}',
            material_id=mat_obj.id, lot_id=lot_obj.id,
            warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=qty,
        ))
    for code, name, lot_no, qty, cost in [
        ('RM-ALU', '铝卷', 'LOT-ALU-A', Decimal('100'), Decimal('10')),
        ('RM-ALU', '铝卷', 'LOT-ALU-B', Decimal('100'), Decimal('10')),
        ('RM-ALU-SUB', '替代铝卷', 'LOT-SUB-1', Decimal('100'), Decimal('12')),
    ]:
        await ksvc.post_movement(db, PostMovementRequest(
            org_id=org_id, business_date=now.date(), movement_type_code='101',
            material_code=code, material_name=name, valuation_class='RAW',
            from_location_id=sup_loc.id, to_location_id=wh_raw_loc.id,
            quantity=qty, unit_cost=cost, lot_no=lot_no, idempotency_key=f'SEED:{code}:{lot_no}',
        ))

    # Transfer valve & seal via 311 into LS-FD-01
    for code, name, lot_no, qty, cost in [
        ('CMP-VALVE', '防爆阀', 'LOT-VALVE-1', Decimal('200'), Decimal('2')),
        ('CMP-SEAL', '密封圈', '', Decimal('400'), Decimal('0.5')),
    ]:
        await ksvc.post_movement(db, PostMovementRequest(
            org_id=org_id, business_date=now.date(), movement_type_code='101',
            material_code=code, material_name=name, valuation_class='RAW',
            from_location_id=sup_loc.id, to_location_id=wh_raw_loc.id,
            quantity=qty, unit_cost=cost, lot_no=lot_no, idempotency_key=f'SEED:{code}:{lot_no}',
        ))
        await ksvc.post_movement(db, PostMovementRequest(
            org_id=org_id, business_date=now.date(), movement_type_code='311',
            material_code=code, material_name=name, valuation_class='RAW',
            from_location_id=wh_raw_loc.id, to_location_id=ls_loc.id,
            quantity=qty, unit_cost=cost, lot_no=lot_no, idempotency_key=f'T311:{code}:{lot_no}',
        ))

    # Configure BACKFLUSH_OP (valve) & BACKFLUSH_COMPLETE (seal)
    db.add_all([
        KernelBackflushProfile(
            org_id=org_id, product_code='FG-CAP', product_name='电池顶盖',
            component_code='CMP-VALVE', component_name='防爆阀',
            issue_mode=IssueMode.BACKFLUSH_OP.value, qty_per_unit=Decimal('1'),
            valuation_class='RAW', standard_unit_cost=Decimal('2'),
            shortage_policy=ShortagePolicy.STRICT.value, line_side_location_id=ls_loc.id,
            operation_code='OP-ASM', require_lot_binding=True,
        ),
        KernelBackflushProfile(
            org_id=org_id, product_code='FG-CAP', product_name='电池顶盖',
            component_code='CMP-SEAL', component_name='密封圈',
            issue_mode=IssueMode.BACKFLUSH_COMPLETE.value, qty_per_unit=Decimal('2'),
            valuation_class='RAW', standard_unit_cost=Decimal('0.5'),
            shortage_policy=ShortagePolicy.STRICT.value, line_side_location_id=ls_loc.id,
        ),
    ])
    await db.flush()

    return {
        'org_id': org_id, 'ls_loc': ls_loc, 'wh_raw': wh_raw, 'wh_fg': wh_fg,
        'loc_raw': loc_raw, 'loc_fg': loc_fg, 'eq1': eq1, 'ws1': ws1, 'ws2': ws2,
        'mat_fg': mat_fg, 'mat_alu': mat_alu, 'mat_sub': mat_sub, 'mat_valve': mat_valve,
        'lot_a': lot_a, 'lot_b': lot_b, 'lot_exp': lot_exp, 'lot_hold': lot_hold,
        'lot_sub': lot_sub, 'lot_valve': lot_valve, 'bom': bom, 'rt': rt, 'u': u,
    }


def test_feeding_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('production')
    assert validate_plugin_config('production', cfg) == PluginLevelType.extend
    assert cfg['api']['feeding']['prefix'] == '/feeding'
    paths = {r.path for r in feeding_router.routes}
    for expected in (
        '/slots',
        '/slots/{slot_id}',
        '/precheck',
        '/load',
        '/{feeding_id}/splice',
        '/{feeding_id}/unload',
        '/{feeding_id}/adjust',
        '/{feeding_id}/transfer',
        '/feedings',
        '/workstations/{workstation_id}/board',
        '/transactions',
    ):
        assert expected in paths


def test_acc_feed_01_six_gates_and_fifo_backflush_unload_transfer_iot():
    async def run():
        raw_db = _make_memory_db()
        db = _SyncAsAsyncSession(raw_db)
        env = await _seed_base(db)

        wo = await production_service.create_order(
            db, CreateWorkOrder(product_material_id=env['mat_fg'].id, bom_id=env['bom'].id, routing_id=env['rt'].id, planned_quantity=Decimal('20'))
        )
        await production_service.release_order(db, wo.id)
        await production_service.start_order(db, wo.id)
        op_stamp = next(o for o in wo.operations if o.operation_code_snapshot == 'OP-STAMP')
        op_asm = next(o for o in wo.operations if o.operation_code_snapshot == 'OP-ASM')
        req_alu = next(r for r in wo.requirements if r.material_code_snapshot == 'RM-ALU')

        slot1 = await feeding_service.create_slot(db, CreateFeederSlotInput(
            workstation_id=env['ws1'].id, slot_code='S-ALU-1', slot_name='铝卷放卷轴',
            equipment_id=env['eq1'].id, allowed_material_id=env['mat_alu'].id,
            allow_multiple_lots=True, shortage_policy=FeedingShortagePolicy.STRICT, low_stock_threshold=Decimal('10'),
        ))
        slot2 = await feeding_service.create_slot(db, CreateFeederSlotInput(
            workstation_id=env['ws2'].id, slot_code='S-VALVE-1', slot_name='防爆阀槽',
            allow_multiple_lots=True, shortage_policy=FeedingShortagePolicy.STRICT,
        ))
        slot_single = await feeding_service.create_slot(db, CreateFeederSlotInput(
            workstation_id=env['ws1'].id, slot_code='S-SINGLE', slot_name='单卷槽',
            allow_multiple_lots=False,
        ))

        iss = await production_service.issue_material(db, CreateMaterialIssue(
            work_order_id=wo.id,
            lines=[
                MaterialIssueLineConfig(requirement_id=req_alu.id, lot_id=env['lot_a'].id, warehouse_id=env['wh_raw'].id, location_id=env['loc_raw'].id, quantity=Decimal('12')),
                MaterialIssueLineConfig(requirement_id=req_alu.id, lot_id=env['lot_b'].id, warehouse_id=env['wh_raw'].id, location_id=env['loc_raw'].id, quantity=Decimal('8')),
            ],
        ))
        il_a, il_b = iss.lines[0], iss.lines[1]

        # ACC-FEED-01: 6-gate precheck blocks
        # (1) Wrong operation BOM
        p1 = await feeding_service.precheck(db, FeedingPrecheckInput(
            workstation_id=env['ws2'].id, feeder_slot_id=slot2.id, work_order_id=wo.id,
            work_order_operation_id=op_asm.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('5'), issue_line_id=il_a.id,
        ))
        assert not p1.passed and p1.error_code == 'FEEDING_OPERATION_BOM_MISMATCH'

        # (2) Unapproved substitute
        p2 = await feeding_service.precheck(db, FeedingPrecheckInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot_single.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_sub'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('5'), issue_line_id=il_a.id,
        ))
        assert not p2.passed and p2.error_code == 'FEEDING_SUBSTITUTE_NOT_APPROVED'

        # (3) Expired & Hold lots
        p3_exp = await feeding_service.precheck(db, FeedingPrecheckInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('5'), issue_line_id=il_a.id, lot_id=env['lot_exp'].id,
        ))
        assert not p3_exp.passed and p3_exp.error_code == 'FEEDING_LOT_EXPIRED'
        p3_hold = await feeding_service.precheck(db, FeedingPrecheckInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('5'), issue_line_id=il_a.id, lot_id=env['lot_hold'].id,
        ))
        assert not p3_hold.passed and p3_hold.error_code == 'FEEDING_LOT_ON_HOLD'

        # (4) Exceeds available issue line
        p4 = await feeding_service.precheck(db, FeedingPrecheckInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('99'), issue_line_id=il_a.id,
        ))
        assert not p4.passed and p4.error_code == 'FEEDING_QTY_EXCEEDS_AVAILABLE_SOURCE'

        # (5) Restricted slot material
        p5 = await feeding_service.precheck(db, FeedingPrecheckInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_valve'].id,
            source_mode=FeedingSourceMode.LINE_SIDE_STOCK, loaded_quantity=Decimal('5'), line_side_location_id=env['ls_loc'].id,
        ))
        assert not p5.passed and p5.error_code == 'FEEDING_SLOT_MATERIAL_RESTRICTED'

        # Mount coil A (12, ACTIVE) and coil B (8, QUEUED)
        fd_a = await feeding_service.load(db, LoadFeedingInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('12'), issue_line_id=il_a.id,
            carrier_barcode='COIL-A-001', idempotency_key='LOAD-COIL-A',
        ))
        assert fd_a.status == StationFeedingStatus.ACTIVE
        # (6) Duplicate carrier barcode blocked
        with pytest.raises(errors.ConflictError, match='FEEDING_CARRIER_ALREADY_MOUNTED'):
            await feeding_service.load(db, LoadFeedingInput(
                workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
                work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
                source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('1'), issue_line_id=il_b.id,
                carrier_barcode='COIL-A-001',
            ))

        fd_b = await feeding_service.load(db, LoadFeedingInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('8'), issue_line_id=il_b.id,
            carrier_barcode='COIL-B-001',
        ))
        assert fd_b.status == StationFeedingStatus.QUEUED

        # Verify IoT count pulse triggers deduplicated low-stock Andon without altering feeding remaining
        ep = await iot_device_service.create_endpoint(db, CreateIotEndpointInput(
            equipment_id=env['eq1'].id, endpoint_code='EP-PRESS-1', endpoint_name='冲床计数',
        ))
        now_ts = timezone.now()
        await iot_device_service.ingest_event(db, IngestIotEventInput(
            endpoint_id=ep.id, source_event_id='PULSE-1', event_type='COUNT',
            device_time=now_ts, raw_payload={'value': 5}, work_order_id=wo.id,
        ))
        await iot_device_service.ingest_event(db, IngestIotEventInput(
            endpoint_id=ep.id, source_event_id='PULSE-2', event_type='COUNT',
            device_time=now_ts, raw_payload={'value': 5}, work_order_id=wo.id,
        ))
        fd_a_check = raw_db.scalar(select(StationMaterialFeeding).where(StationMaterialFeeding.id == fd_a.id))
        assert fd_a_check.remaining_quantity == Decimal('12')  # IoT NEVER deducts stock!
        andons = raw_db.scalars(select(ProductionAndonEvent).where(
            ProductionAndonEvent.event_type == AndonEventType.MATERIAL_SHORTAGE,
            ProductionAndonEvent.work_order_id == wo.id,
        )).all()
        assert len(andons) == 1  # deduplicated

        # ACC-FEED-02: Start & complete OP-STAMP for 15 good -> FIFO consumes all 12 of coil A + 3 of coil B
        exec1 = await production_execution_service.start(db, wo.id, op_stamp.id, StartProductionExecution())
        await production_execution_service.complete(db, exec1.id, CompleteProductionExecution(
            good_quantity=Decimal('15'), workstation_id=env['ws1'].id,
        ))
        fa_after = raw_db.scalar(select(StationMaterialFeeding).where(StationMaterialFeeding.id == fd_a.id))
        fb_after = raw_db.scalar(select(StationMaterialFeeding).where(StationMaterialFeeding.id == fd_b.id))
        assert fa_after.status == StationFeedingStatus.DEPLETED and fa_after.remaining_quantity == Decimal('0')
        assert fb_after.status == StationFeedingStatus.ACTIVE and fb_after.remaining_quantity == Decimal('5')
        assert fa_after.loaded_quantity == fa_after.consumed_quantity + fa_after.unloaded_quantity + fa_after.remaining_quantity
        assert fb_after.loaded_quantity == fb_after.consumed_quantity + fb_after.unloaded_quantity + fb_after.remaining_quantity
        # Check no duplicate 261 posted for ISSUE_LINE
        feed261_alu = raw_db.scalars(select(KernelStockWipLedger).where(
            KernelStockWipLedger.movement_type_code == '261',
            KernelStockWipLedger.material_code == 'RM-ALU',
            KernelStockWipLedger.reason_code == 'AUTO_FEEDING_CONSUME',
        )).all()
        assert len(feed261_alu) == 0

        # Finish remaining 5 on OP-STAMP
        exec1b = await production_execution_service.start(db, wo.id, op_stamp.id, StartProductionExecution())
        await production_execution_service.complete(db, exec1b.id, CompleteProductionExecution(
            good_quantity=Decimal('5'), workstation_id=env['ws1'].id,
        ))

        # ACC-FEED-03: OP-ASM uses BACKFLUSH_OP without mounting valve (must pass lot via component_lots)
        exec2 = await production_execution_service.start(db, wo.id, op_asm.id, StartProductionExecution())
        await production_execution_service.complete(db, exec2.id, CompleteProductionExecution(
            good_quantity=Decimal('20'), workstation_id=env['ws2'].id,
            component_lots={'CMP-VALVE': 'LOT-VALVE-1'},
        ))
        valve_261 = raw_db.scalars(select(KernelStockWipLedger).where(
            KernelStockWipLedger.movement_type_code == '261',
            KernelStockWipLedger.material_code == 'CMP-VALVE',
        )).all()
        assert sum(Decimal(str(x.quantity)) for x in valve_261) == Decimal('20')

        # Final completion report: triggers BACKFLUSH_COMPLETE (seal=40) and MUST NOT double-backflush valve
        await production_service.report_completion(db, CreateProductionReport(
            work_order_id=wo.id, good_quantity=Decimal('20'),
            warehouse_id=env['wh_fg'].id, location_id=env['loc_fg'].id,
        ))
        valve_261_after = raw_db.scalars(select(KernelStockWipLedger).where(
            KernelStockWipLedger.movement_type_code == '261',
            KernelStockWipLedger.material_code == 'CMP-VALVE',
        )).all()
        seal_261 = raw_db.scalars(select(KernelStockWipLedger).where(
            KernelStockWipLedger.movement_type_code == '261',
            KernelStockWipLedger.material_code == 'CMP-SEAL',
        )).all()
        assert sum(Decimal(str(x.quantity)) for x in valve_261_after) == Decimal('20')  # NO double backflush!
        assert sum(Decimal(str(x.quantity)) for x in seal_261) == Decimal('40')

        # Verify journal balanced
        journals = raw_db.scalars(select(KernelUniversalJournal)).all()
        assert sum(Decimal(str(j.debit_amount)) for j in journals) == sum(Decimal(str(j.credit_amount)) for j in journals)

        # ACC-FEED-05: Unload (262) + Splice + Cross-WO Transfer (262 + 261)
        wo2 = await production_service.create_order(
            db, CreateWorkOrder(product_material_id=env['mat_fg'].id, bom_id=env['bom'].id, routing_id=env['rt'].id, planned_quantity=Decimal('10'))
        )
        await production_service.release_order(db, wo2.id)
        await production_service.start_order(db, wo2.id)
        wo3 = await production_service.create_order(
            db, CreateWorkOrder(product_material_id=env['mat_fg'].id, bom_id=env['bom'].id, routing_id=env['rt'].id, planned_quantity=Decimal('10'))
        )
        await production_service.release_order(db, wo3.id)
        await production_service.start_order(db, wo3.id)

        wo2_op1 = next(o for o in wo2.operations if o.operation_code_snapshot == 'OP-STAMP')
        wo2_req_alu = next(r for r in wo2.requirements if r.material_code_snapshot == 'RM-ALU')
        wo3_op1 = next(o for o in wo3.operations if o.operation_code_snapshot == 'OP-STAMP')
        wo3_req_alu = next(r for r in wo3.requirements if r.material_code_snapshot == 'RM-ALU')

        iss2 = await production_service.issue_material(db, CreateMaterialIssue(
            work_order_id=wo2.id,
            lines=[MaterialIssueLineConfig(requirement_id=wo2_req_alu.id, lot_id=env['lot_a'].id, warehouse_id=env['wh_raw'].id, location_id=env['loc_raw'].id, quantity=Decimal('10'))],
        ))
        fd2 = await feeding_service.load(db, LoadFeedingInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot1.id, work_order_id=wo2.id,
            work_order_operation_id=wo2_op1.id, requirement_id=wo2_req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('10'), issue_line_id=iss2.lines[0].id,
            carrier_barcode='COIL-XFER-1',
        ))
        # Unload 2 back with 262 return doc
        fd2_u = await feeding_service.unload(db, fd2.id, UnloadFeedingInput(unload_quantity=Decimal('2'), create_return_doc=True))
        assert fd2_u.remaining_quantity == Decimal('8')
        # Cross-WO transfer remaining 8 from wo2 -> wo3 (MUST generate 262 + 261)
        xfer = await feeding_service.transfer(db, fd2.id, TransferFeedingInput(
            target_workstation_id=env['ws1'].id, target_feeder_slot_id=slot1.id,
            target_work_order_id=wo3.id, target_work_order_operation_id=wo3_op1.id,
            target_requirement_id=wo3_req_alu.id, transfer_quantity=Decimal('8'),
        ))
        assert xfer.return_no is not None and xfer.issue_no is not None
        assert xfer.source_feeding.status == StationFeedingStatus.UNLOADED
        assert xfer.target_feeding.remaining_quantity == Decimal('8')

        # Splice on wo3
        iss3 = await production_service.issue_material(db, CreateMaterialIssue(
            work_order_id=wo3.id,
            lines=[MaterialIssueLineConfig(requirement_id=wo3_req_alu.id, lot_id=env['lot_b'].id, warehouse_id=env['wh_raw'].id, location_id=env['loc_raw'].id, quantity=Decimal('2'))],
        ))
        spliced = await feeding_service.splice(db, xfer.target_feeding.id, SpliceFeedingInput(
            residual_action=SpliceResidualAction.SCRAP,
            new_material_id=env['mat_alu'].id,
            new_source_mode=FeedingSourceMode.ISSUE_LINE,
            new_loaded_quantity=Decimal('2'),
            new_issue_line_id=iss3.lines[0].id,
            new_carrier_barcode='COIL-NEW-SPLICE',
        ))
        assert spliced.status == StationFeedingStatus.ACTIVE
        spliced_txs = raw_db.scalars(select(FeedingTransaction).where(FeedingTransaction.tx_type == FeedingTxType.SPLICE)).all()
        assert len(spliced_txs) == 2

        # Final journal balance check
        journals2 = raw_db.scalars(select(KernelUniversalJournal)).all()
        dr = sum(Decimal(str(j.debit_amount)) for j in journals2)
        cr = sum(Decimal(str(j.credit_amount)) for j in journals2)
        assert dr == cr

    asyncio.run(run())


def test_acc_feed_04_substitute_feeding_and_line_side_no_double_backflush():
    async def run():
        raw_db = _make_memory_db()
        db = _SyncAsAsyncSession(raw_db)
        env = await _seed_base(db)

        with patch.object(SubstituteMaterialService, '_operator_id', return_value=1):
            rule = await substitute_service.create_rule(db, CreateSubstituteRuleInput(
                product_material_id=env['mat_fg'].id,
                original_material_id=env['mat_alu'].id,
                substitute_material_id=env['mat_sub'].id,
                conversion_ratio=Decimal('2'),  # 2 sub per 1 orig
                priority=1,
            ))
            await substitute_service.submit_rule(db, rule.id)
        with patch.object(SubstituteMaterialService, '_operator_id', return_value=2):
            await substitute_service.approve_rule(db, rule.id, ApproveSubstituteRuleInput(approved=True, notes='Approved for feeding'))

        wo = await production_service.create_order(
            db, CreateWorkOrder(product_material_id=env['mat_fg'].id, bom_id=env['bom'].id, routing_id=env['rt'].id, planned_quantity=Decimal('10'))
        )
        await production_service.release_order(db, wo.id)
        await production_service.start_order(db, wo.id)
        op_stamp = next(o for o in wo.operations if o.operation_code_snapshot == 'OP-STAMP')
        op_asm = next(o for o in wo.operations if o.operation_code_snapshot == 'OP-ASM')
        req_alu = next(r for r in wo.requirements if r.material_code_snapshot == 'RM-ALU')
        req_valve = next(r for r in wo.requirements if r.material_code_snapshot == 'CMP-VALVE')

        with patch.object(SubstituteMaterialService, '_operator_id', return_value=1):
            sub_app = await substitute_service.freeze_for_work_order(
                db,
                wo.id,
                FreezeWorkOrderSubstituteInput(
                    requirement_id=req_alu.id,
                    rule_id=rule.id,
                    approved_original_quantity=Decimal('10'),
                    reason='Main coil shortage',
                ),
            )

        iss = await production_service.issue_material(db, CreateMaterialIssue(
            work_order_id=wo.id,
            lines=[MaterialIssueLineConfig(
                requirement_id=req_alu.id, lot_id=env['lot_sub'].id,
                warehouse_id=env['wh_raw'].id, location_id=env['loc_raw'].id,
                quantity=Decimal('20'), substitute_approval_id=sub_app.id,
            )],
        ))

        slot_sub = await feeding_service.create_slot(db, CreateFeederSlotInput(
            workstation_id=env['ws1'].id, slot_code='S-SUB', slot_name='替代料放卷轴',
        ))
        slot_valve = await feeding_service.create_slot(db, CreateFeederSlotInput(
            workstation_id=env['ws2'].id, slot_code='S-V', slot_name='防爆阀料槽',
        ))

        fd_sub = await feeding_service.load(db, LoadFeedingInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot_sub.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_sub'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('20'),
            issue_line_id=iss.lines[0].id, substitute_approval_id=sub_app.id, carrier_barcode='SUB-COIL-1',
        ))
        fd_v = await feeding_service.load(db, LoadFeedingInput(
            workstation_id=env['ws2'].id, feeder_slot_id=slot_valve.id, work_order_id=wo.id,
            work_order_operation_id=op_asm.id, requirement_id=req_valve.id, material_id=env['mat_valve'].id,
            source_mode=FeedingSourceMode.LINE_SIDE_STOCK, loaded_quantity=Decimal('10'),
            line_side_location_id=env['ls_loc'].id, lot_id=env['lot_valve'].id, carrier_barcode='VALVE-BIN-1',
        ))
        assert fd_v.source_mode == FeedingSourceMode.LINE_SIDE_STOCK

        # Complete OP-STAMP (10 good -> consumes 20 substitute via ratio 2)
        ex1 = await production_execution_service.start(db, wo.id, op_stamp.id, StartProductionExecution())
        await production_execution_service.complete(db, ex1.id, CompleteProductionExecution(good_quantity=Decimal('10'), workstation_id=env['ws1'].id))
        cons = raw_db.scalar(select(MaterialConsumption).where(MaterialConsumption.feeding_id == fd_sub.id))
        assert cons is not None and cons.material_id == env['mat_sub'].id and cons.quantity == Decimal('20')

        # Complete OP-ASM (10 good -> consumes 10 valve from LINE_SIDE_STOCK feeding, posting ONE 261)
        ex2 = await production_execution_service.start(db, wo.id, op_asm.id, StartProductionExecution())
        await production_execution_service.complete(db, ex2.id, CompleteProductionExecution(good_quantity=Decimal('10'), workstation_id=env['ws2'].id))
        valve_261 = raw_db.scalars(select(KernelStockWipLedger).where(
            KernelStockWipLedger.movement_type_code == '261',
            KernelStockWipLedger.material_code == 'CMP-VALVE',
        )).all()
        assert len(valve_261) == 1 and valve_261[0].quantity == Decimal('10') and valve_261[0].lot_no == 'LOT-VALVE-1'

        # Gate 2 positive-adjust guard blocks exceeding approved substitute quota (20); non-substitute adjust works
        with pytest.raises(errors.ConflictError, match='FEEDING_SUBSTITUTE_QUOTA_EXCEEDED'):
            await feeding_service.adjust(db, fd_sub.id, AdjustFeedingInput(quantity_delta=Decimal('1'), reason_code='COUNT_GAIN'))
        adj_fd = await feeding_service.adjust(db, fd_v.id, AdjustFeedingInput(quantity_delta=Decimal('1'), reason_code='COUNT_GAIN'))
        assert adj_fd.remaining_quantity == Decimal('1')

        # Report completion: must NOT double-post valve 261; must keep journal balanced
        await production_service.report_completion(db, CreateProductionReport(
            work_order_id=wo.id, good_quantity=Decimal('10'),
            warehouse_id=env['wh_fg'].id, location_id=env['loc_fg'].id,
        ))
        valve_261_after = raw_db.scalars(select(KernelStockWipLedger).where(
            KernelStockWipLedger.movement_type_code == '261',
            KernelStockWipLedger.material_code == 'CMP-VALVE',
        )).all()
        assert len(valve_261_after) == 1

        journals = raw_db.scalars(select(KernelUniversalJournal)).all()
        assert sum(Decimal(str(j.debit_amount)) for j in journals) == sum(Decimal(str(j.credit_amount)) for j in journals)

    asyncio.run(run())


def test_review_fixes_mounted_return_guard_and_maintenance_parse() -> None:
    from backend.plugin.maintenance.service.maintenance_service import parse_json_list
    from backend.plugin.production.schema.production import CreateMaterialReturn, MaterialReturnLineConfig

    assert parse_json_list('["点检气压", "清洁模具"]') == ['点检气压', '清洁模具']
    assert parse_json_list('[]') == []
    assert parse_json_list(None) == []

    async def run() -> None:
        raw_db = _make_memory_db()
        db = _SyncAsAsyncSession(raw_db)
        env = await _seed_base(db)

        wo = await production_service.create_order(
            db, CreateWorkOrder(product_material_id=env['mat_fg'].id, bom_id=env['bom'].id, routing_id=env['rt'].id, planned_quantity=Decimal('10'))
        )
        await production_service.release_order(db, wo.id)
        await production_service.start_order(db, wo.id)
        op_stamp = next(o for o in wo.operations if o.operation_code_snapshot == 'OP-STAMP')
        req_alu = next(r for r in wo.requirements if r.material_code_snapshot == 'RM-ALU')
        slot = await feeding_service.create_slot(db, CreateFeederSlotInput(
            workstation_id=env['ws1'].id, slot_code='S-RET-GUARD', slot_name='退料保护槽',
        ))
        iss = await production_service.issue_material(db, CreateMaterialIssue(
            work_order_id=wo.id,
            lines=[MaterialIssueLineConfig(requirement_id=req_alu.id, lot_id=env['lot_a'].id, warehouse_id=env['wh_raw'].id, location_id=env['loc_raw'].id, quantity=Decimal('10'))],
        ))
        await feeding_service.load(db, LoadFeedingInput(
            workstation_id=env['ws1'].id, feeder_slot_id=slot.id, work_order_id=wo.id,
            work_order_operation_id=op_stamp.id, requirement_id=req_alu.id, material_id=env['mat_alu'].id,
            source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('8'), issue_line_id=iss.lines[0].id,
            carrier_barcode='GUARD-COIL-1',
        ))
        with pytest.raises(errors.ConflictError, match='RETURN_EXCEEDS_UNMOUNTED_ISSUE_LINE'):
            await production_service.return_material(db, CreateMaterialReturn(
                work_order_id=wo.id,
                lines=[MaterialReturnLineConfig(issue_line_id=iss.lines[0].id, quantity=Decimal('5'))],
            ))

    asyncio.run(run())
