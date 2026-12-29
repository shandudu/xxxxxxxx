"""ECO schemas, plugin discovery, and independent RBAC permissions.

HTTP identity and service stubs here deliberately do not claim JWT/Redis or
business verification; validate_engineering_change_mysql.py runs real services.
"""

import asyncio
import json
import tomllib
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.authentication import AuthCredentials
from starlette_context import request_cycle_context

from backend.common.exception.errors import AuthorizationError, ConflictError
from backend.common.security.jwt import DependsJwtAuth
from backend.core.conf import settings
from backend.database.db import get_db, get_db_transaction
from backend.plugin.production.schema.engineering import ConfirmEcoImpact, CreateEco, EcoActionInput

ROOT = Path(__file__).resolve().parents[2]
CREATE = {
    'source_bom_id': 1,
    'source_routing_id': 1,
    'new_bom_code': ' eco-bom-v2 ',
    'new_bom_version': ' v2 ',
    'new_routing_code': ' eco-routing-v2 ',
    'new_routing_version': ' v2 ',
    'effective_at': '2026-09-30T10:00:00',
    'reason': ' Change component quantity ',
    'idempotency_key': 'ECO-CREATE-1234',
}
ACTION = {'expected_version': 1, 'idempotency_key': 'ECO-ACTION-1234', 'reason': 'Engineering review'}


def test_eco_normalizes_codes_and_dates():
    value = CreateEco(**CREATE)
    assert value.new_bom_code == 'ECO-BOM-V2'
    assert value.new_routing_version == 'V2'
    assert value.reason == 'Change component quantity'
    assert isinstance(value.effective_at, datetime) and value.effective_at.tzinfo is not None


@pytest.mark.parametrize('field,value', [
    ('reason', '   '), ('source_bom_id', 0), ('source_routing_id', -1),
    ('new_bom_code', 'A/B'), ('new_bom_version', 'A B'), ('new_routing_code', 'A.B'),
    ('idempotency_key', 'short'), ('idempotency_key', 'A' * 181),
])
def test_eco_create_rejects_invalid_input(field, value):
    with pytest.raises(ValidationError):
        CreateEco(**(CREATE | {field: value}))


@pytest.mark.parametrize('field,value', [('expected_version', 0), ('reason', ' x '), ('idempotency_key', '')])
def test_eco_actions_require_version_reason_and_replay_key(field, value):
    with pytest.raises(ValidationError):
        EcoActionInput(**(ACTION | {field: value}))


@pytest.mark.parametrize('decision', ['KEEP_OLD', 'REPLAN_ACK'])
def test_eco_impact_decision_fixed_enum(decision):
    assert ConfirmEcoImpact(decision=decision, reason='Preserve engineering snapshot',
                            idempotency_key='ECO-IMPACT-1234').decision == decision


def test_eco_impact_does_not_allow_in_place_rebuild():
    with pytest.raises(ValidationError):
        ConfirmEcoImpact(decision='REBUILD', reason='Change engineering snapshot', idempotency_key='ECO-IMPACT-1234')


@pytest.mark.parametrize('exception,code,message', [
    (IntegrityError, 1062, 'ECO_IDEMPOTENCY_OR_VERSION_CONFLICT'),
    (OperationalError, 1205, 'ECO_CONCURRENT_RETRY'),
    (OperationalError, 1213, 'ECO_CONCURRENT_RETRY'),
    (OperationalError, 3572, 'ECO_CONCURRENT_RETRY'),
])
def test_eco_database_contention_becomes_retryable_conflict(exception, code, message):
    from backend.plugin.production.service.engineering_service import engineering_conflicts

    async def fails():
        raise exception('SQL', {}, Exception(code, 'simulated database conflict'))

    with pytest.raises(ConflictError) as result:
        asyncio.run(engineering_conflicts(fails)())
    assert result.value.msg == message


def test_eco_unexpected_foreign_key_error_is_not_masked():
    from backend.plugin.production.service.engineering_service import engineering_conflicts

    async def fails():
        raise IntegrityError('SQL', {}, Exception(1452, 'foreign key mismatch'))

    with pytest.raises(IntegrityError):
        asyncio.run(engineering_conflicts(fails)())


def test_eco_snapshot_digest_ignores_dictionary_order_and_decimal_scale():
    from decimal import Decimal
    from backend.plugin.production.service.engineering_service import EngineeringService

    assert EngineeringService.digest({'quantity': Decimal('2.000000'), 'active': True}) == \
        EngineeringService.digest({'active': True, 'quantity': Decimal('2')})


def test_routing_activation_flushes_before_current_read_default_switch(monkeypatch):
    from backend.plugin.routing.service.routing_service import RoutingService
    from backend.plugin.routing.schema.routing import ActivateRoutingParam

    row = SimpleNamespace(id=1, status='DRAFT')
    db = SimpleNamespace(flush=AsyncMock())
    monkeypatch.setattr(RoutingService, '_lock_routing', AsyncMock(return_value=row))
    monkeypatch.setattr(RoutingService, '_validate_routing', AsyncMock(return_value=[]))

    async def current_read_default(_db, routing_id):
        assert _db.flush.await_count >= 1, 'A refresh under autoflush=False would discard the new ACTIVE state'
        assert row.status == 'ACTIVE' and routing_id == row.id
        return row

    monkeypatch.setattr(RoutingService, 'set_default_routing', current_read_default)
    asyncio.run(RoutingService.activate_routing(db, row.id, ActivateRoutingParam(set_as_default=True)))


def test_production_plugin_discovers_eco_once_with_authentication():
    from backend.common.dataclasses import PluginEntry
    from backend.plugin.router import inject_extend_router
    from backend.app.admin.api.v1.mes import router

    root = ROOT / 'backend/plugin/production'
    config = tomllib.loads((root / 'plugin.toml').read_text(encoding='utf-8'))
    api_files = {path.stem for path in (root / 'api').rglob('*.py') if path.stem != '__init__'}
    assert api_files == set(config['api'])
    assert config['api']['eco']['prefix'] == '/eco'
    inject_extend_router(PluginEntry(name='production', extend='admin', api=config['api']))
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    paths = {path: methods for path, methods in app.openapi()['paths'].items() if '/eco/' in path}
    operations = [operation for methods in paths.values() for operation in methods.values()]
    assert len(operations) == 13
    assert all(operation.get('security') for operation in operations)
    assert len({operation['operationId'] for operation in operations}) == 13


def test_eco_errors_have_bilingual_actual_loader_namespace():
    root = ROOT / 'frontend/apps/web-antdv-next/src/locales/langs'
    zh = json.loads((root / 'zh-CN/apiErrors.json').read_text(encoding='utf-8'))
    en = json.loads((root / 'en-US/apiErrors.json').read_text(encoding='utf-8'))
    assert set(zh) == set(en)
    assert {'ECO_TARGET_FROZEN', 'ECO_PUBLICATION_REQUIRED', 'ECO_IMPACT_REVIEW_REQUIRED'} <= set(zh)


CASES = [
    ('GET', '/policies/1', None, 'policy', 'view'),
    ('PUT', '/policies/1', {'required': True}, 'set_policy', 'policy'),
    ('GET', '/changes', None, 'list', 'view'),
    ('POST', '/changes', CREATE, 'create', 'create'),
    ('GET', '/changes/1', None, 'get', 'view'),
    ('GET', '/changes/1/impacts', None, 'impacts', 'view'),
    ('GET', '/changes/1/impact-preview', None, 'preview', 'view'),
    ('POST', '/changes/1/submit', ACTION, 'action', 'submit'),
    ('POST', '/changes/1/approve', ACTION, 'action', 'approve'),
    ('POST', '/changes/1/reject', ACTION, 'action', 'approve'),
    ('POST', '/changes/1/cancel', ACTION, 'action', 'submit'),
    ('POST', '/changes/1/apply', ACTION, 'action', 'apply'),
    ('POST', '/changes/1/impacts/1/confirm',
     {'decision': 'KEEP_OLD', 'reason': 'Preserve old engineering', 'idempotency_key': 'ECO-CONFIRM-1234'},
     'confirm', 'impact'),
]


@pytest.mark.parametrize('verb,path,payload,method,permission', CASES)
@pytest.mark.parametrize('identity', ['anonymous', 'wrong_role', 'disabled_role', 'disabled_menu', 'not_staff', 'authorized'])
def test_eco_independent_role_permissions(monkeypatch, verb, path, payload, method, permission, identity):
    from backend.plugin.production.api.v1.mes.eco import router
    from backend.plugin.production.service.engineering_service import engineering_service

    monkeypatch.setattr(settings, 'RBAC_ROLE_MENU_MODE', True)
    for field in ('RBAC_ROLE_MENU_EXCLUDE', 'TOKEN_REQUEST_PATH_EXCLUDE', 'TOKEN_REQUEST_PATH_EXCLUDE_PATTERN'):
        monkeypatch.setattr(settings, field, [])
    handler = AsyncMock(side_effect=HTTPException(status_code=418, detail='AUTHORIZED_SERVICE_REACHED'))
    monkeypatch.setattr(engineering_service, method, handler)
    app = FastAPI()
    app.include_router(router, prefix='/api/v1/mes/eco')

    @app.middleware('http')
    async def identity_context(request, call_next):
        with request_cycle_context({'user_id': 101}):
            menu = SimpleNamespace(id=1, perms='mes:production:execute' if identity == 'wrong_role'
                                   else f'mes:eco:{permission}', status=identity != 'disabled_menu')
            role = SimpleNamespace(status=identity != 'disabled_role', menus=[menu])
            request.scope['user'] = SimpleNamespace(is_superuser=False, is_staff=identity != 'not_staff', roles=[role])
            request.scope['auth'] = AuthCredentials([] if identity == 'anonymous' else ['authenticated'])
            return await call_next(request)

    async def test_identity(request: Request):
        if not request.auth.scopes:
            raise HTTPException(status_code=401)
        return 'isolated-eco-test-identity'

    async def no_database():
        yield None

    async def forbidden(request, exc):
        return JSONResponse({'code': 403, 'msg': exc.msg}, status_code=403)

    app.dependency_overrides[DependsJwtAuth.dependency] = test_identity
    app.dependency_overrides[get_db] = no_database
    app.dependency_overrides[get_db_transaction] = no_database
    app.add_exception_handler(AuthorizationError, forbidden)

    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            return await client.request(verb, '/api/v1/mes/eco' + path, json=payload)

    response = asyncio.run(request())
    allowed = identity == 'authorized' or (verb == 'GET' and identity == 'not_staff')
    expected = 401 if identity == 'anonymous' else 418 if allowed else 403
    assert response.status_code == expected, response.text
    assert handler.await_count == int(allowed)
