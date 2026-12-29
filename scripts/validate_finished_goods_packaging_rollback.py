"""Validate the finished-goods packaging workflow against MySQL and roll it back."""
from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select, text

from backend.common.exception import errors
from backend.database.db import async_db_session
from backend.plugin.demo.service.demo_service import demo_service
from backend.plugin.inventory.model import StockTransaction
from backend.plugin.production.packaging_enums import HandlingUnitStatus, PackagingInspectionResult, PackagingTaskStatus
from backend.plugin.production.schema.packaging import (
    CreateHandlingUnit, CreatePackagingSpecification, CreatePackagingTask, InspectHandlingUnit,
    PrintPackagingLabel, RecordPackagingWeight, ReopenHandlingUnit, ScanPackagingItem, SealHandlingUnit, StartPackagingRework,
)
from backend.plugin.production.schema.production import CreateProductionReport, CreateWorkOrder
from backend.plugin.production.service import packaging_service, production_service
from backend.plugin.trace.enums import QualityStatus
from backend.plugin.trace.model import MaterialLot


class _RollbackValidation(Exception):
    pass


async def validate() -> None:
    async with async_db_session() as db:
        try:
            async with db.begin():
                menu_permissions = (await db.execute(text(
                    "SELECT perms FROM sys_menu WHERE name IN "
                    "('MesPackaging','MesPackagingManage','MesPackagingExecute','MesPackagingInspect','MesPackagingRelease')"
                ))).scalars().all()
                tip_count = await db.scalar(text(
                    "SELECT COUNT(*) FROM sys_dict_data WHERE type_code='ui_tips' "
                    "AND value LIKE 'packaging.%' AND deleted=0"
                ))
                if len(menu_permissions) != 5 or tip_count != 10:
                    raise RuntimeError(
                        f'packaging migration metadata invalid: menu={len(menu_permissions)}, tips={tip_count}'
                    )
                data = await demo_service._ensure_master_data(db)
                bom, routing = await demo_service._ensure_definition(db, data)
                key = uuid4().hex[:8].upper()
                order = await production_service.create_order(db, CreateWorkOrder(
                    work_order_no=f'PKG-WO-{key}', product_material_id=data['finished'].id,
                    bom_id=bom.id, routing_id=routing.id, planned_quantity=Decimal('10'),
                ))
                await production_service.release_order(db, order.id)
                await production_service.start_order(db, order.id)
                report = await production_service.report_completion(db, CreateProductionReport(
                    report_no=f'PKG-RPT-{key}', idempotency_key=f'PKG-REPORT-{key}',
                    work_order_id=order.id, good_quantity=Decimal('10'), scrap_quantity=Decimal('0'),
                    warehouse_id=data['warehouse'].id, location_id=data['location'].id,
                    lot_no=f'PKG-LOT-{key}',
                ))
                lot = await db.get(MaterialLot, report.lot_id)
                lot.quality_status = QualityStatus.PASS
                spec = await packaging_service.create_specification(db, CreatePackagingSpecification(
                    spec_code=f'PKG-SPEC-{key}', spec_name='10 pcs weighted carton',
                    material_id=data['finished'].id, units_per_carton=Decimal('10'),
                    require_quality_release=True, require_weight_check=True,
                    target_gross_weight=Decimal('5'), weight_tolerance=Decimal('0.2'),
                    label_template_code='FG-CARTON-V1',
                ))
                task = await packaging_service.create_task(db, CreatePackagingTask(
                    production_report_id=report.id, specification_id=spec.id,
                    planned_quantity=Decimal('10'), idempotency_key=f'PKG-TASK-{key}',
                ))
                task = await packaging_service.create_task(db, CreatePackagingTask(
                    production_report_id=report.id, specification_id=spec.id,
                    planned_quantity=Decimal('10'), idempotency_key=f'PKG-TASK-{key}',
                ))
                await packaging_service.release_task(db, task.id)
                hu = await packaging_service.create_handling_unit(db, task.id, CreateHandlingUnit(capacity=Decimal('5')))
                second_hu = await packaging_service.create_handling_unit(db, task.id, CreateHandlingUnit(capacity=Decimal('5')))
                await packaging_service.scan_item(db, second_hu.id, ScanPackagingItem(
                    code=lot.lot_no, quantity=Decimal('5'), idempotency_key=f'PKG-SCAN-SECOND-{key}',
                ))
                await packaging_service.record_weight(db, second_hu.id, RecordPackagingWeight(
                    gross_weight=Decimal('5.1'), tare_weight=Decimal('0.5'), idempotency_key=f'PKG-WEIGHT-SECOND-{key}',
                ))
                await packaging_service.record_weight(db, hu.id, RecordPackagingWeight(
                    gross_weight=Decimal('5.1'), tare_weight=Decimal('0.5'),
                    idempotency_key=f'PKG-EARLY-WEIGHT-{key}',
                ))
                hu = await packaging_service.scan_item(db, hu.id, ScanPackagingItem(
                    code=lot.lot_no, quantity=Decimal('5'), idempotency_key=f'PKG-SCAN-{key}',
                ))
                if hu.weight_result is not None:
                    raise RuntimeError('adding contents preserved stale weighing result')
                try:
                    await packaging_service.seal_handling_unit(db, hu.id, SealHandlingUnit())
                except errors.ConflictError as exc:
                    if exc.msg != 'PACKAGING_WEIGHT_CHECK_NOT_PASSED':
                        raise
                else:
                    raise RuntimeError('seal accepted stale weighing result')
                hu = await packaging_service.scan_item(db, hu.id, ScanPackagingItem(
                    code=lot.lot_no, quantity=Decimal('5'), idempotency_key=f'PKG-SCAN-{key}',
                ))
                weight = await packaging_service.record_weight(db, hu.id, RecordPackagingWeight(
                    gross_weight=Decimal('5.1'), tare_weight=Decimal('0.5'),
                    idempotency_key=f'PKG-WEIGHT-{key}',
                ))
                hu = await packaging_service.seal_handling_unit(db, hu.id, SealHandlingUnit())
                current_task = await packaging_service.get_task(db, task.id)
                if current_task.status == PackagingTaskStatus.PACKED:
                    raise RuntimeError('first sealed carton prematurely completed a multi-carton task')
                await packaging_service.seal_handling_unit(db, second_hu.id, SealHandlingUnit())
                current_task = await packaging_service.get_task(db, task.id)
                if current_task.status != PackagingTaskStatus.PACKED:
                    raise RuntimeError('last sealed carton did not complete task')
                hu = await packaging_service.reopen_handling_unit(db, hu.id, ReopenHandlingUnit(reason='验证重新称重'))
                if hu.weight_result is not None:
                    raise RuntimeError('reopen preserved stale weighing result')
                try:
                    await packaging_service.seal_handling_unit(db, hu.id, SealHandlingUnit())
                except errors.ConflictError as exc:
                    if exc.msg != 'PACKAGING_WEIGHT_CHECK_NOT_PASSED':
                        raise
                else:
                    raise RuntimeError('reopened HU sealed without weighing again')
                await packaging_service.record_weight(db, hu.id, RecordPackagingWeight(
                    gross_weight=Decimal('5.1'), tare_weight=Decimal('0.5'),
                    idempotency_key=f'PKG-REWEIGHT-{key}',
                ))
                hu = await packaging_service.seal_handling_unit(db, hu.id, SealHandlingUnit())
                inspection = await packaging_service.inspect_handling_unit(db, hu.id, InspectHandlingUnit(
                    result=PackagingInspectionResult.PASS, idempotency_key=f'PKG-INSPECTION-{key}',
                ))
                await packaging_service.inspect_handling_unit(db, second_hu.id, InspectHandlingUnit(
                    result=PackagingInspectionResult.FAIL, appearance_passed=False, notes='Damaged outer carton',
                    idempotency_key=f'PKG-INSPECTION-SECOND-{key}',
                ))
                for attempt, outcome in [(1, PackagingInspectionResult.FAIL), (2, PackagingInspectionResult.PASS)]:
                    try:
                        await packaging_service.inspect_handling_unit(db, second_hu.id, InspectHandlingUnit(
                            result=PackagingInspectionResult.PASS, idempotency_key=f'PKG-BYPASS-{attempt}-{key}',
                        ))
                    except errors.ConflictError as exc:
                        if exc.msg != 'PACKAGING_HU_NOT_INSPECTABLE':
                            raise
                    else:
                        raise RuntimeError('quality hold bypassed repack')
                    request = StartPackagingRework(reason='Outer carton damaged', instructions='Replace and reseal carton',
                                                   idempotency_key=f'PKG-REWORK-{attempt}-{key}')
                    repack = await packaging_service.start_rework(db, second_hu.id, request)
                    retry = await packaging_service.start_rework(db, second_hu.id, request)
                    if retry.id != repack.id:
                        raise RuntimeError('repack retry duplicated record')
                    reopened = await packaging_service.get_handling_unit(db, second_hu.hu_code)
                    if reopened.status != HandlingUnitStatus.OPEN or reopened.weight_result is not None or reopened.quantity != Decimal('5'):
                        raise RuntimeError('repack failed to invalidate weight or changed quantity')
                    try:
                        await packaging_service.scan_item(db, second_hu.id, ScanPackagingItem(
                            code=lot.lot_no, quantity=Decimal('1'), idempotency_key=f'PKG-REWORK-SCAN-{attempt}-{key}',
                        ))
                    except errors.ConflictError as exc:
                        if exc.msg != 'PACKAGING_REWORK_CONTENT_FROZEN':
                            raise
                    else:
                        raise RuntimeError('repack allowed product quantity changes')
                    await packaging_service.record_weight(db, second_hu.id, RecordPackagingWeight(
                        gross_weight=Decimal('5.1'), tare_weight=Decimal('0.5'),
                        idempotency_key=f'PKG-REWORK-WEIGHT-{attempt}-{key}',
                    ))
                    await packaging_service.seal_handling_unit(db, second_hu.id, SealHandlingUnit())
                    await packaging_service.inspect_handling_unit(db, second_hu.id, InspectHandlingUnit(
                        result=outcome, appearance_passed=outcome == PackagingInspectionResult.PASS,
                        notes='Replaced carton and checked sealing', idempotency_key=f'PKG-RETEST-{attempt}-{key}',
                    ))
                reworks = await packaging_service.history(db, second_hu.id, 'REWORK')
                if reworks.total != 2 or any(not row['reinspection_id'] for row in reworks.items):
                    raise RuntimeError('repack history lost a reinspection link')
                inspections = await packaging_service.history(db, second_hu.id, 'INSPECTION')
                if [row['result'] for row in inspections.items] != ['PASS', 'FAIL', 'FAIL']:
                    raise RuntimeError('repack overwrote previous inspection facts')
                await packaging_service.print_label(db, hu.id, PrintPackagingLabel(
                    idempotency_key=f'PKG-LABEL-{key}', copies=1,
                ))
                transaction_count_before = await db.scalar(select(func.count(StockTransaction.id)))
                task = await packaging_service.release_to_stock(db, task.id)
                transaction_count_after = await db.scalar(select(func.count(StockTransaction.id)))
                expected_hu_id = hu.id
                hu = await packaging_service.get_handling_unit(db, f'  {hu.hu_code.lower()}  ')
                if hu.id != expected_hu_id or hu.task_id != task.id:
                    raise RuntimeError('HU lookup normalization or task association failed')
                page = await packaging_service.list_tasks(db, page=1, size=1)
                if page.total < 1 or len(page.items) != 1 or page.items[0].handling_units:
                    raise RuntimeError('packaging summary pagination failed')
                empty_page = await packaging_service.list_tasks(db, page=999999, size=1)
                if empty_page.items:
                    raise RuntimeError('packaging empty page failed')
                label = await packaging_service.label_document(db, hu.id)
                if label.hu_code != hu.hu_code or label.quantity != hu.quantity or not label.material_code:
                    raise RuntimeError('printable label document failed')
                if not label.unit or not label.lots or label.lots[0].lot_no != lot.lot_no:
                    raise RuntimeError('label unit/lot provenance failed')
                for request, error_key in (
                    (PrintPackagingLabel(idempotency_key=f'PKG-STALE-{key}', expected_version=label.version + 1), 'PACKAGING_LABEL_PREVIEW_STALE'),
                    (PrintPackagingLabel(idempotency_key=f'PKG-REPRINT-{key}'), 'PACKAGING_LABEL_REPRINT_REASON_REQUIRED'),
                ):
                    try:
                        await packaging_service.print_label(db, hu.id, request)
                    except errors.ConflictError as exc:
                        if exc.msg != error_key:
                            raise
                    else:
                        raise RuntimeError(f'missing print guard: {error_key}')
                dashboard = await packaging_service.dashboard(db)
                if dashboard.released_tasks < 1:
                    raise RuntimeError('packaging SQL dashboard aggregation failed')
                if task.status != PackagingTaskStatus.RELEASED_TO_STOCK:
                    raise RuntimeError(f'unexpected task status: {task.status}')
                for kind, expected in [('SCAN', 1), ('WEIGHT', 3), ('INSPECTION', 1), ('LABEL', 1)]:
                    history = await packaging_service.history(db, hu.id, kind, page=1, size=1)
                    if history.total != expected or len(history.items) != 1 or history.items[0]['hu_id'] != hu.id:
                        raise RuntimeError(f'HU history count or isolation failed: {kind}')
                    empty_history = await packaging_service.history(db, hu.id, kind, page=9999, size=1)
                    if empty_history.items:
                        raise RuntimeError('HU history pagination failed')
                    if kind == 'SCAN':
                        row = history.items[0]
                        if row['scanned_code'] != lot.lot_no or row['quantity'] != Decimal('5') or 'scan_key' in row:
                            raise RuntimeError('scan history payload or idempotency failed')
                if hu.status != HandlingUnitStatus.STORED or hu.quantity != Decimal('5'):
                    raise RuntimeError(f'unexpected HU result: {hu.status}/{hu.quantity}')
                if len(hu.contents) != 1 or weight.result != 'PASS' or inspection.result != 'PASS':
                    raise RuntimeError('idempotency, weight, or inspection validation failed')
                if task.stock_transaction_id != report.stock_transaction_id:
                    raise RuntimeError('packaging release did not preserve production stock transaction')
                if transaction_count_after != transaction_count_before:
                    raise RuntimeError('packaging release duplicated finished-goods inventory')
                print(
                    f'PACKAGING_RUN_OK task={task.task_no} hu={hu.hu_code} quantity={hu.quantity} '
                    f'weight={weight.result} inspection={inspection.result} stock_tx={task.stock_transaction_id}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('PACKAGING_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(validate())
