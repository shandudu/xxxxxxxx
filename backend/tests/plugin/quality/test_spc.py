from __future__ import annotations

import asyncio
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
from backend.plugin.core import load_plugin_config
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.model import ProductionAndonAction, ProductionAndonEvent
from backend.plugin.quality.api.v1.mes.spc import router as spc_router
from backend.plugin.quality.model import SpcAlert, SpcControlPlan, SpcSampleReading, SpcSubgroup
from backend.plugin.quality.schema.spc import (
    CreateSpcControlPlanInput,
    RecordSpcSubgroupInput,
    ResolveSpcAlertInput,
)
from backend.plugin.quality.service.spc_service import spc_service
from backend.plugin.validator import validate_plugin_config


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
        ProductionAndonEvent.__table__,
        ProductionAndonAction.__table__,
        SpcControlPlan.__table__,
        SpcSubgroup.__table__,
        SpcSampleReading.__table__,
        SpcAlert.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with factory() as sess:
        yield sess
    engine.dispose()


def test_spc_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('quality')
    assert validate_plugin_config('quality', cfg) == PluginLevelType.extend
    assert cfg['api']['spc']['prefix'] == '/spc'
    paths = {r.path for r in spc_router.routes}
    assert '/plans' in paths
    assert '/plans/{plan_id}/subgroups' in paths
    assert '/plans/{plan_id}/analysis' in paths
    assert '/alerts/{alert_id}/resolve' in paths


def test_spc_honest_insufficient_samples_then_capability_and_andon_alert(session: Session) -> None:
    db = _SyncAsAsyncSession(session)
    unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
    cat = MaterialCategory(category_code='SPC', category_name='结构件')
    session.add_all([unit, cat])
    session.flush()
    mat = Material(
        material_code='CAP-SPC',
        material_name='顶盖厚度件',
        material_type='FINISHED_PRODUCT',
        category_id=cat.id,
        base_unit_id=unit.id,
        purchasable=False,
        producible=True,
        sellable=True,
    )
    session.add(mat)
    session.flush()

    async def run() -> None:
        # Reject USL <= LSL
        with pytest.raises(errors.RequestError):
            await spc_service.create_plan(
                db,
                CreateSpcControlPlanInput(
                    plan_name='非法规格',
                    material_id=mat.id,
                    characteristic_name='厚度',
                    subgroup_size=5,
                    usl=Decimal('9.8'),
                    lsl=Decimal('10.2'),
                ),
            )

        # Create valid Xbar-R plan (n=5, min_subgroups=5 for test)
        plan = await spc_service.create_plan(
            db,
            CreateSpcControlPlanInput(
                plan_name='顶盖厚度巡检',
                material_id=mat.id,
                characteristic_name='顶盖厚度',
                unit='mm',
                chart_type='XBAR_R',
                subgroup_size=5,
                min_subgroups_for_capability=5,
                usl=Decimal('10.20'),
                lsl=Decimal('9.80'),
                target_value=Decimal('10.00'),
                auto_trigger_andon=True,
            ),
        )

        # Record 3 subgroups (< 5) -> MUST honestly report INSUFFICIENT_SAMPLES & None Cp/Cpk!
        stable_groups = [
            [Decimal('10.01'), Decimal('10.00'), Decimal('9.99'), Decimal('10.02'), Decimal('9.98')],
            [Decimal('10.00'), Decimal('10.01'), Decimal('9.99'), Decimal('10.00'), Decimal('10.00')],
            [Decimal('9.99'), Decimal('10.01'), Decimal('10.00'), Decimal('10.02'), Decimal('9.98')],
        ]
        for grp in stable_groups:
            await spc_service.record_subgroup(db, plan.id, RecordSpcSubgroupInput(readings=grp))

        early = await spc_service.analyze_plan(db, plan.id)
        assert early.capability_status == 'INSUFFICIENT_SAMPLES'
        assert early.cp is None and early.cpk is None and early.pp is None and early.ppk is None
        assert early.ucl_x is None  # not enough subgroups yet

        # Add 2 more stable subgroups -> reaches 5 -> capability SUFFICIENT & lock limits!
        for grp in (
            [Decimal('10.02'), Decimal('9.99'), Decimal('10.00'), Decimal('10.01'), Decimal('9.98')],
            [Decimal('10.00'), Decimal('9.99'), Decimal('10.01'), Decimal('10.00'), Decimal('10.00')],
        ):
            await spc_service.record_subgroup(db, plan.id, RecordSpcSubgroupInput(readings=grp))

        report = await spc_service.analyze_plan(db, plan.id)
        assert report.capability_status == 'SUFFICIENT'
        assert report.cp is not None and report.cp > Decimal('2.0')
        assert report.cpk is not None and report.cpk > Decimal('2.0')
        assert report.ucl_x is not None and report.lcl_x is not None
        assert report.ucl_x < Decimal('10.20')  # control limit distinct from engineering spec USL!

        locked = await spc_service.lock_control_limits(db, plan.id)
        assert locked.limits_locked is True

        # Record out-of-control & out-of-spec subgroup -> triggers SpcAlert + QUALITY Andon event!
        ooc = await spc_service.record_subgroup(
            db,
            plan.id,
            RecordSpcSubgroupInput(
                readings=[Decimal('10.25'), Decimal('10.22'), Decimal('10.24'), Decimal('10.21'), Decimal('10.23')]
            ),
        )
        assert ooc.ooc_status == 'OUT_OF_CONTROL'
        assert ooc.spec_violation is True
        assert 'SPEC_OUT_OF_TOLERANCE' in (ooc.violated_rules or '')
        assert 'WE1_BEYOND_UCL_X' in (ooc.violated_rules or '')

        alerts = await spc_service.list_alerts(db, status='OPEN')
        assert len(alerts) == 1
        assert alerts[0].andon_event_id is not None
        andon = session.get(ProductionAndonEvent, alerts[0].andon_event_id)
        assert andon is not None and andon.material_id == mat.id

        resolved = await spc_service.resolve_alert(
            db, alerts[0].id, ResolveSpcAlertInput(disposition_notes='调整冲压模间隙并隔离该批次')
        )
        assert resolved.status == 'RESOLVED'

    asyncio.run(run())
