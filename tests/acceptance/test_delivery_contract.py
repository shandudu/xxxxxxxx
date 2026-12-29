import asyncio
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable


ROOT = Path(__file__).resolve().parents[2]


def load_bootstrap():
    spec = importlib.util.spec_from_file_location('ci_bootstrap', ROOT / 'scripts/init_acceptance_ci.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_prd_is_registered_without_claiming_completion():
    matrix_path = ROOT / 'docs/PRD_IMPLEMENTATION_ACCEPTANCE_MATRIX_V1.0.md'
    matrix = matrix_path.read_text(encoding='utf-8')
    for path in (ROOT / 'docs').glob('*PRD*.md'):
        if path != matrix_path:
            assert f']({path.name})' in matrix, f'Unregistered PRD: {path.name}'


def test_ci_schema_has_resolvable_foreign_keys_and_mysql_ddl():
    tables = load_bootstrap().schema_tables()
    for table in tables:
        assert str(CreateTable(table).compile(dialect=mysql.dialect()))
        assert all(fk.column.table in tables for fk in table.foreign_keys)


def test_schema_bootstrap_refuses_local_database(monkeypatch):
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    with pytest.raises(SystemExit, match='CI_SCHEMA_INIT_REFUSED'):
        asyncio.run(load_bootstrap().main())
