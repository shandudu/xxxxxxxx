import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend.common.exception import errors
from backend.plugin.production.packaging_enums import HandlingUnitStatus, PackagingTaskStatus, WeightCheckResult
from backend.plugin.production.schema.packaging import ReopenHandlingUnit, ScanPackagingItem, SealHandlingUnit
from backend.plugin.production.service.packaging_service import PackagingService
from backend.plugin.trace.enums import LotStatus, QualityStatus


def setup_service(monkeypatch):
    hu = SimpleNamespace(id=1, task_id=2, status=HandlingUnitStatus.OPEN, quantity=Decimal('1'),
                         capacity=Decimal('10'), version=1, weight_result=WeightCheckResult.PASS,
                         gross_weight=Decimal('5'), tare_weight=Decimal('1'), net_weight=Decimal('4'))
    task = SimpleNamespace(id=2, status=PackagingTaskStatus.IN_PROGRESS, material_id=3,
                           lot_id=4, production_report_id=5, specification_id=6, packed_quantity=Decimal('1'),
                           planned_quantity=Decimal('10'))
    spec = SimpleNamespace(require_quality_release=True, require_weight_check=True, allow_partial_carton=True)
    monkeypatch.setattr(PackagingService, '_lock_hu_task', AsyncMock(return_value=(hu, task)))
    monkeypatch.setattr(PackagingService, '_spec', AsyncMock(return_value=spec))
    monkeypatch.setattr(PackagingService, '_hu_detail', AsyncMock(side_effect=lambda db, row: row))
    monkeypatch.setattr(PackagingService, '_operator_id', lambda: None)
    db = SimpleNamespace(scalar=AsyncMock(), flush=AsyncMock(), add=Mock())
    return db, hu, task


def test_scan_invalidates_weight_and_prevents_seal(monkeypatch):
    db, hu, task = setup_service(monkeypatch)
    lot = SimpleNamespace(id=4, material_id=3, status=LotStatus.ACTIVE,
                          quality_status=QualityStatus.PASS, expiry_date=None)
    db.scalar.side_effect = [None, None, None, lot]
    asyncio.run(PackagingService.scan_item(db, hu.id, ScanPackagingItem(
        code='LOT-1', quantity=Decimal('1'), idempotency_key='SCAN:123456789')))
    assert hu.quantity == task.packed_quantity == Decimal('2')
    assert hu.weight_result is None
    assert hu.gross_weight is hu.net_weight is hu.tare_weight is None
    with pytest.raises(errors.ConflictError):
        asyncio.run(PackagingService.seal_handling_unit(db, hu.id, SealHandlingUnit()))


def test_reopen_requires_new_weighing(monkeypatch):
    db, hu, task = setup_service(monkeypatch)
    hu.status = HandlingUnitStatus.SEALED
    task.status = PackagingTaskStatus.PACKED
    asyncio.run(PackagingService.reopen_handling_unit(db, hu.id, ReopenHandlingUnit(reason='检查箱内产品')))
    assert hu.status == HandlingUnitStatus.OPEN
    assert hu.weight_result is None
    with pytest.raises(errors.ConflictError):
        asyncio.run(PackagingService.seal_handling_unit(db, hu.id, SealHandlingUnit()))


def test_scan_retry_returns_original_without_changing_weight(monkeypatch):
    db, hu, task = setup_service(monkeypatch)
    db.scalar.return_value = SimpleNamespace(hu_id=1, scanned_code='LOT-1', quantity=Decimal('1'), scan_type='LOT')
    asyncio.run(PackagingService.scan_item(db, hu.id, ScanPackagingItem(
        code='LOT-1', quantity=Decimal('1'), idempotency_key='SCAN:123456789')))
    assert hu.quantity == task.packed_quantity == Decimal('1')
    assert hu.weight_result == WeightCheckResult.PASS
    db.add.assert_not_called()


def test_serial_duplicate_uses_locking_reads(monkeypatch):
    db, hu, _ = setup_service(monkeypatch)
    serial = SimpleNamespace(id=9, status='ACTIVE', quality_status='PASS')
    db.scalar.side_effect = [None, None, serial, 99]
    with pytest.raises(errors.ConflictError):
        asyncio.run(PackagingService.scan_item(db, hu.id, ScanPackagingItem(
            code='SN-1', idempotency_key='SCAN:123456789')))
    for call in db.scalar.call_args_list:
        assert call.args[0]._for_update_arg is not None
    db.add.assert_not_called()


def test_task_is_locked_before_hu(monkeypatch):
    calls = []
    hu = SimpleNamespace(task_id=2)

    async def get_hu(db, hu_id, *, lock=False):
        calls.append(('hu', lock))
        return hu

    async def get_task(db, task_id, *, lock=False):
        calls.append(('task', lock))
        return SimpleNamespace(id=task_id)

    monkeypatch.setattr(PackagingService, '_hu', get_hu)
    monkeypatch.setattr(PackagingService, '_task', get_task)
    asyncio.run(PackagingService._lock_hu_task(None, 1))
    assert calls == [('hu', False), ('task', True), ('hu', True)]


@pytest.mark.parametrize('open_units', [0, 1])
def test_only_last_open_hu_can_complete_task(monkeypatch, open_units):
    db, hu, task = setup_service(monkeypatch)
    task.packed_quantity = task.planned_quantity
    db.scalar.return_value = open_units
    asyncio.run(PackagingService.seal_handling_unit(db, hu.id, SealHandlingUnit()))
    assert hu.status == HandlingUnitStatus.SEALED
    assert task.status == (PackagingTaskStatus.IN_PROGRESS if open_units else PackagingTaskStatus.PACKED)
    assert db.flush.await_count == 2
