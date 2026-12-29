import importlib.util
from pathlib import Path


def load_runner():
    path = Path(__file__).resolve().parents[2] / 'scripts/validate_project_acceptance.py'
    spec = importlib.util.spec_from_file_location('acceptance_runner', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_offline_does_not_schedule_external_services():
    checks = load_runner().select_checks('offline')
    assert len(checks) == 2
    assert checks[0] == ('scripts/validate_project_baseline.py', '--repository-only')
    assert '--confcutdir=backend/tests' in checks[1]
    assert 'backend' not in checks[1]
    assert 'tests/acceptance' in checks[1]


def test_focused_includes_http_and_packaging_mysql():
    checks = load_runner().select_checks('focused')
    assert ('scripts/validate_http_mysql.py',) in checks
    assert ('scripts/validate_finished_goods_packaging_rollback.py',) in checks
    assert ('scripts/validate_engineering_change_mysql.py',) in checks
    assert ('scripts/validate_engineering_permissions_mysql.py',) in checks


def test_full_retains_existing_domain_checks():
    runner = load_runner()
    assert set(runner.CHECKS) <= set(runner.select_checks('full'))


def test_skip_mysql_is_a_true_offline_alias(monkeypatch, capsys):
    runner = load_runner()
    monkeypatch.setattr(runner.sys, 'argv', ['acceptance', '--skip-mysql', '--list'])
    assert runner.main() == 0
    output = capsys.readouterr().out
    assert 'ACCEPTANCE_PROFILE=offline' in output
    assert 'validate_http_mysql' not in output
    assert 'validate_route_permissions' not in output
