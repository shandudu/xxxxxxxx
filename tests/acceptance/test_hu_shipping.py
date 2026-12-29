import asyncio
import json
import tomllib
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.common.exception import errors
from backend.plugin.inventory.service.hu_stock_guard import HuStockGuard
from backend.plugin.sales.schema.hu_shipping import CreateHuPick
from backend.plugin.sales.service.hu_shipping_service import HuShippingService, transaction_conflicts


def test_plugin_loader_mounts_each_carton_operation_once():
    from fastapi import FastAPI
    from backend.common.dataclasses import PluginEntry
    from backend.plugin.router import inject_extend_router
    from backend.app.admin.api.v1.erp import router
    root = Path(__file__).resolve().parents[2] / 'backend/plugin/sales'
    config = tomllib.loads((root / 'plugin.toml').read_text(encoding='utf-8'))
    inject_extend_router(PluginEntry(name='sales', extend='admin', api=config['api']))
    app = FastAPI(); app.include_router(router, prefix='/api/v1')
    paths = app.openapi()['paths']
    operations = [operation for path, methods in paths.items() if '/hu-' in path or '/pallets' in path for operation in methods.values()]
    assert len(operations) == 13
    assert all(operation.get('security') for operation in operations)
    assert len({operation['operationId'] for operation in operations}) == 13


def test_bilingual_errors_use_actual_locale_loader_namespace():
    root = Path(__file__).resolve().parents[2] / 'frontend/apps/web-antdv-next/src/locales/langs'
    # The loader uses the filename as the namespace, not nested JSON keys.
    zh = json.loads((root / 'zh-CN/apiErrors.json').read_text(encoding='utf-8'))
    en = json.loads((root / 'en-US/apiErrors.json').read_text(encoding='utf-8'))
    assert set(zh) == set(en)
    assert {'HU_SHIPMENT_REQUIRED', 'HU_STOCK_PROTECTED', 'HU_CONCURRENT_RETRY'} <= set(zh)
    assert 'apiErrors' not in zh


def test_all_sales_api_files_have_plugin_discovery_config():
    root = Path(__file__).resolve().parents[2] / 'backend/plugin/sales'
    config = tomllib.loads((root / 'plugin.toml').read_text(encoding='utf-8'))
    files = {path.stem for path in (root / 'api').rglob('*.py') if path.stem != '__init__'}
    assert files == set(config['api'])
    assert config['api']['hu_shipping']['prefix'] == '/sales'


def test_sales_plugin_dependencies_remain_valid_and_acyclic():
    from backend.common.dataclasses import PluginEntry
    from backend.plugin.core import get_plugins, load_plugin_config, resolve_plugin_order
    from backend.plugin.validator import validate_plugin_config
    plugins = []
    for name in get_plugins():
        config = load_plugin_config(name)
        validate_plugin_config(name, config)
        plugins.append(PluginEntry(name=name, depends_on=config['plugin'].get('depends_on')))
    ordered = [plugin.name for plugin in resolve_plugin_order(plugins)]
    assert ordered.index('production') < ordered.index('sales')


def test_hu_code_normalization_and_validation():
    assert HuShippingService.code('  hu-123  ') == 'HU-123'
    for value in ('   ', 'A' * 121):
        with pytest.raises(errors.RequestError):
            HuShippingService.code(value)


@pytest.mark.parametrize('count', [0, 101])
def test_pick_limits_box_count(count):
    with pytest.raises(ValidationError):
        CreateHuPick(sales_order_id=1, sales_order_line_id=2, hu_codes=['HU'] * count, idempotency_key='12345678')


@pytest.mark.parametrize('exception,code,message', [
    (IntegrityError, 1062, 'HU_PICK_IDEMPOTENCY_CONFLICT'),
    (OperationalError, 1205, 'HU_CONCURRENT_RETRY'),
    (OperationalError, 1213, 'HU_CONCURRENT_RETRY'),
])
def test_unique_and_lock_conflicts_do_not_become_500(exception, code, message):
    async def fails():
        raise exception('SQL', {}, Exception(code, 'simulated database error'))
    with pytest.raises(errors.ConflictError) as result:
        asyncio.run(transaction_conflicts(fails)())
    assert result.value.msg == message


def test_unexpected_database_errors_are_not_masked():
    async def fails():
        raise IntegrityError('SQL', {}, Exception(1452, 'foreign key error'))
    with pytest.raises(IntegrityError):
        asyncio.run(transaction_conflicts(fails)())


def test_protected_stock_floor_and_disabled_policy(monkeypatch):
    enabled = AsyncMock(return_value=True)
    positions = AsyncMock(return_value={(3, 4, 5): Decimal('10')})
    monkeypatch.setattr(HuStockGuard, 'enabled', enabled)
    monkeypatch.setattr(HuStockGuard, 'positions', positions)
    asyncio.run(HuStockGuard.protect_reduction(None, 2, 3, 4, 5, Decimal('10')))
    with pytest.raises(errors.ConflictError, match='HU_STOCK_PROTECTED'):
        asyncio.run(HuStockGuard.protect_reduction(None, 2, 3, 4, 5, Decimal('9')))
    enabled.return_value = False; positions.reset_mock()
    asyncio.run(HuStockGuard.protect_reduction(None, 2, 3, 4, 5, Decimal('9')))
    positions.assert_not_called()
