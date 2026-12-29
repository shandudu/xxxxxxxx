from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal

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
from backend.plugin.bom.model import Bom
from backend.plugin.core import load_plugin_config
from backend.plugin.equipment.api.v1.mes.iot import router as iot_router
from backend.plugin.equipment.model import (
    Equipment,
    EquipmentCategory,
    IotDeviceEndpoint,
    IotOeeReconciliation,
    IotRawEvent,
)
from backend.plugin.equipment.schema.iot import (
    ConfirmOeeReconciliationInput,
    CreateIotEndpointInput,
    CreateOeeReconciliationInput,
    IngestIotEventInput,
)
from backend.plugin.equipment.service.iot_service import iot_device_service
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.model.production import ProductionReport, WorkOrder
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Routing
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
        Warehouse.__table__,
        Area.__table__,
        Location.__table__,
        Bom.__table__,
        Routing.__table__,
        WorkOrder.__table__,
        ProductionReport.__table__,
        EquipmentCategory.__table__,
        Equipment.__table__,
        IotDeviceEndpoint.__table__,
        IotRawEvent.__table__,
        IotOeeReconciliation.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with factory() as sess:
        yield sess
    engine.dispose()


def test_iot_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('equipment')
    assert validate_plugin_config('equipment', cfg) == PluginLevelType.extend
    assert cfg['api']['iot']['prefix'] == '/iot'
    paths = {r.path for r in iot_router.routes}
    assert '/endpoints' in paths
    assert '/events/ingest' in paths
    assert '/events/{event_id}/replay' in paths
    assert '/reconciliations' in paths


def test_iot_idempotency_counter_reset_out_of_order_replay_and_oee_reconciliation(session: Session) -> None:
    db = _SyncAsAsyncSession(session)
    now = timezone.now()

    ecat = EquipmentCategory(category_code='EC1', category_name='冲压机')
    unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
    mcat = MaterialCategory(category_code='MC1', category_name='成品')
    wh = Warehouse(warehouse_code='WH1', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
    session.add_all([ecat, unit, mcat, wh])
    session.flush()
    area = Area(warehouse_id=wh.id, area_code='A1', area_name='A1')
    session.add(area)
    session.flush()
    loc = Location(warehouse_id=wh.id, area_id=area.id, location_code='L1', location_name='L1', location_type=LocationType.BIN, storage_enabled=True)
    eq = Equipment(equipment_code='EQ-PRESS-01', equipment_name='高速冲床1号', category_id=ecat.id, equipment_type='PRODUCTION')
    fg = Material(material_code='FG-IOT', material_name='铁芯', material_type='FINISHED_PRODUCT', category_id=mcat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True)
    session.add_all([loc, eq, fg])
    session.flush()

    bom = Bom(bom_code='B-IOT', product_material_id=fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE)
    rt = Routing(routing_code='R-IOT', routing_name='工艺', product_material_id=fg.id, routing_version='V1', status=RoutingStatus.ACTIVE)
    session.add_all([bom, rt])
    session.flush()
    wo = WorkOrder(
        work_order_no='WO-IOT-001', product_material_id=fg.id, bom_id=bom.id, routing_id=rt.id,
        planned_quantity=Decimal('100'), product_code_snapshot='FG-IOT', product_name_snapshot='铁芯',
        bom_code_snapshot='B-IOT', bom_version_snapshot='V1', routing_code_snapshot='R-IOT', routing_version_snapshot='V1',
    )
    session.add(wo)
    session.flush()
    # Manual completion report says 95 good + 3 scrap = 98 total (vs 105 machine cycles -> variance = 7!)
    session.add(
        ProductionReport(
            report_no='RPT-IOT-001', work_order_id=wo.id, good_quantity=Decimal('95'), scrap_quantity=Decimal('3'),
            warehouse_id=wh.id, location_id=loc.id, stock_transaction_id=1,
        )
    )
    session.flush()

    async def run() -> None:
        ep = await iot_device_service.create_endpoint(
            db,
            CreateIotEndpointInput(
                endpoint_name='冲床1号PLC计数器',
                equipment_id=eq.id,
                device_type='PLC_COUNTER',
                counter_mode='CUMULATIVE',
                field_mapping={'value_key': 'plc_cnt', 'event_type_key': 'kind', 'unit_key': 'u'},
            ),
        )
        # 1. First cumulative reading: 80
        e1 = await iot_device_service.ingest_event(
            db,
            IngestIotEventInput(
                endpoint_id=ep.id, source_event_id='PLC-001', device_time=now - timedelta(minutes=10),
                work_order_id=wo.id, raw_payload={'plc_cnt': 80, 'kind': 'COUNT'},
            ),
        )
        assert e1.delta_value == Decimal('80.000000')
        assert e1.late_arrival is True  # > 60s behind received_time

        # 2. Duplicate source_event_id MUST be ignored idempotently!
        e1_dup = await iot_device_service.ingest_event(
            db,
            IngestIotEventInput(
                endpoint_id=ep.id, source_event_id='PLC-001', device_time=now - timedelta(minutes=10),
                work_order_id=wo.id, raw_payload={'plc_cnt': 80, 'kind': 'COUNT'},
            ),
        )
        assert e1_dup.duplicate_ignored is True and e1_dup.id == e1.id

        # 3. Counter reset! PLC rebooted and reports 25 (< 80) -> delta MUST be 25 (NOT -55!), reset flag True!
        e2 = await iot_device_service.ingest_event(
            db,
            IngestIotEventInput(
                endpoint_id=ep.id, source_event_id='PLC-002', device_time=now - timedelta(minutes=2),
                work_order_id=wo.id, raw_payload={'plc_cnt': 25, 'kind': 'COUNT'},
            ),
        )
        assert e2.counter_reset_detected is True
        assert e2.delta_value == Decimal('25.000000')

        # 4. Out-of-order downtime event (earlier timestamp arriving late)
        e3 = await iot_device_service.ingest_event(
            db,
            IngestIotEventInput(
                endpoint_id=ep.id, source_event_id='PLC-DT-001', device_time=now - timedelta(minutes=15),
                work_order_id=wo.id, raw_payload={'plc_cnt': 12, 'kind': 'DOWNTIME', 'u': 'min'},
            ),
        )
        assert e3.out_of_order is True and e3.late_arrival is True

        # 5. Replay event increments replay_count safely
        replayed = await iot_device_service.replay_event(db, e3.id)
        assert replayed.replay_count == 1 and replayed.status == 'REPLAYED'

        # 6. OEE Reconciliation: machine raw count = 80 + 25 = 105 vs manual (95 + 3 = 98) -> variance = 7
        rec = await iot_device_service.create_oee_reconciliation(
            db,
            CreateOeeReconciliationInput(
                equipment_id=eq.id, work_order_id=wo.id,
                period_start=now - timedelta(hours=1), period_end=now + timedelta(minutes=5),
            ),
        )
        assert rec.device_raw_count == Decimal('105.000000')
        assert rec.device_downtime_minutes == Decimal('12.000000')
        assert rec.counter_reset_count == 1
        assert rec.out_of_order_count == 1
        assert rec.manual_good_quantity == Decimal('95.000000')
        assert rec.variance_quantity == Decimal('7.000000')

        # Confirming non-zero variance without reason MUST be blocked!
        with pytest.raises(errors.RequestError) as exc:
            await iot_device_service.confirm_oee_reconciliation(db, rec.id, ConfirmOeeReconciliationInput())
        assert 'IOT_RECONCILE_REASON_REQUIRED' in str(exc.value.msg)

        confirmed = await iot_device_service.confirm_oee_reconciliation(
            db, rec.id, ConfirmOeeReconciliationInput(reconciliation_reason='空冲调试 7 次未计入良品报工')
        )
        assert confirmed.status == 'DISCREPANCY_EXPLAINED'

    asyncio.run(run())
