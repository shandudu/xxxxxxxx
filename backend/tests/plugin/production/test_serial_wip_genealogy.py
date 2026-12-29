"""Offline SQLite tests covering Serial WIP anti-skip & 1:1 keypart genealogy PRD ACC-SNWIP-01..04."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal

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
from backend.plugin.inventory.enums import LotHoldReason, LotHoldStatus
from backend.plugin.inventory.model.shelf_life import LotQualityHold
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.enums import (
    KeypartBindingStatus,
    KeypartUnbindDisposition,
    WipSerialStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    WipKeypartBinding,
    WipSerialPassLog,
    WipSerialUnit,
    WorkOrder,
    WorkOrderMaterialAllocation,
    WorkOrderMaterialRequirement,
    WorkOrderOperation,
)
from backend.plugin.production.model.packaging import PackagingHandlingUnit, PackagingHandlingUnitContent
from backend.plugin.production.packaging_enums import HandlingUnitStatus, HandlingUnitType, PackagingScanType
from backend.plugin.production.schema.serial_wip import (
    BindKeypartInput,
    PassWipStationInput,
    RegisterWipSerialsInput,
    ReworkReturnInput,
    UnbindKeypartInput,
)
from backend.plugin.production.service.serial_wip_service import serial_wip_service
from backend.plugin.trace.enums import LotStatus, LotType, QualityStatus, SerialStatus
from backend.plugin.trace.model.trace import MaterialLot, MaterialSerial, TraceRelation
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


def _setup_env():
    engine = create_engine('sqlite:///:memory:')

    @event.listens_for(engine, 'connect')
    def _fk_off(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute('PRAGMA foreign_keys=OFF')
        cur.close()

    for model in (
        UnitOfMeasure,
        MaterialCategory,
        Material,
        MaterialLot,
        MaterialSerial,
        TraceRelation,
        LotQualityHold,
        WorkOrder,
        WorkOrderOperation,
        WorkOrderMaterialRequirement,
        WorkOrderMaterialAllocation,
        WipSerialUnit,
        WipSerialPassLog,
        WipKeypartBinding,
        PackagingHandlingUnit,
        PackagingHandlingUnitContent,
    ):
        model.__table__.create(engine, checkfirst=True)

    sess = Session(engine)
    db = _SyncAsAsyncSession(sess)

    u = UnitOfMeasure(unit_code='EA', unit_name='件')
    cat = MaterialCategory(category_code='CAT', category_name='结构件')
    sess.add_all([u, cat])
    sess.flush()

    fg = Material(material_code='FG-CAP', material_name='顶盖总成', category_id=cat.id, base_unit_id=u.id, material_type='FINISHED_PRODUCT', producible=True, serial_control=True)
    kp = Material(material_code='KP-VALVE', material_name='防爆阀', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', serial_control=True)
    lot_mat = Material(material_code='RM-RING', material_name='密封圈', category_id=cat.id, base_unit_id=u.id, material_type='RAW_MATERIAL', batch_control=True)
    sess.add_all([fg, kp, lot_mat])
    sess.flush()

    wo = WorkOrder(
        work_order_no='WO-SN-001',
        product_material_id=fg.id,
        bom_id=1,
        routing_id=1,
        product_code_snapshot='FG-CAP',
        product_name_snapshot='顶盖总成',
        bom_code_snapshot='BOM-1',
        bom_version_snapshot='V1',
        routing_code_snapshot='RT-1',
        routing_version_snapshot='V1',
        planned_quantity=Decimal('2'),
        completed_quantity=Decimal('0'),
        status=WorkOrderStatus.IN_PROGRESS,
    )
    sess.add(wo)
    sess.flush()

    op1 = WorkOrderOperation(work_order_id=wo.id, operation_id=1, sequence_no=10, operation_code_snapshot='OP10', operation_name_snapshot='装配')
    op2 = WorkOrderOperation(work_order_id=wo.id, operation_id=2, sequence_no=20, operation_code_snapshot='OP20', operation_name_snapshot='激光焊')
    op3 = WorkOrderOperation(work_order_id=wo.id, operation_id=3, sequence_no=30, operation_code_snapshot='OP30', operation_name_snapshot='气密终检')
    sess.add_all([op1, op2, op3])
    sess.flush()

    req_kp = WorkOrderMaterialRequirement(
        work_order_id=wo.id,
        line_no=1,
        bom_item_id=1,
        work_order_operation_id=op1.id,
        material_id=kp.id,
        unit_id=u.id,
        material_code_snapshot='KP-VALVE',
        material_name_snapshot='防爆阀',
        required_quantity=Decimal('2'),
    )
    req_ring = WorkOrderMaterialRequirement(
        work_order_id=wo.id,
        line_no=2,
        bom_item_id=2,
        work_order_operation_id=op1.id,
        material_id=lot_mat.id,
        unit_id=u.id,
        material_code_snapshot='RM-RING',
        material_name_snapshot='密封圈',
        required_quantity=Decimal('2'),
    )
    sess.add_all([req_kp, req_ring])
    sess.flush()

    return sess, db, {
        'fg': fg, 'kp': kp, 'lot_mat': lot_mat,
        'wo': wo, 'op1': op1, 'op2': op2, 'op3': op3,
        'req_kp': req_kp, 'req_ring': req_ring,
    }


def test_acc_snwip_01_register_cap_and_dedup() -> None:
    async def _run() -> None:
        sess, db, ctx = _setup_env()
        wo, op1 = ctx['wo'], ctx['op1']

        with pytest.raises(errors.ConflictError, match='SERIAL_WIP_EXCEEDS_PLANNED_QTY'):
            await serial_wip_service.register_serials(
                db, RegisterWipSerialsInput(work_order_id=wo.id, serial_nos=['SN-1', 'SN-2', 'SN-3'])
            )

        units = await serial_wip_service.register_serials(
            db, RegisterWipSerialsInput(work_order_id=wo.id, serial_nos=['sn-1', 'SN-2'])
        )
        assert len(units) == 2
        assert units[0].serial_no == 'SN-1'
        assert units[0].next_operation_id == op1.id
        assert units[0].wip_status == WipSerialStatus.REGISTERED

        with pytest.raises(errors.ConflictError, match='SERIAL_WIP_ALREADY_REGISTERED'):
            await serial_wip_service.register_serials(
                db, RegisterWipSerialsInput(work_order_id=wo.id, serial_nos=['SN-1'])
            )
        sess.close()

    asyncio.run(_run())


def test_acc_snwip_02_03_04_full_flow_antiskip_keypart_rework_genealogy() -> None:
    async def _run() -> None:
        sess, db, ctx = _setup_env()
        wo, op1, op2, op3 = ctx['wo'], ctx['op1'], ctx['op2'], ctx['op3']
        req_kp, kp = ctx['req_kp'], ctx['kp']
        req_ring, lot_mat = ctx['req_ring'], ctx['lot_mat']

        await serial_wip_service.register_serials(
            db, RegisterWipSerialsInput(work_order_id=wo.id, serial_nos=['SN-A', 'SN-B'])
        )

        # ACC-SNWIP-02: Anti-skip before passing op1
        with pytest.raises(errors.ConflictError, match='SERIAL_WIP_STATION_SKIP_FORBIDDEN'):
            await serial_wip_service.pass_station(
                db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op2.id, enforce_esop_gate=False)
            )

        # ACC-SNWIP-03: Passing op1 without required serial_control keypart is blocked
        with pytest.raises(errors.ConflictError, match='SERIAL_WIP_KEYPART_MISSING:KP-VALVE'):
            await serial_wip_service.pass_station(
                db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op1.id, enforce_esop_gate=False)
            )

        # Bind 1:1 keypart V-001 to SN-A
        b1 = await serial_wip_service.bind_keypart(
            db,
            BindKeypartInput(
                parent_serial_no='SN-A',
                work_order_operation_id=op1.id,
                requirement_id=req_kp.id,
                component_material_id=kp.id,
                component_serial_no='V-001',
            ),
        )
        assert b1.trace_relation_id is not None

        # Same component serial V-001 cannot be bound to SN-B
        with pytest.raises(errors.ConflictError, match='KEYPART_SERIAL_ALREADY_BOUND'):
            await serial_wip_service.bind_keypart(
                db,
                BindKeypartInput(
                    parent_serial_no='SN-B',
                    work_order_operation_id=op1.id,
                    requirement_id=req_kp.id,
                    component_material_id=kp.id,
                    component_serial_no='V-001',
                ),
            )

        # Lot hold guard
        lot_bad = MaterialLot(lot_no='RING-HOLD', material_id=lot_mat.id, lot_type=LotType.SUPPLIER, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=timezone.now() + timedelta(days=30))
        sess.add(lot_bad)
        sess.flush()
        sess.add(LotQualityHold(hold_no='QH-R', lot_id=lot_bad.id, reason=LotHoldReason.MANUAL, held_at=timezone.now(), status=LotHoldStatus.OPEN))
        sess.flush()
        with pytest.raises(errors.ConflictError, match='KEYPART_LOT_ON_HOLD'):
            await serial_wip_service.bind_keypart(
                db,
                BindKeypartInput(
                    parent_serial_no='SN-A',
                    work_order_operation_id=op1.id,
                    requirement_id=req_ring.id,
                    component_material_id=lot_mat.id,
                    component_lot_no='RING-HOLD',
                ),
            )

        # Pass op1 with idempotency key
        u_after_op1 = await serial_wip_service.pass_station(
            db,
            PassWipStationInput(
                serial_no='SN-A',
                work_order_operation_id=op1.id,
                process_params={'torque_nm': 4.5},
                idempotency_key='IDEM-OP1-A',
                enforce_esop_gate=False,
            ),
        )
        assert u_after_op1.next_operation_id == op2.id
        # Replay same idempotency key succeeds without advancing twice
        u_replay = await serial_wip_service.pass_station(
            db,
            PassWipStationInput(serial_no='SN-A', work_order_operation_id=op1.id, idempotency_key='IDEM-OP1-A', enforce_esop_gate=False),
        )
        assert u_replay.next_operation_id == op2.id

        # Repeat pass with a NEW idempotency key is blocked as already passed
        with pytest.raises(errors.ConflictError, match='SERIAL_WIP_STATION_ALREADY_PASSED'):
            await serial_wip_service.pass_station(
                db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op1.id, enforce_esop_gate=False)
            )

        # ACC-SNWIP-04: NG at op2 freezes unit -> rework_return to op1 -> unbind/replace -> pass op1->op2->op3
        u_ng = await serial_wip_service.pass_station(
            db,
            PassWipStationInput(serial_no='SN-A', work_order_operation_id=op2.id, result='NG', defect_code='WELD_POROSITY', enforce_esop_gate=False),
        )
        assert u_ng.wip_status == WipSerialStatus.NG_HOLD

        with pytest.raises(errors.ConflictError, match='SERIAL_WIP_ON_HOLD'):
            await serial_wip_service.pass_station(
                db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op3.id, enforce_esop_gate=False)
            )

        u_rwk = await serial_wip_service.rework_return(
            db, ReworkReturnInput(serial_no='SN-A', target_operation_id=op1.id, defect_code='WELD_POROSITY', remark='返工重装防爆阀')
        )
        assert u_rwk.wip_status == WipSerialStatus.REWORK
        assert u_rwk.rework_count == 1
        assert u_rwk.next_operation_id == op1.id

        ub = await serial_wip_service.unbind_keypart(
            db, b1.id, UnbindKeypartInput(reason='更换不良防爆阀', disposition=KeypartUnbindDisposition.SCRAP)
        )
        assert ub.status == KeypartBindingStatus.UNBOUND_REPLACED
        old_ms = sess.get(MaterialSerial, ub.component_serial_id)
        assert old_ms.status == SerialStatus.SCRAPPED

        await serial_wip_service.bind_keypart(
            db,
            BindKeypartInput(
                parent_serial_no='SN-A',
                work_order_operation_id=op1.id,
                requirement_id=req_kp.id,
                component_material_id=kp.id,
                component_serial_no='V-002',
            ),
        )
        await serial_wip_service.pass_station(db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op1.id, enforce_esop_gate=False))
        await serial_wip_service.pass_station(db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op2.id, process_params={'weld_power_kw': 2.5}, enforce_esop_gate=False))
        u_done = await serial_wip_service.pass_station(db, PassWipStationInput(serial_no='SN-A', work_order_operation_id=op3.id, process_params={'leak_rate': 0.01}, enforce_esop_gate=False))
        assert u_done.wip_status == WipSerialStatus.COMPLETED

        # Simulate downstream HU packing for reverse genealogy check
        hu = PackagingHandlingUnit(hu_code='HU-2026-001', task_id=1, hu_type=HandlingUnitType.CARTON, capacity=Decimal('10'), status=HandlingUnitStatus.SEALED)
        sess.add(hu)
        sess.flush()
        sess.add(PackagingHandlingUnitContent(hu_id=hu.id, material_id=ctx['fg'].id, production_report_id=1, scan_type=PackagingScanType.SERIAL, scanned_code='SN-A', scan_key='SK-1', serial_id=u_done.serial_id, quantity=Decimal('1')))
        sess.flush()

        # Reverse lookup from replaced component serial V-001
        gen = await serial_wip_service.get_genealogy(db, 'V-001')
        assert gen.unit.serial_no == 'SN-A'
        assert len(gen.active_keyparts) == 1
        assert gen.active_keyparts[0].component_serial_no == 'V-002'
        assert len(gen.replaced_keyparts) == 1
        assert gen.replaced_keyparts[0].component_serial_no == 'V-001'
        assert gen.packed_hu_codes == ['HU-2026-001']
        assert sess.query(TraceRelation).count() == 2
        sess.close()

    asyncio.run(_run())
