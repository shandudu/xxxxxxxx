import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import OperationalError

from backend.common.exception import errors
from backend.plugin.bom.service.bom_service import BomService
from backend.plugin.operation_material.service.operation_material_service import OperationMaterialService
from backend.plugin.production.enums import WorkOrderStatus
from backend.plugin.production.service.engineering_guard import EngineeringGuard, engineering_conflicts
from backend.plugin.production.service.production_service import ProductionService
from backend.plugin.routing.service.routing_service import RoutingService
from backend.utils.timezone import timezone


def result(rows):
    return SimpleNamespace(all=lambda: rows)


@pytest.mark.parametrize('status', ['SUBMITTED', 'APPROVED', 'APPLIED', 'CANCELLED'])
@pytest.mark.parametrize('identifiers', [{'bom_id': 11}, {'routing_id': 12}, {'bom_id': 11, 'routing_id': 12}])
def test_every_ecotarget_edit_is_frozen(monkeypatch, status, identifiers):
    change = SimpleNamespace(status=status, product_material_id=7)
    monkeypatch.setattr(EngineeringGuard, '_targets', AsyncMock(return_value=[change]))
    with pytest.raises(errors.ConflictError, match='ECO_TARGET_FROZEN'):
        asyncio.run(EngineeringGuard.ensure_editable(None, **identifiers))


def test_draft_target_can_edit_but_cannot_change_product(monkeypatch):
    monkeypatch.setattr(EngineeringGuard, '_targets', AsyncMock(return_value=[
        SimpleNamespace(status='DRAFT', product_material_id=7),
    ]))
    asyncio.run(EngineeringGuard.ensure_editable(None, bom_id=11, new_product_id=7))
    with pytest.raises(errors.ConflictError, match='ECO_PRODUCT_CHANGE_FORBIDDEN'):
        asyncio.run(EngineeringGuard.ensure_editable(None, bom_id=11, new_product_id=8))


@pytest.mark.parametrize('policy,targets,blocked', [(False, [], False), (True, [], True), (False, [object()], True)])
def test_regular_publication_requires_eco_when_managed(monkeypatch, policy, targets, blocked):
    monkeypatch.setattr(EngineeringGuard, 'enabled', AsyncMock(return_value=policy))
    monkeypatch.setattr(EngineeringGuard, '_targets', AsyncMock(return_value=targets))
    action = EngineeringGuard.ensure_publication_allowed(None, 7, bom_id=11, routing_id=12)
    if blocked:
        with pytest.raises(errors.ConflictError, match='ECO_PUBLICATION_REQUIRED'):
            asyncio.run(action)
    else:
        asyncio.run(action)


def test_product_and_header_reads_are_current_and_ordered(monkeypatch):
    product = SimpleNamespace(id=7)
    bom = SimpleNamespace(id=11, product_material_id=7)
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[7, product, bom]))
    monkeypatch.setattr(EngineeringGuard, '_targets', AsyncMock(return_value=[]))
    assert asyncio.run(EngineeringGuard.lock_bom(db, 11, for_edit=True)) is bom
    statements = [call.args[0] for call in db.scalar.await_args_list]
    assert statements[0]._for_update_arg is None  # Lock-order hint only.
    assert all(statement._for_update_arg is not None for statement in statements[1:])
    assert all(statement._execution_options['populate_existing'] for statement in statements[1:])
    assert 'mes_material' in str(statements[1])
    assert 'mes_bom' in str(statements[2])


def test_reassigned_header_metadata_is_not_used_as_authority(monkeypatch):
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[7, SimpleNamespace(id=11, product_material_id=8)]))
    monkeypatch.setattr(EngineeringGuard, 'lock_material', AsyncMock())
    with pytest.raises(errors.ConflictError, match='ECO_CONCURRENT_RETRY'):
        asyncio.run(EngineeringGuard.lock_bom(db, 11, for_edit=True))


@pytest.mark.parametrize('number', [1205, 1213, 3572])
def test_mysql_lock_conflicts_are_retryable(number):
    original = Exception(number, 'lock conflict')

    @engineering_conflicts
    async def conflict():
        raise OperationalError('statement', {}, original)

    with pytest.raises(errors.ConflictError, match='ECO_CONCURRENT_RETRY'):
        asyncio.run(conflict())


def test_unrelated_database_failure_is_not_misreported():
    @engineering_conflicts
    async def broken():
        raise OperationalError('statement', {}, Exception(1054, 'unknown column'))

    with pytest.raises(OperationalError):
        asyncio.run(broken())


def setup_order(monkeypatch, *, policy=False, routing_type='STANDARD', bom_defaults=None, routing_defaults=None):
    product = SimpleNamespace(id=7, status='ACTIVE', producible=True)
    bom = SimpleNamespace(id=11, product_material_id=7, status='ACTIVE', effective_from=None, effective_to=None)
    routing = SimpleNamespace(id=12, product_material_id=7, status='ACTIVE', routing_type=routing_type,
                              effective_from=None, effective_to=None)
    at = datetime(2026, 10, 1, 12, tzinfo=timezone.tz_info)
    obj = SimpleNamespace(product_material_id=7, bom_id=11, routing_id=12,
                          planned_start_at=at, planned_end_at=at + timedelta(days=1))
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[bom, routing]), scalars=AsyncMock(side_effect=[
        result([11] if bom_defaults is None else bom_defaults),
        result([12] if routing_defaults is None else routing_defaults),
    ]))
    monkeypatch.setattr(EngineeringGuard, 'lock_material', AsyncMock(return_value=product))
    monkeypatch.setattr(EngineeringGuard, 'enabled', AsyncMock(return_value=policy))
    return db, obj, bom, routing


def test_legacy_policy_off_allows_active_nondefault_versions(monkeypatch):
    db, obj, bom, routing = setup_order(monkeypatch)
    assert asyncio.run(EngineeringGuard.check_new_order(db, obj))[1:] == (bom, routing)
    db.scalars.assert_not_awaited()


@pytest.mark.parametrize('kind', ['bom', 'routing'])
@pytest.mark.parametrize('window', ['future', 'expired'])
def test_every_new_order_checks_effectivity_even_with_policy_off(monkeypatch, kind, window):
    db, obj, bom, routing = setup_order(monkeypatch)
    header = bom if kind == 'bom' else routing
    if window == 'future':
        header.effective_from = obj.planned_start_at + timedelta(seconds=1)
    else:
        header.effective_to = obj.planned_start_at - timedelta(seconds=1)
    with pytest.raises(errors.ConflictError, match=f'{kind.upper()}_NOT_EFFECTIVE'):
        asyncio.run(EngineeringGuard.check_new_order(db, obj))


@pytest.mark.parametrize('kind', ['bom', 'routing'])
@pytest.mark.parametrize('defaults', [[], [99], [11, 99]])
def test_eco_new_order_requires_unique_current_default(monkeypatch, kind, defaults):
    options = {f'{kind}_defaults': defaults}
    db, obj, _, _ = setup_order(monkeypatch, policy=True, **options)
    with pytest.raises(errors.ConflictError, match=f'ECO_CURRENT_{kind.upper()}_REQUIRED'):
        asyncio.run(EngineeringGuard.check_new_order(db, obj))


def test_nonstandard_route_not_subject_to_standard_default_gate(monkeypatch):
    db, obj, _, _ = setup_order(monkeypatch, policy=True, routing_type='REWORK', routing_defaults=[])
    asyncio.run(EngineeringGuard.check_new_order(db, obj))
    assert db.scalars.await_count == 1  # BOM remains controlled.


def test_new_order_rejects_reverse_dates_and_accepts_naive_local_dates(monkeypatch):
    db, obj, _, _ = setup_order(monkeypatch)
    obj.planned_start_at = obj.planned_start_at.replace(tzinfo=None)
    obj.planned_end_at = obj.planned_end_at.replace(tzinfo=None)
    asyncio.run(EngineeringGuard.check_new_order(db, obj))
    db.scalar.reset_mock(side_effect=True)
    _, _, bom, routing = setup_order(monkeypatch)
    db.scalar.side_effect = [bom, routing]
    obj.planned_end_at = obj.planned_start_at - timedelta(seconds=1)
    with pytest.raises(errors.ConflictError, match='WORK_ORDER_INVALID_DATES'):
        asyncio.run(EngineeringGuard.check_new_order(db, obj))


@pytest.mark.parametrize('service,method,args', [
    (BomService, 'update_bom', (11, SimpleNamespace(product_material_id=7))),
    (BomService, 'add_item', (11, object())),
    (BomService, 'update_item', (11, 13, object())),
    (BomService, 'delete_item', (11, 13)),
    (BomService, 'activate_bom', (11,)),
    (BomService, 'deactivate_bom', (11,)),
    (BomService, 'set_default_bom', (11,)),
    (RoutingService, 'update_routing', (12, SimpleNamespace(product_material_id=7))),
    (RoutingService, 'add_routing_operation', (12, object())),
    (RoutingService, 'update_routing_operation', (12, 14, object())),
    (RoutingService, 'delete_routing_operation', (12, 14)),
    (RoutingService, 'reorder_routing_operations', (12, object())),
    (RoutingService, 'activate_routing', (12, object())),
    (RoutingService, 'deactivate_routing', (12,)),
    (RoutingService, 'set_default_routing', (12,)),
])
def test_all_existing_mutation_routes_reach_guard_first(monkeypatch, service, method, args):
    guard = '_lock_bom' if service is BomService else '_lock_routing'
    monkeypatch.setattr(service, guard, AsyncMock(side_effect=errors.ConflictError(msg='GUARD_CALLED')))
    with pytest.raises(errors.ConflictError, match='GUARD_CALLED'):
        asyncio.run(getattr(service, method)(None, *args))


@pytest.mark.parametrize('method,args', [
    ('add_requirement', (21, object())), ('update_requirement', (21, 22, object())),
    ('delete_requirement', (21, 22)),
])
def test_all_plan_detail_mutations_reach_target_freeze_gate(monkeypatch, method, args):
    plan = SimpleNamespace(id=21, bom_id=11, routing_id=12, status='DRAFT')
    monkeypatch.setattr(OperationMaterialService, 'get_model', AsyncMock(return_value=plan))
    monkeypatch.setattr(OperationMaterialService, '_editable', AsyncMock(side_effect=errors.ConflictError(msg='ECO_TARGET_FROZEN')))
    with pytest.raises(errors.ConflictError, match='ECO_TARGET_FROZEN'):
        asyncio.run(getattr(OperationMaterialService, method)(None, *args))


def test_plan_status_deactivation_cannot_bypass_eco(monkeypatch):
    plan = SimpleNamespace(id=21, bom_id=11, routing_id=12, status='ACTIVE')
    monkeypatch.setattr(OperationMaterialService, 'get_model', AsyncMock(return_value=plan))
    monkeypatch.setattr(EngineeringGuard, 'lock_bom', AsyncMock(return_value=SimpleNamespace(product_material_id=7)))
    monkeypatch.setattr(EngineeringGuard, 'ensure_publication_allowed', AsyncMock(side_effect=errors.ConflictError(msg='ECO_PUBLICATION_REQUIRED')))
    with pytest.raises(errors.ConflictError, match='ECO_PUBLICATION_REQUIRED'):
        asyncio.run(OperationMaterialService.status(None, 21, 'INACTIVE'))


def test_existing_draft_release_requires_impact_confirmation(monkeypatch):
    order = SimpleNamespace(id=31, status=WorkOrderStatus.DRAFT)
    db = SimpleNamespace(scalar=AsyncMock(return_value=order), flush=AsyncMock())
    monkeypatch.setattr(EngineeringGuard, 'check_release', AsyncMock(side_effect=errors.ConflictError(msg='ECO_IMPACT_REVIEW_REQUIRED')))
    with pytest.raises(errors.ConflictError, match='ECO_IMPACT_REVIEW_REQUIRED'):
        asyncio.run(ProductionService.release_order(db, 31))
    assert order.status == WorkOrderStatus.DRAFT
    db.flush.assert_not_awaited()


def test_release_replay_does_not_block_already_released_work(monkeypatch):
    order = SimpleNamespace(id=31, status=WorkOrderStatus.RELEASED)
    db = SimpleNamespace(scalar=AsyncMock(return_value=order))
    check = AsyncMock(side_effect=AssertionError('Do not recheck existing release'))
    monkeypatch.setattr(EngineeringGuard, 'check_release', check)
    monkeypatch.setattr(ProductionService, 'get_order', AsyncMock(return_value=order))
    assert asyncio.run(ProductionService.release_order(db, 31)) is order
    check.assert_not_awaited()
