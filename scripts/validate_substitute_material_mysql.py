"""Validate directional substitute approval, non-double-counted MRP relief, work-order freeze, actual issue + erp_kernel sync, and trace on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from backend.database.db import async_db_session
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.bom.schema.substitute import (
    ApproveSubstituteRuleInput,
    CreateSubstituteRuleInput,
    FreezeWorkOrderSubstituteInput,
)
from backend.plugin.bom.service.substitute_service import SubstituteMaterialService, substitute_service
from backend.plugin.erp_kernel.schema.erp_kernel import BootstrapDiscreteDemoRequest, PostMovementRequest
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as ksvc
from backend.plugin.inventory.model.inventory import InventoryBalance
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.planning.enums import MpsDemandType, MpsPlanStatus, MrpRunStatus
from backend.plugin.planning.model.planning import MpsDemand, MpsPlan, MrpRequirement, MrpRun
from backend.plugin.production.schema.execution import RecordMaterialConsumption, StartProductionExecution
from backend.plugin.production.schema.production import (
    CreateMaterialIssue,
    CreateProductionReport,
    CreateWorkOrder,
    MaterialIssueLineConfig,
)
from backend.plugin.production.service.execution_service import production_execution_service
from backend.plugin.production.service.production_service import production_service
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.trace.enums import LotStatus, LotType, QualityStatus
from backend.plugin.trace.model.trace import MaterialLot
from backend.plugin.warehouse.enums import LocationType, WarehouseType
from backend.plugin.warehouse.model.area import Area
from backend.plugin.warehouse.model.location import Location
from backend.plugin.warehouse.model.warehouse import Warehouse
from backend.utils.timezone import timezone


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    now = timezone.now()
    async with async_db_session() as db:
        try:
            async with db.begin():
                boot = await ksvc.bootstrap_discrete_demo(
                    db,
                    BootstrapDiscreteDemoRequest(
                        company_code=f'SB-{suf}', plant_code=f'SP-{suf}', seed_initial_stock=False
                    ),
                )
                org_id = boot.org.id

                unit = UnitOfMeasure(unit_code=f'U{suf}', unit_name='件')
                cat = MaterialCategory(category_code=f'MC{suf}', category_name='结构件')
                wh_raw = Warehouse(warehouse_code=f'WR-{suf}', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
                wh_fg = Warehouse(warehouse_code=f'WF-{suf}', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
                db.add_all([unit, cat, wh_raw, wh_fg])
                await db.flush()

                a1 = Area(warehouse_id=wh_raw.id, area_code=f'A1-{suf}', area_name='A1')
                a2 = Area(warehouse_id=wh_fg.id, area_code=f'A2-{suf}', area_name='A2')
                db.add_all([a1, a2])
                await db.flush()
                loc_raw = Location(warehouse_id=wh_raw.id, area_id=a1.id, location_code=f'LR-{suf}', location_name='LR', location_type=LocationType.BIN, storage_enabled=True)
                loc_fg = Location(warehouse_id=wh_fg.id, area_id=a2.id, location_code=f'LF-{suf}', location_name='LF', location_type=LocationType.BIN, storage_enabled=True)

                rm_a = Material(material_code=f'ORIG-{suf}', material_name='原材A', material_type='RAW_MATERIAL', category_id=cat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
                sub_b = Material(material_code=f'SUB-{suf}', material_name='替代料B', material_type='RAW_MATERIAL', category_id=cat.id, base_unit_id=unit.id, purchasable=True, producible=False, sellable=False)
                fg = Material(material_code=f'FG-{suf}', material_name='成品', material_type='FINISHED_PRODUCT', category_id=cat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True, batch_control=False, quality_inspection_required=False)
                op = Operation(operation_code=f'OP-{suf}', operation_name='装配')
                wc = WorkCenter(work_center_code=f'WC-{suf}', work_center_name='装配线')
                db.add_all([loc_raw, loc_fg, rm_a, sub_b, fg, op, wc])
                await db.flush()

                lot_pass = MaterialLot(lot_no=f'LOK-{suf}', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.PASS, status=LotStatus.ACTIVE, expiry_date=now + timedelta(days=30))
                lot_hold = MaterialLot(lot_no=f'LHD-{suf}', material_id=sub_b.id, lot_type=LotType.SUPPLIER, quality_status=QualityStatus.HOLD, status=LotStatus.ACTIVE, expiry_date=now + timedelta(days=30))
                db.add_all([lot_pass, lot_hold])
                await db.flush()
                db.add_all([
                    InventoryBalance(balance_key=f'{sub_b.id}:{lot_pass.id}:{wh_raw.id}:{loc_raw.id}', material_id=sub_b.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, lot_id=lot_pass.id, quantity=Decimal('100')),
                    InventoryBalance(balance_key=f'{sub_b.id}:{lot_hold.id}:{wh_raw.id}:{loc_raw.id}', material_id=sub_b.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, lot_id=lot_hold.id, quantity=Decimal('50')),
                ])

                sup_loc = await ksvc._get_or_create_location(db, org_id, 'VIRT-SUPPLIER', '供应商', 'SUPPLIER_EXTERNAL', allow_negative=True)
                wh_k_loc = await ksvc._get_or_create_location(db, org_id, wh_raw.warehouse_code, wh_raw.warehouse_name, 'STORAGE')
                await ksvc.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=org_id, business_date=date.today(), movement_type_code='101',
                        material_code=sub_b.material_code, material_name=sub_b.material_name, valuation_class='RAW',
                        from_location_id=sup_loc.id, to_location_id=wh_k_loc.id, quantity=Decimal('100'), unit_cost=Decimal('12'),
                        lot_no=lot_pass.lot_no, idempotency_key=f'SUB-INIT-{suf}',
                    ),
                )

                # Approve directional rule RM-A -> SUB-B (1:2) with SoD
                with patch.object(SubstituteMaterialService, '_operator_id', return_value=1):
                    rule = await substitute_service.create_rule(
                        db, CreateSubstituteRuleInput(original_material_id=rm_a.id, substitute_material_id=sub_b.id, conversion_ratio=Decimal('2'))
                    )
                    rule = await substitute_service.submit_rule(db, rule.id)
                with patch.object(SubstituteMaterialService, '_operator_id', return_value=2):
                    rule = await substitute_service.approve_rule(db, rule.id, ApproveSubstituteRuleInput(approved=True))

                # Non-double-counted MRP relief across 2 rows (40 + 30) with 100 usable PASS SUB-B
                plan = MpsPlan(plan_no=f'MPS-{suf}', plan_name='P', horizon_start=date.today(), horizon_end=date.today() + timedelta(days=30), status=MpsPlanStatus.CONFIRMED)
                db.add(plan)
                await db.flush()
                demand = MpsDemand(mps_plan_id=plan.id, line_no=1, material_id=fg.id, unit_id=unit.id, demand_date=date.today(), quantity=Decimal('100'), material_code_snapshot=fg.material_code, material_name_snapshot=fg.material_name, unit_code_snapshot=unit.unit_code, demand_type=MpsDemandType.MANUAL)
                mrp_run = MrpRun(run_no=f'MRP-{suf}', mps_plan_id=plan.id, status=MrpRunStatus.COMPLETED)
                db.add_all([demand, mrp_run])
                await db.flush()
                db.add_all([
                    MrpRequirement(mrp_run_id=mrp_run.id, sequence_no=1, mps_demand_id=demand.id, level_no=1, material_id=rm_a.id, requirement_date=date.today(), gross_requirement=Decimal('40'), net_requirement=Decimal('40'), uncovered_quantity=Decimal('40'), material_code_snapshot=rm_a.material_code, material_name_snapshot=rm_a.material_name, unit_code_snapshot=unit.unit_code, source_path='FG>A', parent_material_id=fg.id),
                    MrpRequirement(mrp_run_id=mrp_run.id, sequence_no=2, mps_demand_id=demand.id, level_no=1, material_id=rm_a.id, requirement_date=date.today() + timedelta(days=1), gross_requirement=Decimal('30'), net_requirement=Decimal('30'), uncovered_quantity=Decimal('30'), material_code_snapshot=rm_a.material_code, material_name_snapshot=rm_a.material_name, unit_code_snapshot=unit.unit_code, source_path='FG>A', parent_material_id=fg.id),
                ])
                await db.flush()
                relief = await substitute_service.simulate_mrp_relief(db, mrp_run.id)
                assert relief.total_relieved_original == Decimal('50.000000')
                assert relief.total_remaining_shortage == Decimal('20.000000')

                # Work order freeze -> issue 20 SUB-B -> consume -> report FG -> trace
                bom = Bom(bom_code=f'BOM-{suf}', product_material_id=fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE, is_default=True)
                routing = Routing(routing_code=f'RT-{suf}', routing_name='主工艺', product_material_id=fg.id, routing_version='V1', status=RoutingStatus.ACTIVE, is_default=True)
                db.add_all([bom, routing])
                await db.flush()
                db.add(BomItem(bom_id=bom.id, line_no=10, component_material_id=rm_a.id, unit_id=unit.id, quantity=Decimal('1')))
                db.add(RoutingOperation(routing_id=routing.id, sequence_no=10, operation_id=op.id, work_center_id=wc.id, operation_name_snapshot='装配'))
                await db.flush()

                wo = await production_service.create_order(db, CreateWorkOrder(product_material_id=fg.id, bom_id=bom.id, routing_id=routing.id, planned_quantity=Decimal('10')))
                wo = await production_service.release_order(db, wo.id)
                req_id = wo.requirements[0].id
                with patch.object(SubstituteMaterialService, '_operator_id', return_value=2):
                    app = await substitute_service.freeze_for_work_order(db, wo.id, FreezeWorkOrderSubstituteInput(requirement_id=req_id, rule_id=rule.id, approved_original_quantity=Decimal('10'), reason='MySQL实测替代'))

                issue = await production_service.issue_material(
                    db, CreateMaterialIssue(work_order_id=wo.id, lines=[MaterialIssueLineConfig(requirement_id=req_id, lot_id=lot_pass.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('20'), substitute_approval_id=app.id)])
                )
                exe = await production_execution_service.start(db, wo.id, wo.operations[0].id, StartProductionExecution())
                await production_execution_service.consume(db, exe.id, RecordMaterialConsumption(requirement_id=req_id, issue_line_id=issue.lines[0].id, quantity=Decimal('20')))
                await production_service.report_completion(db, CreateProductionReport(work_order_id=wo.id, good_quantity=Decimal('10'), warehouse_id=wh_fg.id, location_id=loc_fg.id, lot_no=f'FGL-{suf}', idempotency_key=f'RPT-{suf}'))

                trace = await substitute_service.work_order_substitute_trace(db, wo.id)
                assert trace.requirements[0].actual_materials[0].material_code == sub_b.material_code
                assert trace.requirements[0].actual_materials[0].consumed_quantity == Decimal('20.000000')
                assert trace.output_lots[0].lot_no == f'FGL-{suf}'
                print(
                    f'SUBSTITUTE_MYSQL_OK wo={wo.work_order_no} mrp_relieved={relief.total_relieved_original} '
                    f'actual_sub={sub_b.material_code} fg_lot={trace.output_lots[0].lot_no}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('SUBSTITUTE_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
