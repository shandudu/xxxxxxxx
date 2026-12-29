"""Real routers + RBAC; identity and business services are isolated test doubles.

These tests do not validate JWT signatures, login, or database row-level permissions.
"""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.authentication import AuthCredentials
from starlette_context import request_cycle_context

from backend.common.exception.errors import AuthorizationError
from backend.common.security.jwt import DependsJwtAuth
from backend.core.conf import settings
from backend.database.db import get_db_transaction
from backend.plugin.finance.api.v1.erp.finance import router as finance_router
from backend.plugin.finance.service import finance_service
from backend.plugin.production.api.v1.mes.packaging import router as packaging_router
from backend.plugin.production.service import packaging_service
from backend.plugin.sales.api.v1.erp.hu_shipping import router as hu_router
from backend.plugin.sales.service.hu_shipping_service import hu_shipping_service
from backend.plugin.sales.service.pallet_service import pallet_service


CASES = [
    ('/erp/sales/pallets', None, pallet_service, 'list', 'erp:sales:view', 'mes:packaging:view'),
    ('/erp/sales/pallets/by-code/PALLET-TEST', None, pallet_service, 'get', 'erp:sales:view', 'mes:packaging:view'),
    ('/erp/sales/pallets/group', {'hu_codes': ['HU-TEST'], 'idempotency_key': 'PALLET:12345678'}, pallet_service, 'group', 'erp:sales:shipment', 'erp:sales:view'),
    ('/erp/sales/pallets/1/ungroup', {'expected_version': 1, 'reason': 'Change dispatch', 'idempotency_key': 'UNGROUP:12345678'}, pallet_service, 'ungroup', 'erp:sales:shipment', 'erp:sales:view'),
    ('/erp/sales/hu-shipping/policies/1', None, hu_shipping_service, 'policy', 'erp:sales:view', 'mes:packaging:view'),
    ('/erp/sales/hu-shipping/policies/1', {'required': True}, hu_shipping_service, 'set_policy', 'erp:sales:confirm', 'erp:sales:view'),
    ('/erp/sales/hu-picks', None, hu_shipping_service, 'list', 'erp:sales:view', 'mes:packaging:view'),
    ('/erp/sales/hu-picks/1', None, hu_shipping_service, 'get', 'erp:sales:view', 'mes:packaging:view'),
    ('/erp/sales/hu-shipping/by-code/HU-TEST', None, hu_shipping_service, 'trace', 'erp:sales:view', 'mes:packaging:view'),
    ('/erp/sales/hu-picks', {'sales_order_id': 1, 'sales_order_line_id': 1, 'hu_codes': ['HU-TEST'], 'idempotency_key': 'PICK:12345678'}, hu_shipping_service, 'create', 'erp:sales:shipment', 'erp:sales:view'),
    ('/erp/sales/hu-picks/1/scan', {'hu_code': 'HU-TEST'}, hu_shipping_service, 'scan', 'erp:sales:shipment', 'erp:sales:view'),
    ('/erp/sales/hu-picks/1/cancel', {'reason': 'Wrong order'}, hu_shipping_service, 'cancel', 'erp:sales:shipment', 'erp:sales:view'),
    ('/erp/sales/hu-picks/1/post', {'idempotency_key': 'POST:12345678'}, hu_shipping_service, 'post', 'erp:sales:shipment', 'erp:sales:view'),
    ('/mes/packaging/handling-units/by-code/HU-TEST', None,
     packaging_service, 'get_handling_unit', 'mes:packaging:view', 'mes:packaging:execute'),
    ('/mes/packaging/handling-units/1/history?kind=SCAN', None,
     packaging_service, 'history', 'mes:packaging:view', 'mes:packaging:execute'),
    ('/mes/packaging/handling-units/1/rework',
     {'reason': 'Damaged packaging', 'instructions': 'Replace outer box', 'idempotency_key': 'REWORK:12345678'},
     packaging_service, 'start_rework', 'mes:packaging:manage', 'mes:packaging:execute'),
    ('/mes/packaging/handling-units/1/history', None,
     packaging_service, 'history', 'mes:packaging:view', 'mes:packaging:execute'),
    ('/mes/packaging/handling-units/1/inspection',
     {'result': 'PASS', 'idempotency_key': 'INSPECT:12345678'},
     packaging_service, 'inspect_handling_unit', 'mes:packaging:inspect', 'mes:packaging:execute'),
    ('/mes/packaging/tasks/1/release-to-stock', None,
     packaging_service, 'release_to_stock', 'mes:packaging:release', 'mes:packaging:execute'),
    ('/erp/finance/periods/1/closing/close', None,
     finance_service, 'close_period', 'erp:finance:close', 'mes:packaging:execute'),
]


@pytest.mark.parametrize('path,payload,service,method,required,unrelated', CASES)
@pytest.mark.parametrize('identity', ['anonymous', 'wrong_role', 'disabled_role', 'disabled_menu', 'not_staff', 'authorized'])
def test_role_http(monkeypatch, path, payload, service, method, required, unrelated, identity):
    monkeypatch.setattr(settings, 'RBAC_ROLE_MENU_MODE', True)
    monkeypatch.setattr(settings, 'RBAC_ROLE_MENU_EXCLUDE', [])
    monkeypatch.setattr(settings, 'TOKEN_REQUEST_PATH_EXCLUDE', [])
    monkeypatch.setattr(settings, 'TOKEN_REQUEST_PATH_EXCLUDE_PATTERN', [])
    handler = AsyncMock(side_effect=HTTPException(status_code=418, detail='AUTHORIZED_SERVICE_REACHED'))
    monkeypatch.setattr(service, method, handler)
    app = FastAPI()
    app.include_router(packaging_router, prefix='/api/v1/mes/packaging')
    app.include_router(finance_router, prefix='/api/v1/erp/finance')
    app.include_router(hu_router, prefix='/api/v1/erp/sales')

    @app.middleware('http')
    async def identity_context(request, call_next):
        with request_cycle_context({}):
            menu = SimpleNamespace(id=1, perms=unrelated if identity == 'wrong_role' else required,
                                   status=0 if identity == 'disabled_menu' else 1)
            role = SimpleNamespace(status=0 if identity == 'disabled_role' else 1, menus=[menu])
            request.scope['user'] = SimpleNamespace(is_superuser=False, is_staff=identity != 'not_staff', roles=[role])
            request.scope['auth'] = AuthCredentials([] if identity == 'anonymous' else ['authenticated'])
            return await call_next(request)

    async def test_identity(request: Request):
        if not request.auth.scopes:
            raise HTTPException(status_code=401)
        return 'isolated-test-identity'

    async def no_database():
        yield None

    async def forbidden(request, exc):
        return JSONResponse({'code': 403, 'msg': exc.msg}, status_code=403)

    app.dependency_overrides[DependsJwtAuth.dependency] = test_identity
    app.dependency_overrides[get_db_transaction] = no_database
    app.add_exception_handler(AuthorizationError, forbidden)

    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            if method in ('history', 'get_handling_unit', 'policy', 'list', 'get', 'trace'):
                return await client.get('/api/v1' + path)
            if method == 'set_policy':
                return await client.put('/api/v1' + path, json=payload)
            return await client.post('/api/v1' + path, json=payload)

    response = asyncio.run(request())
    allowed = identity == 'authorized' or (method in ('history', 'get_handling_unit', 'policy', 'list', 'get', 'trace') and identity == 'not_staff')
    expected = 401 if identity == 'anonymous' else 418 if allowed else 403
    assert response.status_code == expected, response.text
    assert handler.await_count == int(allowed)
