"""Run the repeatable backend acceptance suite for the ERP + MES project."""

from __future__ import annotations

import argparse
import subprocess
import sys
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

CHECKS: tuple[tuple[str, ...], ...] = (
    ('scripts/validate_project_baseline.py',),
    ('scripts/validate_route_permissions.py',),
    ('scripts/validate_mes_erp_mysql.py', '--mysql'),
    ('scripts/validate_migration_head.py',),
    ('-m', 'pytest', '-q', 'backend'),
    ('scripts/validate_manufacturing_happy_path_rollback.py',),
    ('scripts/validate_finished_goods_packaging_rollback.py',),
    ('scripts/validate_erp_kernel_mysql.py',),
    ('scripts/validate_unified_closed_loop_mysql.py',),
    ('scripts/validate_esop_fai_mysql.py',),
    ('scripts/validate_subcontracting_mysql.py',),
    ('scripts/validate_rfq_mysql.py',),
    ('scripts/validate_substitute_material_mysql.py',),
    ('scripts/validate_spc_mysql.py',),
    ('scripts/validate_iot_device_mysql.py',),
    ('scripts/validate_manufacturing_quotation_mysql.py',),
    ('scripts/validate_material_feeding_mysql.py',),
    ('scripts/validate_serial_wip_mysql.py',),
    ('scripts/validate_hu_shipping_mysql.py',),
    ('scripts/validate_engineering_change_mysql.py',),
    ('scripts/validate_engineering_permissions_mysql.py',),
    ('scripts/validate_pagination_orm_mysql.py',),
    ('scripts/validate_http_mysql.py',),
    ('scripts/validate_sales_order_driven_happy_path.py',),
    ('scripts/validate_sales_order_promise_rollback.py',),
    ('scripts/validate_sales_delivery_otif_rollback.py',),
    ('scripts/validate_supplier_purchase_otif_rollback.py',),
    ('scripts/validate_supplier_quality_management_rollback.py',),
    ('scripts/validate_supplier_lifecycle_rollback.py',),
    ('scripts/validate_inventory_replenishment_rollback.py',),
    ('scripts/validate_shelf_life_fefo_recall_rollback.py',),
    ('scripts/validate_trace_lot_conservation_rollback.py',),
    ('scripts/validate_maintenance_cost_freeze_rollback.py',),
    ('scripts/validate_mold_lifecycle_rollback.py',),
    ('scripts/validate_production_andon_rollback.py',),
    ('scripts/validate_quality_nonconformance_rollback.py',),
    ('scripts/validate_quality_capa_rollback.py',),
    ('scripts/validate_quality_operation_dashboard_rollback.py',),
    ('scripts/validate_customer_rma_rollback.py',),
    ('scripts/validate_customer_after_sales_rollback.py',),
    ('scripts/validate_costing_margin_rollback.py',),
    ('scripts/validate_finance_rollback.py',),
    ('scripts/validate_finance_automation_rollback.py',),
    ('scripts/validate_finance_close_count_tax_cashflow_rollback.py',),
    ('scripts/validate_budget_cost_center_expense_rollback.py',),
    ('scripts/validate_fixed_asset_rollback.py',),
    ('scripts/validate_purchase_fixed_asset_flow_rollback.py',),
    ('scripts/validate_fixed_asset_count_dual_rollback.py',),
)

OFFLINE_CHECKS = (
    ('scripts/validate_project_baseline.py', '--repository-only'),
    ('-m', 'pytest', '-q', '--confcutdir=backend/tests',
     'tests/acceptance', 'backend/tests/utils/test_pagination.py',
     'backend/tests/plugin/production/test_packaging_plugin.py',
     'backend/tests/plugin/production/test_packaging_safety.py',
     'backend/tests/plugin/production/test_production_plugin.py',
     'backend/tests/plugin/production/test_esop_fai.py',
     'backend/tests/plugin/production/test_material_feeding.py',
     'backend/tests/plugin/production/test_serial_wip_genealogy.py',
     'backend/tests/plugin/test_wave1_p2_hardening.py',
     'backend/tests/plugin/purchasing/test_subcontracting.py',
     'backend/tests/plugin/purchasing/test_rfq.py',
     'backend/tests/plugin/quality/test_spc.py',
     'backend/tests/plugin/equipment/test_iot_device.py',
     'backend/tests/plugin/sales/test_sales_plugin.py',
     'backend/tests/plugin/sales/test_manufacturing_quotation.py',
     'backend/tests/plugin/bom', 'backend/tests/plugin/routing',
     'backend/tests/plugin/operation_material',
     'backend/tests/plugin/erp_kernel',
     'backend/tests/plugin/test_p0_p1_fixes.py'),
)
FOCUSED_MYSQL_CHECKS = (
    ('scripts/validate_erp_kernel_mysql.py',),
    ('scripts/validate_unified_closed_loop_mysql.py',),
    ('scripts/validate_esop_fai_mysql.py',),
    ('scripts/validate_subcontracting_mysql.py',),
    ('scripts/validate_rfq_mysql.py',),
    ('scripts/validate_substitute_material_mysql.py',),
    ('scripts/validate_spc_mysql.py',),
    ('scripts/validate_iot_device_mysql.py',),
    ('scripts/validate_manufacturing_quotation_mysql.py',),
    ('scripts/validate_material_feeding_mysql.py',),
    ('scripts/validate_serial_wip_mysql.py',),
    ('scripts/validate_hu_shipping_mysql.py',),
    ('scripts/validate_engineering_change_mysql.py',),
    ('scripts/validate_engineering_permissions_mysql.py',),
    ('scripts/validate_http_mysql.py',),
    ('scripts/validate_pagination_orm_mysql.py',),
    ('scripts/validate_finished_goods_packaging_rollback.py',),
)


def select_checks(profile: str) -> tuple[tuple[str, ...], ...]:
    if profile == 'offline':
        return OFFLINE_CHECKS
    if profile == 'focused':
        return OFFLINE_CHECKS + FOCUSED_MYSQL_CHECKS
    return OFFLINE_CHECKS + tuple(command for command in CHECKS if command not in OFFLINE_CHECKS)


def run(command: tuple[str, ...], timeout: int) -> None:
    print(f'=== {" ".join(command)} ===', flush=True)
    try:
        result = subprocess.run([sys.executable, *command], cwd=ROOT, check=False, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SystemExit(f'ACCEPTANCE_TIMEOUT: {command[0]} exceeded {timeout}s') from None
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('offline', 'focused', 'full'), default='full')
    parser.add_argument('--skip-mysql', action='store_true', help='compatibility alias for --profile offline; skips all service-dependent checks')
    parser.add_argument('--list', action='store_true', help='list selected checks without executing them')
    parser.add_argument('--timeout', type=int, default=300, help='timeout per command in seconds')
    parser.add_argument('--include-frontend', action='store_true', help='also run frontend typecheck and production build')
    parser.add_argument('--frontend-root', type=Path, help='explicit runtime checkout; requires source comparison before building')
    args = parser.parse_args()

    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    profile = 'offline' if args.skip_mysql else args.profile
    checks = select_checks(profile)
    if args.list:
        print(f'ACCEPTANCE_PROFILE={profile}')
        for command in checks:
            print(' '.join(command))
        if args.include_frontend:
            print(f'frontend: typecheck + build ({args.frontend_root or ROOT / "frontend"})')
            if args.frontend_root:
                print('frontend: source comparison required before alternate-directory build')
        return 0
    for command in checks:
        run(command, args.timeout)
    if args.include_frontend:
        frontend_root = args.frontend_root.resolve() if args.frontend_root else ROOT / 'frontend'
        if frontend_root != ROOT / 'frontend':
            run(('scripts/validate_frontend_mirror.py', '--mirror', str(frontend_root)), args.timeout)
        if not frontend_root.is_dir():
            print(f'ERROR: frontend project not found: {frontend_root}')
            return 1
        pnpm = shutil.which('pnpm.cmd') or shutil.which('pnpm')
        if not pnpm:
            print('ERROR: pnpm executable not found; install pnpm or omit --include-frontend')
            return 1
        for command in ((pnpm, '-F', '@vben/web-antdv-next', 'typecheck'), (pnpm, '-F', '@vben/web-antdv-next', 'build')):
            print(f'=== {" ".join(command)} ===')
            result = subprocess.run(command, cwd=frontend_root, check=False, timeout=args.timeout)
            if result.returncode != 0:
                return result.returncode
    print(
        f'PROJECT_ACCEPTANCE_OK profile={profile} checks={len(checks)} '
        f'frontend={args.include_frontend} full_acceptance={profile == "full" and args.include_frontend}'
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
