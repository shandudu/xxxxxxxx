"""Validate the repository-level ERP/MES delivery baseline without external services.

This check intentionally stays static so it can run on a developer workstation
before MySQL/Redis/RabbitMQ are started. Runtime database checks remain covered
by ``validate_mes_erp_mysql.py``.
"""

from __future__ import annotations

import argparse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

REQUIRED_BACKEND_PLUGINS = {
    'bom',
    'customer',
    'costing',
    'finance',
    'equipment',
    'erp_kernel',
    'inventory',
    'maintenance',
    'material',
    'planning',
    'production',
    'purchasing',
    'quality',
    'routing',
    'sales',
    'scheduling',
    'supplier',
    'trace',
    'warehouse',
}

REQUIRED_DOCS = {
    'docs/README.md',
    'docs/ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md',
    'docs/ENGINEERING_CHANGE_ECO_PRD_V1.0.md',
    'docs/ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md',
    'docs/SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md',
    'docs/SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md',
    'docs/SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md',
    'docs/PURCHASING_RFQ_QUOTATION_PRD_V1.0.md',
    'docs/SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md',
    'docs/IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md',
    'docs/IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md',
    'docs/MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md',
    'docs/ERP_MES_PROJECT_MASTER_PLAN_V1.0.md',
    'docs/SALES_ORDER_ATP_CTP_PROMISE_PRD_V1.0.md',
    'docs/MRP_NET_REQUIREMENT_ACTION_PRD_V1.0.md',
    'docs/SALES_ORDER_DELIVERY_OTIF_PRD_V1.0.md',
    'docs/SUPPLIER_PURCHASE_OTIF_IMPACT_PRD_V1.0.md',
    'docs/ALERT_CENTER_PRD_V1.0.md',
    'docs/PRODUCTION_COST_ACCOUNTING_MARGIN_PRD_V1.0.md',
    'docs/INVENTORY_FINANCE_AR_AP_PROFIT_PRD_V1.0.md',
    'docs/FINANCE_AUTOMATION_INVOICE_MATCH_BANK_PRD_V1.0.md',
    'docs/FINANCE_CLOSE_COUNT_TAX_CASHFLOW_PRD_V1.0.md',
    'docs/BUDGET_COST_CENTER_EXPENSE_PRD_V1.0.md',
    'docs/FIXED_ASSET_LIFECYCLE_DEPRECIATION_PRD_V1.0.md',
    'docs/PURCHASE_RECEIPT_FIXED_ASSET_MATCHING_PRD_V1.0.md',
    'docs/FIXED_ASSET_COUNT_BARCODE_DUAL_DEPRECIATION_PRD_V1.0.md',
}


def check_paths() -> list[str]:
    errors: list[str] = []
    plugin_root = ROOT / 'backend' / 'plugin'
    missing_plugins = sorted(name for name in REQUIRED_BACKEND_PLUGINS if not (plugin_root / name).is_dir())
    if missing_plugins:
        errors.append(f'missing backend plugins: {", ".join(missing_plugins)}')

    missing_docs = sorted(path for path in REQUIRED_DOCS if not (ROOT / path).is_file())
    if missing_docs:
        errors.append(f'missing delivery docs: {", ".join(missing_docs)}')

    for path in (
        'backend/alembic',
        'scripts/validate_mes_erp_mysql.py',
        'scripts/validate_migration_head.py',
        'scripts/validate_manufacturing_happy_path_rollback.py',
        'scripts/validate_route_permissions.py',
        'scripts/validate_project_acceptance.py',
        'scripts/validate_erp_kernel_mysql.py',
        'scripts/validate_unified_closed_loop_mysql.py',
        'scripts/validate_engineering_change_mysql.py',
        'scripts/validate_engineering_permissions_mysql.py',
        'docs/sql/engineering_change_permissions.sql',
        'scripts/validate_esop_fai_mysql.py',
        'docs/sql/esop_fai_permissions.sql',
        'scripts/validate_subcontracting_mysql.py',
        'docs/sql/subcontracting_permissions.sql',
        'scripts/validate_rfq_mysql.py',
        'docs/sql/rfq_permissions.sql',
        'scripts/validate_substitute_material_mysql.py',
        'docs/sql/substitute_material_permissions.sql',
        'scripts/validate_spc_mysql.py',
        'docs/sql/spc_ipqc_permissions.sql',
        'scripts/validate_iot_device_mysql.py',
        'docs/sql/iot_device_ingestion_permissions.sql',
        'scripts/validate_manufacturing_quotation_mysql.py',
        'docs/sql/manufacturing_quotation_permissions.sql',
        'scripts/validate_material_feeding_mysql.py',
        'docs/sql/feeding_permissions.sql',
        'scripts/validate_serial_wip_mysql.py',
        'docs/sql/serial_wip_permissions.sql',
        'docs/sql/legacy_plugin_permissions.sql',
        'scripts/validate_costing_margin_rollback.py',
        'scripts/validate_finance_rollback.py',
        'scripts/validate_finance_automation_rollback.py',
        'scripts/validate_finance_close_count_tax_cashflow_rollback.py',
        'scripts/validate_budget_cost_center_expense_rollback.py',
        'scripts/validate_fixed_asset_rollback.py',
        'scripts/validate_purchase_fixed_asset_flow_rollback.py',
        'scripts/validate_fixed_asset_count_dual_rollback.py',
        'docker-compose.yml',
    ):
        if not (ROOT / path).exists():
            errors.append(f'missing required path: {path}')
    return errors


def check_mysql_compose(*, repository_only: bool = False) -> list[str]:
    errors: list[str] = []
    compose = (ROOT / 'docker-compose.yml').read_text(encoding='utf-8')
    if 'fba_mysql:' not in compose or 'image: mysql:8.0.41' not in compose:
        errors.append('docker-compose.yml must define the MySQL 8 service fba_mysql')
    if 'fba_postgres:' in compose or 'image: postgres:' in compose:
        errors.append('docker-compose.yml still contains an active PostgreSQL service')
    if 'wait-for-it -s fba_mysql:3306' not in compose:
        errors.append('fba_server must wait for fba_mysql:3306')
    if repository_only:
        return errors
    env_file = ROOT / 'deploy' / 'backend' / 'docker-compose' / '.env.server'
    if not env_file.exists():
        return [*errors, 'missing local Compose .env.server; configure deployment or use --repository-only']
    env_text = env_file.read_text(encoding='utf-8')
    if "MYSQL_HOST='fba_mysql'" not in env_text:
        errors.append('.env.server must use MYSQL_HOST=fba_mysql inside Compose')
    if "REDIS_HOST='fba_redis'" not in env_text:
        errors.append('.env.server must use REDIS_HOST=fba_redis inside Compose')
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description='Validate the ERP/MES project delivery baseline')
    parser.add_argument('--quiet', action='store_true', help='only print failures')
    parser.add_argument('--repository-only', action='store_true', help='check tracked source only, not private deployment environment files')
    args = parser.parse_args()

    errors = [*check_paths(), *check_mysql_compose(repository_only=args.repository_only)]
    if errors:
        for error in errors:
            print(f'ERROR: {error}')
        return 1

    if not args.quiet:
        print(f'OK: project baseline ({len(REQUIRED_BACKEND_PLUGINS)} backend business plugins)')
        print(f'OK: delivery docs ({len(REQUIRED_DOCS)} required PRD/plan files)')
        print('OK: Docker Compose uses MySQL 8 on port 3306')
        if args.repository_only:
            print('SKIPPED: private deployment environment validation (repository-only mode)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
