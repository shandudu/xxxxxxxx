from __future__ import annotations

import asyncio
from decimal import Decimal
from unittest.mock import patch

import pytest
from pydantic import ValidationError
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


from backend.app.admin.model.user import User
from backend.common.enums import PluginLevelType
from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.core import load_plugin_config
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.warehouse.model import Warehouse
from backend.plugin.production.api.v1.mes.esop import router as esop_router
from backend.plugin.production.enums import (
    EsopContentType,
    EsopDocumentStatus,
    FaiStatus,
    WorkOrderStatus,
)
from backend.plugin.production.model import (
    EsopConfirmation,
    EsopDocument,
    FirstArticleInspection,
    MaterialConsumption,
    MaterialIssue,
    MaterialIssueLine,
    ProductionExecution,
    WorkOrder,
    WorkOrderMaterialRequirement,
    WorkOrderOperation,
    WorkOrderOperationEsop,
)
from backend.plugin.trace.model import MaterialLot
from backend.plugin.production.schema.esop import (
    ConfirmEsopInput,
    CreateEsopDocument,
    EsopStepItem,
    FaiDecisionInput,
    FaiMeasurementItem,
    FaiOverrideInput,
    SubmitFaiInput,
    UpdateEsopDocument,
)
from backend.plugin.production.schema.execution import StartProductionExecution
from backend.plugin.production.service.esop_service import EsopService, esop_service
from backend.plugin.production.service.execution_service import ProductionExecutionService, production_execution_service
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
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


def _make_memory_db() -> Session:
    engine = create_engine('sqlite:///:memory:')

    @event.listens_for(engine, 'connect')
    def _fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.close()

    tables = [
        User.__table__,
        Warehouse.__table__,
        UnitOfMeasure.__table__,
        MaterialCategory.__table__,
        Material.__table__,
        Bom.__table__,
        BomItem.__table__,
        WorkCenter.__table__,
        Operation.__table__,
        Routing.__table__,
        RoutingOperation.__table__,
        MaterialLot.__table__,
        WorkOrder.__table__,
        WorkOrderOperation.__table__,
        WorkOrderMaterialRequirement.__table__,
        MaterialIssue.__table__,
        MaterialIssueLine.__table__,
        ProductionExecution.__table__,
        MaterialConsumption.__table__,
        EsopDocument.__table__,
        WorkOrderOperationEsop.__table__,
        EsopConfirmation.__table__,
        FirstArticleInspection.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def _seed_fixtures(session: Session) -> dict[str, int]:
    u_op = User(username='op_user', nickname='Operator', password='x', salt=b's', status=1)
    u_qa = User(username='qa_user', nickname='QA Approver', password='x', salt=b's', status=1)
    u_disabled = User(username='off_user', nickname='Disabled', password='x', salt=b's', status=0)
    session.add_all([u_op, u_qa, u_disabled])
    session.flush()

    unit = UnitOfMeasure(unit_code='PCS', unit_name='件')
    cat = MaterialCategory(category_code='FG', category_name='成品')
    session.add_all([unit, cat])
    session.flush()

    product = Material(
        material_code='FG-TC-01',
        material_name='电池顶盖',
        material_type='FINISHED_GOOD',
        category_id=cat.id,
        base_unit_id=unit.id,
        producible=True,
    )
    session.add(product)
    session.flush()

    wc = WorkCenter(work_center_code='WC-STAMP', work_center_name='冲压中心')
    op1 = Operation(operation_code='OP-STAMP', operation_name='冲压')
    op2 = Operation(operation_code='OP-CLEAN', operation_name='清洗')
    session.add_all([wc, op1, op2])
    session.flush()

    bom = Bom(
        bom_code='BOM-TC',
        bom_version='V1',
        product_material_id=product.id,
        base_quantity=Decimal('1'),
    )
    routing = Routing(
        routing_code='RT-TC',
        routing_name='顶盖工艺',
        routing_version='V1',
        product_material_id=product.id,
        base_quantity=Decimal('1'),
    )
    session.add_all([bom, routing])
    session.flush()

    wo = WorkOrder(
        work_order_no='WO-ESOP-001',
        product_material_id=product.id,
        bom_id=bom.id,
        routing_id=routing.id,
        planned_quantity=Decimal('100'),
        product_code_snapshot='FG-TC-01',
        product_name_snapshot='电池顶盖',
        bom_code_snapshot='BOM-TC',
        bom_version_snapshot='V1',
        routing_code_snapshot='RT-TC',
        routing_version_snapshot='V1',
        status=WorkOrderStatus.RELEASED,
    )
    session.add(wo)
    session.flush()

    wo_op1 = WorkOrderOperation(
        work_order_id=wo.id,
        sequence_no=10,
        operation_id=op1.id,
        operation_code_snapshot='OP-STAMP',
        operation_name_snapshot='冲压',
        work_center_id=wc.id,
    )
    wo_op2 = WorkOrderOperation(
        work_order_id=wo.id,
        sequence_no=20,
        operation_id=op2.id,
        operation_code_snapshot='OP-CLEAN',
        operation_name_snapshot='清洗',
        work_center_id=wc.id,
    )
    session.add_all([wo_op1, wo_op2])
    session.flush()

    return {
        'op_user': u_op.id,
        'qa_user': u_qa.id,
        'disabled_user': u_disabled.id,
        'product': product.id,
        'op1': op1.id,
        'op2': op2.id,
        'wo': wo.id,
        'wo_op1': wo_op1.id,
        'wo_op2': wo_op2.id,
    }


def test_esop_plugin_config_and_routes_have_rbac() -> None:
    cfg = load_plugin_config('production')
    assert validate_plugin_config('production', cfg) == PluginLevelType.extend
    assert cfg['api']['esop']['prefix'] == '/esop'
    routes = {(r.path, frozenset(r.methods or set())) for r in esop_router.routes}
    for expected in (
        ('/documents', frozenset({'GET'})),
        ('/documents', frozenset({'POST'})),
        ('/documents/{doc_id}/publish', frozenset({'POST'})),
        ('/work-orders/{order_id}/snapshots', frozenset({'GET'})),
        ('/work-orders/{order_id}/operations/{operation_id}/gate', frozenset({'GET'})),
        ('/work-orders/{order_id}/operations/{operation_id}/confirm', frozenset({'POST'})),
        ('/work-orders/{order_id}/operations/{operation_id}/fai', frozenset({'POST'})),
        ('/fai/{fai_id}/approve', frozenset({'POST'})),
        ('/fai/{fai_id}/reject', frozenset({'POST'})),
        ('/fai/{fai_id}/override', frozenset({'POST'})),
    ):
        assert expected in routes
    for route in esop_router.routes:
        assert len(route.dependencies) == 3, f'Missing RBAC deps on {route.path}'


def test_esop_schema_validation() -> None:
    with pytest.raises(ValidationError):
        CreateEsopDocument(
            doc_code='ESOP-PDF-01',
            doc_title='PDF SOP',
            version='V1.0',
            operation_id=1,
            content_type=EsopContentType.PDF,
            attachment_url=None,
        )
    with pytest.raises(ValidationError):
        FaiOverrideInput(reason='no')


def test_esop_lifecycle_freeze_confirmation_fai_sod_and_gate() -> None:
    session = _make_memory_db()
    ids = _seed_fixtures(session)
    db = _SyncAsAsyncSession(session)

    async def noop_workforce(*_args, **_kwargs):
        return None

    async def run() -> None:
        # 1. Create operation-general V1 and product-specific V1, publish both
        with patch.object(EsopService, '_operator_id', return_value=ids['qa_user']):
            gen_v1 = await esop_service.create_document(
                db,
                CreateEsopDocument(
                    doc_code='ESOP-GEN',
                    doc_title='通用冲压指导书',
                    version='V1.0',
                    operation_id=ids['op1'],
                    content_type=EsopContentType.STEP_GUIDE,
                    steps=[EsopStepItem(step_no=1, title='通用检查', instruction='检查冲压参数')],
                ),
            )
            await esop_service.publish_document(db, gen_v1.id)

            spec_v1 = await esop_service.create_document(
                db,
                CreateEsopDocument(
                    doc_code='ESOP-TC',
                    doc_title='顶盖专用冲压SOP',
                    version='V1.0',
                    operation_id=ids['op1'],
                    material_id=ids['product'],
                    content_type=EsopContentType.PDF,
                    attachment_url='https://docs.example.com/esop-tc-v1.pdf',
                    require_confirmation=True,
                    require_fai=True,
                ),
            )
            spec_v1 = await esop_service.publish_document(db, spec_v1.id)
            assert spec_v1.status == EsopDocumentStatus.ACTIVE.value

            # Published version is immutable
            with pytest.raises(errors.ConflictError, match='ESOP_VERSION_IMMUTABLE'):
                await esop_service.update_document(
                    db,
                    spec_v1.id,
                    UpdateEsopDocument(
                        doc_code='ESOP-TC',
                        doc_title='篡改标题',
                        version='V1.0',
                        operation_id=ids['op1'],
                        material_id=ids['product'],
                        content_type=EsopContentType.PDF,
                        attachment_url='https://docs.example.com/tamper.pdf',
                    ),
                )

        # 2. Freeze snapshot on WO release: must pick product-specific spec_v1 over gen_v1
        wo = session.get(WorkOrder, ids['wo'])
        assert wo is not None
        snaps = await esop_service.freeze_snapshots_for_order(db, wo)
        assert len(snaps) == 1
        assert snaps[0].esop_document_id == spec_v1.id
        assert snaps[0].version_snapshot == 'V1.0'

        # 3. Publishing V2 supersedes V1 -> OBSOLETE, but does NOT alter released WO snapshot!
        with patch.object(EsopService, '_operator_id', return_value=ids['qa_user']):
            spec_v2 = await esop_service.create_document(
                db,
                CreateEsopDocument(
                    doc_code='ESOP-TC',
                    doc_title='顶盖专用冲压SOP-新版',
                    version='V2.0',
                    operation_id=ids['op1'],
                    material_id=ids['product'],
                    content_type=EsopContentType.PDF,
                    attachment_url='https://docs.example.com/esop-tc-v2.pdf',
                ),
            )
            spec_v2 = await esop_service.publish_document(db, spec_v2.id)
            assert spec_v2.status == EsopDocumentStatus.ACTIVE.value
            old_v1 = await esop_service.get_document(db, spec_v1.id)
            assert old_v1.status == EsopDocumentStatus.OBSOLETE.value

        snap_list = await esop_service.list_order_snapshots(db, ids['wo'], ids['op_user'])
        assert snap_list[0].version_snapshot == 'V1.0'
        assert snap_list[0].gate_passed is False

        # 4. Disabled user is blocked on confirm AND execution start
        with patch.object(EsopService, '_operator_id', return_value=ids['disabled_user']):
            with pytest.raises(errors.ConflictError, match='ESOP_OPERATOR_NOT_ACTIVE'):
                await esop_service.confirm_esop(db, ids['wo'], ids['wo_op1'], ConfirmEsopInput(step_ack_count=1))

        # 5. Unconfirmed active operator is blocked by execution start gate
        with (
            patch('backend.plugin.scheduling.service.workforce_service.workforce_service.enforce_access', side_effect=noop_workforce),
            patch.object(ProductionExecutionService, '_operator_id', return_value=ids['op_user']),
        ):
            with pytest.raises(errors.ConflictError, match='ESOP_CONFIRMATION_REQUIRED'):
                await production_execution_service.start(db, ids['wo'], ids['wo_op1'], StartProductionExecution())

        # 6. Operator confirms eSOP (idempotent), still blocked until FAI approved
        with patch.object(EsopService, '_operator_id', return_value=ids['op_user']):
            c1 = await esop_service.confirm_esop(db, ids['wo'], ids['wo_op1'], ConfirmEsopInput(step_ack_count=1))
            c2 = await esop_service.confirm_esop(db, ids['wo'], ids['wo_op1'], ConfirmEsopInput(step_ack_count=1))
            assert c1.id == c2.id

        with (
            patch('backend.plugin.scheduling.service.workforce_service.workforce_service.enforce_access', side_effect=noop_workforce),
            patch.object(ProductionExecutionService, '_operator_id', return_value=ids['op_user']),
        ):
            with pytest.raises(errors.ConflictError, match='FAI_APPROVAL_REQUIRED'):
                await production_execution_service.start(db, ids['wo'], ids['wo_op1'], StartProductionExecution())

        # 7. Submit FAI; self-approval blocked (SoD); reject requires reason; override by QA unblocks start
        with patch.object(EsopService, '_operator_id', return_value=ids['op_user']):
            fai1 = await esop_service.submit_fai(
                db,
                ids['wo'],
                ids['wo_op1'],
                SubmitFaiInput(
                    sample_quantity=Decimal('3'),
                    measurements=[FaiMeasurementItem(param_name='高度', spec='10.0±0.1', measured_value='10.18', passed=False)],
                    result_summary='首件轻微偏高',
                ),
            )
            assert fai1.status == FaiStatus.PENDING.value
            with pytest.raises(errors.ConflictError, match='FAI_APPROVER_MUST_DIFFER_FROM_SUBMITTER'):
                await esop_service.approve_fai(db, fai1.id, FaiDecisionInput(reason='self'))

        with patch.object(EsopService, '_operator_id', return_value=ids['qa_user']):
            with pytest.raises(errors.RequestError, match='FAI_DECISION_REASON_REQUIRED'):
                await esop_service.reject_fai(db, fai1.id, FaiDecisionInput(reason='no'))
            rejected = await esop_service.reject_fai(db, fai1.id, FaiDecisionInput(reason='高度超差需调模'))
            assert rejected.status == FaiStatus.REJECTED.value

        # Still blocked after reject
        with (
            patch('backend.plugin.scheduling.service.workforce_service.workforce_service.enforce_access', side_effect=noop_workforce),
            patch.object(ProductionExecutionService, '_operator_id', return_value=ids['op_user']),
        ):
            with pytest.raises(errors.ConflictError, match='FAI_APPROVAL_REQUIRED'):
                await production_execution_service.start(db, ids['wo'], ids['wo_op1'], StartProductionExecution())

        # Re-submit attempt 2 and QA approves
        with patch.object(EsopService, '_operator_id', return_value=ids['op_user']):
            fai2 = await esop_service.submit_fai(
                db,
                ids['wo'],
                ids['wo_op1'],
                SubmitFaiInput(
                    sample_quantity=Decimal('3'),
                    measurements=[FaiMeasurementItem(param_name='高度', spec='10.0±0.1', measured_value='10.02', passed=True)],
                    result_summary='调模后合格',
                ),
            )
            assert fai2.attempt_no == 2

        with patch.object(EsopService, '_operator_id', return_value=ids['qa_user']):
            approved = await esop_service.approve_fai(db, fai2.id, FaiDecisionInput(reason='复测合格放行'))
            assert approved.status == FaiStatus.APPROVED.value

        # Now start succeeds!
        with (
            patch('backend.plugin.scheduling.service.workforce_service.workforce_service.enforce_access', side_effect=noop_workforce),
            patch.object(ProductionExecutionService, '_operator_id', return_value=ids['op_user']),
        ):
            exe = await production_execution_service.start(db, ids['wo'], ids['wo_op1'], StartProductionExecution())
            assert exe.id > 0

        # Backward compatibility: operation 2 has NO eSOP snapshot -> gate passes immediately
        gate2 = await esop_service.gate_status(db, ids['wo'], ids['wo_op2'], ids['op_user'])
        assert gate2.has_esop is False
        assert gate2.can_start is True

    asyncio.run(run())


def test_fai_override_by_independent_user_unblocks_gate() -> None:
    session = _make_memory_db()
    ids = _seed_fixtures(session)
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        with patch.object(EsopService, '_operator_id', return_value=ids['qa_user']):
            doc = await esop_service.create_document(
                db,
                CreateEsopDocument(
                    doc_code='ESOP-OVR',
                    doc_title='例外放行测试SOP',
                    version='V1.0',
                    operation_id=ids['op1'],
                    content_type=EsopContentType.STEP_GUIDE,
                    steps=[EsopStepItem(step_no=1, title='步骤1', instruction='按指导操作')],
                ),
            )
            await esop_service.publish_document(db, doc.id)
        wo = session.get(WorkOrder, ids['wo'])
        assert wo is not None
        await esop_service.freeze_snapshots_for_order(db, wo)

        with patch.object(EsopService, '_operator_id', return_value=ids['op_user']):
            await esop_service.confirm_esop(db, ids['wo'], ids['wo_op1'], ConfirmEsopInput(step_ack_count=1))
            fai = await esop_service.submit_fai(
                db, ids['wo'], ids['wo_op1'], SubmitFaiInput(sample_quantity=Decimal('1'))
            )
            with pytest.raises(errors.ConflictError, match='FAI_APPROVER_MUST_DIFFER_FROM_SUBMITTER'):
                await esop_service.override_fai(db, fai.id, FaiOverrideInput(reason='self override blocked'))

        with patch.object(EsopService, '_operator_id', return_value=ids['qa_user']):
            ov = await esop_service.override_fai(db, fai.id, FaiOverrideInput(reason='工程总监签批让步试产'))
            assert ov.status == FaiStatus.OVERRIDDEN.value
            assert ov.override_by == ids['qa_user']

        gate = await esop_service.gate_status(db, ids['wo'], ids['wo_op1'], ids['op_user'])
        assert gate.can_start is True

    asyncio.run(run())
