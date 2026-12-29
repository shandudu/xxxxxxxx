"""Pallet membership audit and immutable pallet-to-carton delivery snapshots."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = 'v2p5a7l9t1m3'
down_revision = 'u1h4s6p8q0r2'
branch_labels = None
depends_on = None


def _column(table, column):
    existing = {item['name']: item for item in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)
        return
    actual = existing[column.name]
    if (not actual['nullable'] or getattr(actual['type'], 'length', None) != getattr(column.type, 'length', None)
        or actual['type']._type_affinity is not column.type._type_affinity):
        raise RuntimeError(f'Existing {table}.{column.name} schema differs; refusing migration completion')


def upgrade():
    # The CLI may have created new tables before Alembic; validate rather than silently skip.
    spec = importlib.util.spec_from_file_location('hu_shipping_migration', Path(__file__).with_name(
        '2026-09-30_01-00-00-u1h4s6p8q0r2_add_hu_picking_shipping.py'))
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    previous._create('mes_packaging_pallet_operation',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('pallet_id', sa.BigInteger(), nullable=False),
        sa.Column('operation', sa.String(20), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        sa.Column('members', sa.JSON(), nullable=False),
        sa.Column('reason', sa.String(500), nullable=True),
        sa.Column('operated_by', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['pallet_id'], ['mes_packaging_handling_unit.id'], name='fk_pallet_operation_hu'),
        sa.UniqueConstraint('idempotency_key', name='uk_pallet_operation_key'))
    _column('erp_hu_pick', sa.Column('source_codes', sa.JSON(), nullable=True))
    _column('erp_hu_pick_line', sa.Column('pallet_id', sa.BigInteger(), nullable=True))
    _column('erp_hu_pick_line', sa.Column('pallet_code', sa.String(120), nullable=True))
    _column('erp_hu_pick_line', sa.Column('pallet_version', sa.Integer(), nullable=True))
    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys('erp_hu_pick_line')
    matching = [fk for fk in foreign_keys if fk['constrained_columns'] == ['pallet_id']]
    if not matching:
        op.create_foreign_key('fk_hu_pick_line_pallet', 'erp_hu_pick_line', 'mes_packaging_handling_unit', ['pallet_id'], ['id'])
    elif matching[0]['referred_table'] != 'mes_packaging_handling_unit' or matching[0]['referred_columns'] != ['id']:
        raise RuntimeError('Existing pallet foreign key differs')
    actual = {column['name']: column for column in sa.inspect(op.get_bind()).get_columns('mes_packaging_pallet_operation')}
    if not isinstance(actual['members']['type'], sa.JSON) or not isinstance(actual['pallet_id']['type'], sa.BigInteger):
        raise RuntimeError('Existing pallet operation JSON/identity schema differs')


def downgrade():
    connection = op.get_bind()
    if (connection.scalar(sa.text('SELECT COUNT(*) FROM mes_packaging_pallet_operation'))
        or connection.scalar(sa.text('SELECT COUNT(*) FROM erp_hu_pick WHERE source_codes IS NOT NULL'))
        or connection.scalar(sa.text('SELECT COUNT(*) FROM erp_hu_pick_line WHERE pallet_id IS NOT NULL'))):
        raise RuntimeError('Refusing to remove non-empty pallet business facts')
    op.drop_constraint('fk_hu_pick_line_pallet', 'erp_hu_pick_line', type_='foreignkey')
    for name in ('pallet_version', 'pallet_code', 'pallet_id'):
        op.drop_column('erp_hu_pick_line', name)
    op.drop_column('erp_hu_pick', 'source_codes')
    op.drop_table('mes_packaging_pallet_operation')
