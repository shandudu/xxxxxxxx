import asyncio
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from backend.common.exception import errors
from backend.plugin.production.schema.packaging import CreateHandlingUnit
from backend.plugin.production.service.packaging_service import PackagingService
from backend.plugin.sales.schema.pallet import GroupPallet, UngroupPallet
from backend.plugin.sales.service.hu_shipping_service import HuShippingService
from backend.plugin.sales.service.pallet_service import PalletService


def box(id=1, parent=None, task=1, quantity='5'):
    return SimpleNamespace(id=id, hu_code=f'BOX-{id}', task_id=task, quantity=Decimal(quantity),
        capacity=Decimal('5'), parent_hu_id=parent, hu_type='CARTON', status='STORED', version=2)


def pallet():
    return SimpleNamespace(id=10, hu_code='PALLET-10', task_id=1, quantity=Decimal('10'),
        capacity=Decimal('10'), parent_hu_id=None, hu_type='PALLET', status='STORED', version=1)


def result(items):
    response = MagicMock(); response.all.return_value = items
    return response


def test_expand_complete_pallet_and_independent_carton(monkeypatch):
    parent, children, single = pallet(), [box(1, 10), box(2, 10)], box(3)
    monkeypatch.setattr(HuShippingService, 'lock_hus', AsyncMock(return_value=([parent, single], {1: 'TASK'})))
    db = SimpleNamespace(scalars=AsyncMock(return_value=result(children)))
    cartons, tasks, parents = asyncio.run(HuShippingService.lock_delivery_units(db, ['PALLET-10', 'BOX-3']))
    assert [hu.id for hu in cartons] == [1, 2, 3] and tasks == {1: 'TASK'} and parents == {10: parent}


@pytest.mark.parametrize('include_parent,exception,message', [
    (False, errors.ConflictError, 'PALLET_CHILD_REQUIRES_FULL_PALLET'),
    (True, errors.RequestError, 'DUPLICATE_HU_CODE'),
])
def test_grouped_child_cannot_allocate_separately(monkeypatch, include_parent, exception, message):
    inputs = [box(1, 10)] + ([pallet()] if include_parent else [])
    monkeypatch.setattr(HuShippingService, 'lock_hus', AsyncMock(return_value=(inputs, {})))
    with pytest.raises(exception, match=message):
        asyncio.run(HuShippingService.lock_delivery_units(None, [hu.hu_code for hu in inputs]))


@pytest.mark.parametrize('problem', ['empty', 'quantity', 'capacity', 'task', 'nested', 'shipped'])
def test_expansion_rejects_changed_membership(monkeypatch, problem):
    parent, children = pallet(), [box(1, 10), box(2, 10)]
    if problem == 'empty': children = []
    elif problem == 'quantity': parent.quantity += 1
    elif problem == 'capacity': parent.capacity += 1
    elif problem == 'task': children[1].task_id = 2
    elif problem == 'nested': children[1].hu_type = 'PALLET'
    elif problem == 'shipped': parent.status = 'SHIPPED'
    monkeypatch.setattr(HuShippingService, 'lock_hus', AsyncMock(return_value=([parent], {1: 'TASK'})))
    db = SimpleNamespace(scalars=AsyncMock(return_value=result(children)))
    with pytest.raises(errors.ConflictError, match='PALLET_MEMBERSHIP_CHANGED'):
        asyncio.run(HuShippingService.lock_delivery_units(db, ['PALLET-10']))


def test_expansion_limit_applies_after_multiple_pallets(monkeypatch):
    first, second = pallet(), pallet(); second.id = 11; second.hu_code = 'PALLET-11'
    first.quantity = first.capacity = second.quantity = second.capacity = Decimal('300')
    children = [[box(i, parent.id) for i in range(start, start+60)] for parent, start in [(first, 1), (second, 101)]]
    monkeypatch.setattr(HuShippingService, 'lock_hus', AsyncMock(return_value=([first, second], {})))
    db = SimpleNamespace(scalars=AsyncMock(side_effect=[result(children[0]), result(children[1])]))
    with pytest.raises(errors.RequestError, match='PALLET_EXPANSION_LIMIT'):
        asyncio.run(HuShippingService.lock_delivery_units(db, ['PALLET-10', 'PALLET-11']))


@pytest.mark.parametrize('problem', ['membership', 'parent_version', 'child_version', 'quantity', 'parent_code'])
def test_delivery_snapshot_checks_parent_and_every_child(problem):
    parent, child = pallet(), box(1, 10)
    row = SimpleNamespace(hu_id=1, hu_version=2, quantity=Decimal('5'), pallet_id=10,
        pallet_version=1, pallet_code='PALLET-10')
    if problem == 'membership': children = []
    else: children = [child]
    if problem == 'parent_version': parent.version += 1
    elif problem == 'child_version': child.version += 1
    elif problem == 'quantity': child.quantity += 1
    elif problem == 'parent_code': parent.hu_code = 'DIFFERENT'
    with pytest.raises(errors.ConflictError):
        HuShippingService.check_snapshots([row], children, {10: parent})


def test_legacy_carton_snapshot_still_valid():
    child = box()
    row = SimpleNamespace(hu_id=1, hu_version=2, quantity=Decimal('5'), pallet_id=None,
        pallet_version=None, pallet_code=None)
    HuShippingService.check_snapshots([row], [child], {})


@pytest.mark.parametrize('payload', [{'hu_type': 'PALLET'}, {'parent_hu_id': 1}])
def test_generic_packaging_api_cannot_bypass_grouping(payload):
    with pytest.raises(errors.ConflictError, match='PALLET_USE_GROUPING_API'):
        asyncio.run(PackagingService.create_handling_unit(None, 1, CreateHandlingUnit(**payload)))


@pytest.mark.parametrize('count', [0, 101])
def test_group_input_limits(count):
    with pytest.raises(ValidationError):
        GroupPallet(hu_codes=['BOX']*count, idempotency_key='12345678')


def test_ungroup_requires_version_reason_key():
    with pytest.raises(ValidationError):
        UngroupPallet(expected_version=0, reason='x', idempotency_key='short')


def test_fingerprint_and_history_snapshot_are_deterministic():
    assert PalletService.fingerprint({'a': 1, 'b': 2}) == PalletService.fingerprint({'b': 2, 'a': 1})
    assert PalletService.fingerprint({'a': 1}) != PalletService.fingerprint({'a': 2})
    children = [box(2), box(1)]
    snapshot = PalletService.snapshot(children)
    children[1].version += 1
    assert [row['id'] for row in snapshot] == [1, 2] and snapshot[0]['version'] == 2


def test_new_pallet_messages_have_bilingual_fallbacks():
    root = Path(__file__).resolve().parents[2] / 'frontend/apps/web-antdv-next/src'
    locales = [json.loads((root / f'plugins/sales/langs/{lang}/sales.json').read_text(encoding='utf-8'))
               for lang in ('zh-CN', 'en-US')]
    assert set(locales[0]['pallet']) == set(locales[1]['pallet'])
    errors = [json.loads((root / f'locales/langs/{lang}/apiErrors.json').read_text(encoding='utf-8'))
              for lang in ('zh-CN', 'en-US')]
    assert {'PALLET_MEMBERSHIP_CHANGED', 'PALLET_USE_GROUPING_API', 'PALLET_CHILD_REQUIRES_FULL_PALLET'} <= set(errors[0])
    assert set(errors[0]) == set(errors[1])
