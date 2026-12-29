"""Validate eSOP + First Article Inspection (FAI) against real MySQL 8 inside a rolled-back transaction."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select

from backend.app.admin.model.user import User
from backend.database.db import async_db_session
from backend.plugin.bom.model import Bom
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.enums import EsopContentType, FaiStatus, WorkOrderStatus
from backend.plugin.production.model import WorkOrder, WorkOrderOperation
from backend.plugin.production.schema.esop import (
    ConfirmEsopInput,
    CreateEsopDocument,
    EsopStepItem,
    FaiDecisionInput,
    FaiMeasurementItem,
    SubmitFaiInput,
)
from backend.plugin.production.service.esop_service import EsopService, esop_service
from backend.plugin.routing.model import Operation, Routing, WorkCenter


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suffix = uuid4().hex[:6].upper()
    async with async_db_session() as db:
        try:
            async with db.begin():
                users = list(
                    (
                        await db.scalars(
                            select(User).where(User.deleted == 0, User.status == 1).order_by(User.id).limit(2)
                        )
                    ).all()
                )
                if len(users) < 2:
                    u1 = User(username=f'esop_op_{suffix}', nickname='OP', password='x', salt=b's', status=1)
                    u2 = User(username=f'esop_qa_{suffix}', nickname='QA', password='x', salt=b's', status=1)
                    db.add_all([u1, u2])
                    await db.flush()
                    op_uid, qa_uid = u1.id, u2.id
                else:
                    op_uid, qa_uid = users[0].id, users[1].id

                unit = UnitOfMeasure(unit_code=f'U{suffix}', unit_name=f'件-{suffix}')
                cat = MaterialCategory(category_code=f'C{suffix}', category_name=f'分类-{suffix}')
                db.add_all([unit, cat])
                await db.flush()

                product = Material(
                    material_code=f'FG-ESOP-{suffix}',
                    material_name=f'测试顶盖-{suffix}',
                    material_type='FINISHED_GOOD',
                    category_id=cat.id,
                    base_unit_id=unit.id,
                    producible=True,
                )
                wc = WorkCenter(work_center_code=f'WC-ESOP-{suffix}', work_center_name=f'WC-{suffix}')
                op = Operation(operation_code=f'OP-ESOP-{suffix}', operation_name=f'冲压-{suffix}')
                db.add_all([product, wc, op])
                await db.flush()

                bom = Bom(
                    bom_code=f'BOM-E-{suffix}',
                    bom_version='V1',
                    product_material_id=product.id,
                    base_quantity=Decimal('1'),
                )
                routing = Routing(
                    routing_code=f'RT-E-{suffix}',
                    routing_name='RT',
                    routing_version='V1',
                    product_material_id=product.id,
                    base_quantity=Decimal('1'),
                )
                db.add_all([bom, routing])
                await db.flush()

                with patch.object(EsopService, '_operator_id', return_value=qa_uid):
                    v1 = await esop_service.create_document(
                        db,
                        CreateEsopDocument(
                            doc_code=f'ESOP-{suffix}',
                            doc_title='顶盖冲压作业指导书',
                            version='V1.0',
                            operation_id=op.id,
                            material_id=product.id,
                            content_type=EsopContentType.STEP_GUIDE,
                            steps=[EsopStepItem(step_no=1, title='上料检查', instruction='核对铝卷批号')],
                        ),
                    )
                    await esop_service.publish_document(db, v1.id)

                wo = WorkOrder(
                    work_order_no=f'WO-ESOP-{suffix}',
                    product_material_id=product.id,
                    bom_id=bom.id,
                    routing_id=routing.id,
                    planned_quantity=Decimal('50'),
                    product_code_snapshot=product.material_code,
                    product_name_snapshot=product.material_name,
                    bom_code_snapshot=bom.bom_code,
                    bom_version_snapshot=bom.bom_version,
                    routing_code_snapshot=routing.routing_code,
                    routing_version_snapshot=routing.routing_version,
                    status=WorkOrderStatus.RELEASED,
                )
                db.add(wo)
                await db.flush()

                wo_op = WorkOrderOperation(
                    work_order_id=wo.id,
                    sequence_no=10,
                    operation_id=op.id,
                    operation_code_snapshot=op.operation_code,
                    operation_name_snapshot=op.operation_name,
                    work_center_id=wc.id,
                )
                db.add(wo_op)
                await db.flush()

                snaps = await esop_service.freeze_snapshots_for_order(db, wo)
                assert len(snaps) == 1

                # Publish V2 — must supersede V1 without mutating frozen WO snapshot
                with patch.object(EsopService, '_operator_id', return_value=qa_uid):
                    v2 = await esop_service.create_document(
                        db,
                        CreateEsopDocument(
                            doc_code=f'ESOP-{suffix}',
                            doc_title='顶盖冲压作业指导书V2',
                            version='V2.0',
                            operation_id=op.id,
                            material_id=product.id,
                            content_type=EsopContentType.STEP_GUIDE,
                            steps=[EsopStepItem(step_no=1, title='新版检查', instruction='新版说明')],
                        ),
                    )
                    await esop_service.publish_document(db, v2.id)
                    assert (await esop_service.get_document(db, v1.id)).status == 'OBSOLETE'

                snap_list = await esop_service.list_order_snapshots(db, wo.id, op_uid)
                assert snap_list[0].version_snapshot == 'V1.0'
                assert snap_list[0].gate_passed is False

                with patch.object(EsopService, '_operator_id', return_value=op_uid):
                    await esop_service.confirm_esop(db, wo.id, wo_op.id, ConfirmEsopInput(step_ack_count=1))
                    fai = await esop_service.submit_fai(
                        db,
                        wo.id,
                        wo_op.id,
                        SubmitFaiInput(
                            sample_quantity=Decimal('2'),
                            measurements=[
                                FaiMeasurementItem(
                                    param_name='高度', spec='10.0±0.1', measured_value='10.01', passed=True
                                )
                            ],
                        ),
                    )
                    assert fai.status == FaiStatus.PENDING.value

                with patch.object(EsopService, '_operator_id', return_value=qa_uid):
                    approved = await esop_service.approve_fai(db, fai.id, FaiDecisionInput(reason='首件合格'))
                    assert approved.status == FaiStatus.APPROVED.value

                await esop_service.enforce_start_gate(db, wo.id, wo_op.id, op_uid)
                print(
                    f'ESOP_FAI_MYSQL_OK wo={wo.work_order_no} frozen_ver={snap_list[0].version_snapshot} '
                    f'fai={approved.fai_no} status={approved.status}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('ESOP_FAI_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
