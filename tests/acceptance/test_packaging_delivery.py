import asyncio
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.common.exception import errors
from backend.plugin.production.packaging_enums import (
    HandlingUnitStatus, PackagingTaskStatus, PackagingSpecStatus, PackagingScanType, WeightCheckResult,
)
from backend.plugin.production.schema.packaging import PrintPackagingLabel
from backend.plugin.production.service.packaging_service import PackagingService


def test_hu_lookup_normalizes_code_and_filters_deleted(monkeypatch):
    hu = object()
    detail = AsyncMock(return_value='detail')
    monkeypatch.setattr(PackagingService, '_hu_detail', detail)
    db = SimpleNamespace(scalar=AsyncMock(return_value=hu))
    assert asyncio.run(PackagingService.get_handling_unit(db, '  hu-carton-001\r\n')) == 'detail'
    sql = str(db.scalar.call_args.args[0].compile(compile_kwargs={'literal_binds': True}))
    assert "hu_code = 'HU-CARTON-001'" in sql and 'deleted = 0' in sql
    detail.assert_awaited_once_with(db, hu)


@pytest.mark.parametrize('code', ['', ' \r\n ', 'X' * 121])
def test_hu_lookup_invalid_code_does_not_query(code):
    db = SimpleNamespace(scalar=AsyncMock())
    with pytest.raises(errors.RequestError):
        asyncio.run(PackagingService.get_handling_unit(db, code))
    db.scalar.assert_not_awaited()


def test_hu_lookup_missing_is_not_found():
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))
    with pytest.raises(errors.NotFoundError):
        asyncio.run(PackagingService.get_handling_unit(db, 'UNKNOWN-HU'))


def test_scan_history_serializes_public_fields_and_limits_query(monkeypatch):
    monkeypatch.setattr(PackagingService, '_hu', AsyncMock())
    row = SimpleNamespace(id=3, hu_id=7, material_id=9, production_report_id=11,
                          scan_type='LOT', scanned_code='LOT-001', quantity=Decimal('5'),
                          lot_id=1, serial_id=None, created_time=datetime(2026, 9, 28),
                          scanned_by=None, scan_key='internal-key')
    db = SimpleNamespace(scalar=AsyncMock(return_value=1),
                         scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [row])))
    result = asyncio.run(PackagingService.history(db, 7, 'SCAN', page=2, size=10))
    assert result.total == 1 and result.kind == 'SCAN'
    assert result.items[0]['scanned_code'] == 'LOT-001'
    assert result.items[0]['quantity'] == Decimal('5')
    assert result.items[0]['scanned_by'] is None
    assert 'scan_key' not in result.items[0]
    statement = db.scalars.call_args.args[0]
    assert statement._limit_clause.value == 10
    assert statement._offset_clause.value == 10
    sql = str(statement.compile(compile_kwargs={'literal_binds': True}))
    assert 'hu_id = 7' in sql and 'deleted = 0' in sql
    assert 'created_time DESC' in sql and 'id DESC' in sql


@pytest.mark.parametrize('kind,page,size', [('UNKNOWN', 1, 20), ('SCAN', 0, 20), ('SCAN', 1, 101)])
def test_scan_history_invalid_query_is_rejected(kind, page, size):
    with pytest.raises(errors.RequestError):
        asyncio.run(PackagingService.history(None, 1, kind, page, size))


def test_task_list_is_bounded_and_does_not_load_hu_trees(monkeypatch):
    detail = AsyncMock()
    monkeypatch.setattr(PackagingService, '_task_detail', detail)
    db = SimpleNamespace(scalar=AsyncMock(return_value=0),
                         scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    page = asyncio.run(PackagingService.list_tasks(db, page=2, size=10))
    assert page.items == [] and page.page == 2 and page.total == 0
    statement = db.scalars.call_args.args[0]
    assert statement._limit_clause.value == 10
    assert statement._offset_clause.value == 10
    detail.assert_not_called()


def test_label_preview_blocks_quality_hold(monkeypatch):
    monkeypatch.setattr(PackagingService, '_hu', AsyncMock(return_value=SimpleNamespace(status='QUALITY_HOLD', hu_type='CARTON')))
    with pytest.raises(errors.ConflictError):
        asyncio.run(PackagingService.label_document(None, 1))


def test_print_rejects_stale_preview(monkeypatch):
    monkeypatch.setattr(PackagingService, '_hu', AsyncMock(return_value=SimpleNamespace(version=2)))
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))
    with pytest.raises(errors.ConflictError, match='PACKAGING_LABEL_PREVIEW_STALE'):
        asyncio.run(PackagingService.print_label(db, 1, PrintPackagingLabel(
            idempotency_key='LABEL-TEST-123', expected_version=1)))


def test_packaging_bilingual_statuses_cover_backend_enums():
    root = Path(__file__).resolve().parents[2] / 'frontend/apps/web-antdv-next/src/plugins/packaging/langs'
    for locale in ('zh-CN', 'en-US'):
        data = json.loads((root / locale / 'packaging.json').read_text(encoding='utf-8'))
        for key, enum in [('taskStatus', PackagingTaskStatus), ('huStatus', HandlingUnitStatus),
                          ('specStatus', PackagingSpecStatus), ('scanType', PackagingScanType),
                          ('weightStatus', WeightCheckResult)]:
            assert {item.value for item in enum} == set(data[key])
            assert all(data[key].values())
