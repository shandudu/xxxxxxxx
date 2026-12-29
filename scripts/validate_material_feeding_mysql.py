"""Validate shopfloor material feeding 6-gate error-proofing, FIFO consumption, BACKFLUSH_OP integration, unload 262, cross-WO transfer 262+261, and erp_kernel balance on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from backend.database.db import async_db_session
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.equipment.enums import EquipmentType
from backend.plugin.equipment.model import Equipment, EquipmentCategory
from backend.plugin.erp_kernel.enums import IssueMode, LocationKind, ShortagePolicy
from backend.plugin.erp_kernel.model import (
    KernelBackflushProfile,
    KernelStockWipLedger,
    KernelUniversalJournal,
)
from backend.plugin.erp_kernel.schema.erp_kernel import BootstrapDiscreteDemoRequest, PostMovementRequest
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as ksvc
from backend.plugin.inventory.model.inventory import InventoryBalance
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.operation_material.enums import OperationMaterialPlanStatus
from backend.plugin.operation_material.model import OperationMaterialPlan, OperationMaterialRequirement
from backend.plugin.production.enums import (
    FeedingShortagePolicy,
    FeedingSourceMode,
    StationFeedingStatus,
)
from backend.plugin.production.model import MaterialConsumption
from backend.plugin.production.schema.execution import (
    CompleteProductionExecution,
    StartProductionExecution,
)
from backend.plugin.production.schema.feeding import (
    CreateFeederSlotInput,
    FeedingPrecheckInput,
    LoadFeedingInput,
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
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.scheduling.model import Workstation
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
                        company_code=f'FD-{suf}', plant_code=f'FP-{suf}', seed_initial_stock=False
                    ),
                )
                org_id = boot.org.id
                sup_loc = await ksvc._get_or_create_location(
                    db, org_id, 'VIRT-SUPPLIER', '外部供应商虚拟位', LocationKind.SUPPLIER_EXTERNAL.value, allow_negative=True
                )
                ls_loc = await ksvc._get_or_create_location(
                    db, org_id, f'LS-{suf}', '产线线边仓', LocationKind.LINE_SIDE.value, allow_negative=False
                )
                wh_raw_loc = await ksvc._get_or_create_location(
                    db, org_id, f'WR-{suf}', '原料仓', LocationKind.STORAGE.value, allow_negative=False
                )

                u = UnitOfMeasure(unit_code=f'U{suf}', unit_name='件')
                cat = MaterialCategory(category_code=f'MC{suf}', category_name='结构件')
                eq_cat = EquipmentCategory(category_code=f'EC{suf}', category_name='冲压设备')
                wh_raw = Warehouse(warehouse_code=f'WR-{suf}', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
                wh_fg = Warehouse(warehouse_code=f'WF-{suf}', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
                wc1 = WorkCenter(work_center_code=f'WC1-{suf}', work_center_name='冲压中心')
                wc2 = WorkCenter(work_center_code=f'WC2-{suf}', work_center_name='装配中心')
                op1 = Operation(operation_code=f'OP1-{suf}', operation_name='冲压')
                op2 = Operation(operation_code=f'OP2-{suf}', operation_name='装配')
                db.add_all([u, cat, eq_cat, wh_raw, wh_fg, wc1, wc2, op1, op2])
                await db.flush()

                ar = Area(warehouse_id=wh_raw.id, area_code=f'AR-{suf}', area_name='原料区')
                af = Area(warehouse_id=wh_fg.id, area_code=f'AF-{suf}', area_name='成品区')
                db.add_all([ar, af])
                await db.flush()
                loc_raw = Location(warehouse_id=wh_raw.id, area_id=ar.id, location_code=f'LR-{suf}', location_name='原料位', location_type=LocationType.BIN, storage_enabled=True)
                loc_fg = Location(warehouse_id=wh_fg.id, area_id=af.id, location_code=f'LF-{suf}', location_name='成品位', location_type=LocationType.BIN, storage_enabled=True)
                eq1 = Equipment(equipment_code=f'EQ-{suf}', equipment_name='冲床', category_id=eq_cat.id, equipment_type=EquipmentType.PRODUCTION, production_enabled=True)
                db.add_all([loc_raw, loc_fg, eq1])
                await db.flush()

                ws1 = Workstation(workstation_code=f'WS1-{suf}', workstation_name='冲压工位', work_center_id=wc1.id, equipment_id=eq1.id)
                ws2 = Workstation(workstation_code=f'WS2-{suf}', workstation_name='装配工位', work_center_id=wc2.id)
                mat_fg = Material(material_code=f'FG-{suf}', material_name='顶盖', category_id=cat.id, base_unit_id=u.id, material_type='FINISHED_PRODUCT', producible=True, sellable=True, batch_control=False)
                mat_alu = Material(material_code=f'ALU-{suf}', material_name='铝卷', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=True)
                mat_valve = Material(material_code=f'VLV-{suf}', material_name='防爆阀', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=True)
                mat_seal = Material(material_code=f'SL-{suf}', material_name='密封圈', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', purchasable=True, batch_control=False)
                db.add_all([ws1, ws2, mat_fg, mat_alu, mat_valve, mat_seal])
                await db.flush()

                lot_a = MaterialLot(lot_no=f'LA-{suf}', material_id=mat_alu.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
                lot_b = MaterialLot(lot_no=f'LB-{suf}', material_id=mat_alu.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
                lot_v = MaterialLot(lot_no=f'LV-{suf}', material_id=mat_valve.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=now + timedelta(days=90))
                db.add_all([lot_a, lot_b, lot_v])
                await db.flush()

                bom = Bom(bom_code=f'BOM-{suf}', product_material_id=mat_fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE, is_default=True)
                rt = Routing(routing_code=f'RT-{suf}', routing_name='工艺', product_material_id=mat_fg.id, routing_version='V1', status=RoutingStatus.ACTIVE, is_default=True)
                db.add_all([bom, rt])
                await db.flush()
                bi_a = BomItem(bom_id=bom.id, line_no=1, component_material_id=mat_alu.id, quantity=Decimal('1'), unit_id=u.id)
                bi_v = BomItem(bom_id=bom.id, line_no=2, component_material_id=mat_valve.id, quantity=Decimal('1'), unit_id=u.id)
                bi_s = BomItem(bom_id=bom.id, line_no=3, component_material_id=mat_seal.id, quantity=Decimal('2'), unit_id=u.id)
                ro1 = RoutingOperation(routing_id=rt.id, sequence_no=10, operation_id=op1.id, work_center_id=wc1.id)
                ro2 = RoutingOperation(routing_id=rt.id, sequence_no=20, operation_id=op2.id, work_center_id=wc2.id)
                db.add_all([bi_a, bi_v, bi_s, ro1, ro2])
                await db.flush()
                omp = OperationMaterialPlan(plan_code=f'OMP-{suf}', bom_id=bom.id, routing_id=rt.id, status=OperationMaterialPlanStatus.ACTIVE)
                db.add(omp)
                await db.flush()
                db.add_all([
                    OperationMaterialRequirement(plan_id=omp.id, bom_item_id=bi_a.id, routing_operation_id=ro1.id, quantity=Decimal('1')),
                    OperationMaterialRequirement(plan_id=omp.id, bom_item_id=bi_v.id, routing_operation_id=ro2.id, quantity=Decimal('1')),
                    OperationMaterialRequirement(plan_id=omp.id, bom_item_id=bi_s.id, routing_operation_id=ro2.id, quantity=Decimal('2')),
                ])
                await db.flush()

                db.add_all([
                    InventoryBalance(
                        balance_key=f'{mat_alu.id}:{lot_a.id}:{wh_raw.id}:{loc_raw.id}',
                        material_id=mat_alu.id, lot_id=lot_a.id,
                        warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('100'),
                    ),
                    InventoryBalance(
                        balance_key=f'{mat_alu.id}:{lot_b.id}:{wh_raw.id}:{loc_raw.id}',
                        material_id=mat_alu.id, lot_id=lot_b.id,
                        warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('100'),
                    ),
                ])
                for code, name, ln, qty, cost, to_ls in [
                    (mat_alu.material_code, '铝卷', lot_a.lot_no, Decimal('100'), Decimal('10'), False),
                    (mat_alu.material_code, '铝卷', lot_b.lot_no, Decimal('100'), Decimal('10'), False),
                    (mat_valve.material_code, '防爆阀', lot_v.lot_no, Decimal('100'), Decimal('2'), True),
                    (mat_seal.material_code, '密封圈', '', Decimal('200'), Decimal('0.5'), True),
                ]:
                    await ksvc.post_movement(db, PostMovementRequest(
                        org_id=org_id, business_date=now.date(), movement_type_code='101',
                        material_code=code, material_name=name, valuation_class='RAW',
                        from_location_id=sup_loc.id, to_location_id=wh_raw_loc.id,
                        quantity=qty, unit_cost=cost, lot_no=ln, idempotency_key=f'MFD101:{suf}:{code}:{ln}',
                    ))
                    if to_ls:
                        await ksvc.post_movement(db, PostMovementRequest(
                            org_id=org_id, business_date=now.date(), movement_type_code='311',
                            material_code=code, material_name=name, valuation_class='RAW',
                            from_location_id=wh_raw_loc.id, to_location_id=ls_loc.id,
                            quantity=qty, unit_cost=cost, lot_no=ln, idempotency_key=f'MFD311:{suf}:{code}:{ln}',
                        ))

                db.add_all([
                    KernelBackflushProfile(
                        org_id=org_id, product_code=mat_fg.material_code, product_name='顶盖',
                        component_code=mat_valve.material_code, component_name='防爆阀',
                        issue_mode=IssueMode.BACKFLUSH_OP.value, qty_per_unit=Decimal('1'),
                        valuation_class='RAW', standard_unit_cost=Decimal('2'),
                        shortage_policy=ShortagePolicy.STRICT.value, line_side_location_id=ls_loc.id,
                        operation_code=op2.operation_code, require_lot_binding=True,
                    ),
                    KernelBackflushProfile(
                        org_id=org_id, product_code=mat_fg.material_code, product_name='顶盖',
                        component_code=mat_seal.material_code, component_name='密封圈',
                        issue_mode=IssueMode.BACKFLUSH_COMPLETE.value, qty_per_unit=Decimal('2'),
                        valuation_class='RAW', standard_unit_cost=Decimal('0.5'),
                        shortage_policy=ShortagePolicy.STRICT.value, line_side_location_id=ls_loc.id,
                    ),
                ])
                await db.flush()

                wo = await production_service.create_order(db, CreateWorkOrder(
                    product_material_id=mat_fg.id, bom_id=bom.id, routing_id=rt.id, planned_quantity=Decimal('10'),
                ))
                await production_service.release_order(db, wo.id)
                await production_service.start_order(db, wo.id)
                w_op1 = next(o for o in wo.operations if o.operation_code_snapshot == op1.operation_code)
                w_op2 = next(o for o in wo.operations if o.operation_code_snapshot == op2.operation_code)
                r_alu = next(r for r in wo.requirements if r.material_code_snapshot == mat_alu.material_code)

                slot1 = await feeding_service.create_slot(db, CreateFeederSlotInput(
                    workstation_id=ws1.id, slot_code=f'S1-{suf}', slot_name='铝卷槽',
                    equipment_id=eq1.id, allowed_material_id=mat_alu.id,
                    shortage_policy=FeedingShortagePolicy.STRICT, low_stock_threshold=Decimal('3'),
                ))
                iss = await production_service.issue_material(db, CreateMaterialIssue(
                    work_order_id=wo.id,
                    lines=[
                        MaterialIssueLineConfig(requirement_id=r_alu.id, lot_id=lot_a.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('6')),
                        MaterialIssueLineConfig(requirement_id=r_alu.id, lot_id=lot_b.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('4')),
                    ],
                ))

                # Gate check: wrong op blocked
                pc = await feeding_service.precheck(db, FeedingPrecheckInput(
                    workstation_id=ws2.id, feeder_slot_id=slot1.id, work_order_id=wo.id,
                    work_order_operation_id=w_op2.id, requirement_id=r_alu.id, material_id=mat_alu.id,
                    source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('1'), issue_line_id=iss.lines[0].id,
                ))
                assert not pc.passed

                fa = await feeding_service.load(db, LoadFeedingInput(
                    workstation_id=ws1.id, feeder_slot_id=slot1.id, work_order_id=wo.id,
                    work_order_operation_id=w_op1.id, requirement_id=r_alu.id, material_id=mat_alu.id,
                    source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('6'), issue_line_id=iss.lines[0].id,
                    carrier_barcode=f'CA-{suf}',
                ))
                fb = await feeding_service.load(db, LoadFeedingInput(
                    workstation_id=ws1.id, feeder_slot_id=slot1.id, work_order_id=wo.id,
                    work_order_operation_id=w_op1.id, requirement_id=r_alu.id, material_id=mat_alu.id,
                    source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('4'), issue_line_id=iss.lines[1].id,
                    carrier_barcode=f'CB-{suf}',
                ))
                assert fa.status == StationFeedingStatus.ACTIVE and fb.status == StationFeedingStatus.QUEUED

                ex1 = await production_execution_service.start(db, wo.id, w_op1.id, StartProductionExecution())
                await production_execution_service.complete(db, ex1.id, CompleteProductionExecution(good_quantity=Decimal('10'), workstation_id=ws1.id))
                cons_rows = (await db.scalars(select(MaterialConsumption).where(MaterialConsumption.execution_id == ex1.id))).all()
                assert len(cons_rows) == 2

                ex2 = await production_execution_service.start(db, wo.id, w_op2.id, StartProductionExecution())
                await production_execution_service.complete(db, ex2.id, CompleteProductionExecution(
                    good_quantity=Decimal('10'), workstation_id=ws2.id, component_lots={mat_valve.material_code: lot_v.lot_no},
                ))
                await production_service.report_completion(db, CreateProductionReport(
                    work_order_id=wo.id, good_quantity=Decimal('10'), warehouse_id=wh_fg.id, location_id=loc_fg.id,
                ))

                v261 = (await db.scalars(select(KernelStockWipLedger).where(
                    KernelStockWipLedger.org_id == org_id,
                    KernelStockWipLedger.movement_type_code == '261',
                    KernelStockWipLedger.material_code == mat_valve.material_code,
                ))).all()
                assert sum(Decimal(str(x.quantity)) for x in v261) == Decimal('10')

                # Cross-WO transfer 262 + 261
                wo2 = await production_service.create_order(db, CreateWorkOrder(product_material_id=mat_fg.id, bom_id=bom.id, routing_id=rt.id, planned_quantity=Decimal('5')))
                wo3 = await production_service.create_order(db, CreateWorkOrder(product_material_id=mat_fg.id, bom_id=bom.id, routing_id=rt.id, planned_quantity=Decimal('5')))
                for w in (wo2, wo3):
                    await production_service.release_order(db, w.id)
                    await production_service.start_order(db, w.id)
                w2_op1 = next(o for o in wo2.operations if o.operation_code_snapshot == op1.operation_code)
                w2_r = next(r for r in wo2.requirements if r.material_code_snapshot == mat_alu.material_code)
                w3_op1 = next(o for o in wo3.operations if o.operation_code_snapshot == op1.operation_code)
                w3_r = next(r for r in wo3.requirements if r.material_code_snapshot == mat_alu.material_code)
                iss2 = await production_service.issue_material(db, CreateMaterialIssue(
                    work_order_id=wo2.id,
                    lines=[MaterialIssueLineConfig(requirement_id=w2_r.id, lot_id=lot_a.id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('5'))],
                ))
                fd2 = await feeding_service.load(db, LoadFeedingInput(
                    workstation_id=ws1.id, feeder_slot_id=slot1.id, work_order_id=wo2.id,
                    work_order_operation_id=w2_op1.id, requirement_id=w2_r.id, material_id=mat_alu.id,
                    source_mode=FeedingSourceMode.ISSUE_LINE, loaded_quantity=Decimal('5'), issue_line_id=iss2.lines[0].id,
                    carrier_barcode=f'XF-{suf}',
                ))
                await feeding_service.unload(db, fd2.id, UnloadFeedingInput(unload_quantity=Decimal('1'), create_return_doc=True))
                xfer = await feeding_service.transfer(db, fd2.id, TransferFeedingInput(
                    target_workstation_id=ws1.id, target_feeder_slot_id=slot1.id,
                    target_work_order_id=wo3.id, target_work_order_operation_id=w3_op1.id,
                    target_requirement_id=w3_r.id, transfer_quantity=Decimal('4'),
                ))
                assert xfer.return_no and xfer.issue_no

                journals = (await db.scalars(select(KernelUniversalJournal).where(KernelUniversalJournal.org_id == org_id))).all()
                dr = sum(Decimal(str(j.debit_amount)) for j in journals)
                cr = sum(Decimal(str(j.credit_amount)) for j in journals)
                assert dr == cr, f'Unbalanced journal dr={dr} cr={cr}'

                print(f'FEEDING_MYSQL_OK org={org_id} cons={len(cons_rows)} xfer_ret={xfer.return_no} xfer_iss={xfer.issue_no} dr={dr:.2f}')
                raise _RollbackValidation()
        except _RollbackValidation:
            print('FEEDING_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
