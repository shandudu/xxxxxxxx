"""Validate piece-level serial WIP anti-skip, 1:1 keypart binding, rework return, and genealogy on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from backend.database.db import async_db_session
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.enums import (
    KeypartBindingStatus,
    KeypartUnbindDisposition,
    WipSerialStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import WorkOrder, WorkOrderMaterialRequirement, WorkOrderOperation
from backend.plugin.production.schema.serial_wip import (
    BindKeypartInput,
    PassWipStationInput,
    RegisterWipSerialsInput,
    ReworkReturnInput,
    UnbindKeypartInput,
)
from backend.plugin.production.service.serial_wip_service import serial_wip_service
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.trace.model.trace import TraceRelation


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    async with async_db_session() as db:
        try:
            async with db.begin():
                u = UnitOfMeasure(unit_code=f'U{suf}', unit_name='件')
                cat = MaterialCategory(category_code=f'MC{suf}', category_name='结构件')
                wc = WorkCenter(work_center_code=f'WC-{suf}', work_center_name='装配线')
                op1 = Operation(operation_code=f'OP1-{suf}', operation_name='装配')
                op2 = Operation(operation_code=f'OP2-{suf}', operation_name='气密检测')
                db.add_all([u, cat, wc, op1, op2])
                await db.flush()

                fg = Material(material_code=f'FG-{suf}', material_name='顶盖总成', category_id=cat.id, base_unit_id=u.id, material_type='FINISHED_PRODUCT', producible=True, serial_control=True)
                kp = Material(material_code=f'KP-{suf}', material_name='防爆阀', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', serial_control=True)
                db.add_all([fg, kp])
                await db.flush()

                bom = Bom(bom_code=f'BM-{suf}', bom_version='V1', product_material_id=fg.id, status=BomStatus.ACTIVE, is_default=True)
                rt = Routing(routing_code=f'RT-{suf}', routing_name='顶盖工艺', routing_version='V1', product_material_id=fg.id, status=RoutingStatus.ACTIVE, is_default=True)
                db.add_all([bom, rt])
                await db.flush()
                bi = BomItem(bom_id=bom.id, line_no=1, component_material_id=kp.id, quantity=Decimal('1'), unit_id=u.id)
                db.add(bi)
                db.add_all([
                    RoutingOperation(routing_id=rt.id, sequence_no=10, operation_id=op1.id, work_center_id=wc.id),
                    RoutingOperation(routing_id=rt.id, sequence_no=20, operation_id=op2.id, work_center_id=wc.id),
                ])

                wo = WorkOrder(
                    work_order_no=f'WO-SN-{suf}',
                    product_material_id=fg.id,
                    bom_id=bom.id,
                    routing_id=rt.id,
                    product_code_snapshot=fg.material_code,
                    product_name_snapshot=fg.material_name,
                    bom_code_snapshot=bom.bom_code,
                    bom_version_snapshot=bom.bom_version,
                    routing_code_snapshot=rt.routing_code,
                    routing_version_snapshot=rt.routing_version,
                    planned_quantity=Decimal('2'),
                    completed_quantity=Decimal('0'),
                    status=WorkOrderStatus.IN_PROGRESS,
                )
                db.add(wo)
                await db.flush()
                wop1 = WorkOrderOperation(work_order_id=wo.id, operation_id=op1.id, sequence_no=10, operation_code_snapshot=op1.operation_code, operation_name_snapshot=op1.operation_name)
                wop2 = WorkOrderOperation(work_order_id=wo.id, operation_id=op2.id, sequence_no=20, operation_code_snapshot=op2.operation_code, operation_name_snapshot=op2.operation_name)
                db.add_all([wop1, wop2])
                await db.flush()
                req_kp = WorkOrderMaterialRequirement(work_order_id=wo.id, line_no=1, bom_item_id=bi.id, work_order_operation_id=wop1.id, material_id=kp.id, unit_id=u.id, material_code_snapshot=kp.material_code, material_name_snapshot=kp.material_name, required_quantity=Decimal('2'))
                db.add(req_kp)
                await db.flush()

                sn_a = f'SNA-{suf}'
                sn_b = f'SNB-{suf}'
                kp_1 = f'KP1-{suf}'
                kp_2 = f'KP2-{suf}'
                await serial_wip_service.register_serials(db, RegisterWipSerialsInput(work_order_id=wo.id, serial_nos=[sn_a, sn_b]))

                # Anti-skip check
                try:
                    await serial_wip_service.pass_station(db, PassWipStationInput(serial_no=sn_a, work_order_operation_id=wop2.id, enforce_esop_gate=False))
                    raise AssertionError('Expected skip block')
                except Exception as exc:
                    assert 'SERIAL_WIP_STATION_SKIP_FORBIDDEN' in str(exc)

                # Bind keypart & block duplicate 1:1
                b1 = await serial_wip_service.bind_keypart(
                    db, BindKeypartInput(parent_serial_no=sn_a, work_order_operation_id=wop1.id, requirement_id=req_kp.id, component_material_id=kp.id, component_serial_no=kp_1)
                )
                try:
                    await serial_wip_service.bind_keypart(
                        db, BindKeypartInput(parent_serial_no=sn_b, work_order_operation_id=wop1.id, requirement_id=req_kp.id, component_material_id=kp.id, component_serial_no=kp_1)
                    )
                    raise AssertionError('Expected 1:1 block')
                except Exception as exc:
                    assert 'KEYPART_SERIAL_ALREADY_BOUND' in str(exc)

                # Pass op1 -> NG at op2 -> rework return -> unbind -> rebind kp_2 -> complete
                await serial_wip_service.pass_station(db, PassWipStationInput(serial_no=sn_a, work_order_operation_id=wop1.id, enforce_esop_gate=False))
                ng = await serial_wip_service.pass_station(db, PassWipStationInput(serial_no=sn_a, work_order_operation_id=wop2.id, result='NG', defect_code='LEAK', enforce_esop_gate=False))
                assert ng.wip_status == WipSerialStatus.NG_HOLD
                await serial_wip_service.rework_return(db, ReworkReturnInput(serial_no=sn_a, target_operation_id=wop1.id, defect_code='LEAK'))
                ub = await serial_wip_service.unbind_keypart(db, b1.id, UnbindKeypartInput(reason='更换密封阀', disposition=KeypartUnbindDisposition.HOLD))
                assert ub.status == KeypartBindingStatus.UNBOUND_REPLACED
                await serial_wip_service.bind_keypart(
                    db, BindKeypartInput(parent_serial_no=sn_a, work_order_operation_id=wop1.id, requirement_id=req_kp.id, component_material_id=kp.id, component_serial_no=kp_2)
                )
                await serial_wip_service.pass_station(db, PassWipStationInput(serial_no=sn_a, work_order_operation_id=wop1.id, enforce_esop_gate=False))
                done = await serial_wip_service.pass_station(db, PassWipStationInput(serial_no=sn_a, work_order_operation_id=wop2.id, process_params={'leak_rate': 0.005}, enforce_esop_gate=False))
                assert done.wip_status == WipSerialStatus.COMPLETED

                gen = await serial_wip_service.get_genealogy(db, kp_1)
                assert gen.unit.serial_no == sn_a
                assert len(gen.active_keyparts) == 1 and gen.active_keyparts[0].component_serial_no == kp_2
                assert len(gen.replaced_keyparts) == 1 and gen.replaced_keyparts[0].component_serial_no == kp_1
                tr_count = len((await db.scalars(select(TraceRelation).where(TraceRelation.target_code == sn_a))).all())
                assert tr_count == 2
                print(f'SERIAL_WIP_MYSQL_OK sn={sn_a} logs={len(gen.pass_logs)} active={len(gen.active_keyparts)} replaced={len(gen.replaced_keyparts)} trace={tr_count}')
                raise _RollbackValidation()
        except _RollbackValidation:
            pass
    print('SERIAL_WIP_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
