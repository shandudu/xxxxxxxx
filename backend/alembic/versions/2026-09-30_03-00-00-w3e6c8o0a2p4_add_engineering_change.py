"""Engineering change governance, append-only actions and immutable impact facts."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import TINYINT

revision = 'w3e6c8o0a2p4'
down_revision = 'v2p5a7l9t1m3'
branch_labels = None
depends_on = None


def _create(name, *parts):
    # Reuse historical explicit-schema checks, not current ORM-generated definitions.
    path = Path(__file__).with_name('2026-09-30_01-00-00-u1h4s6p8q0r2_add_hu_picking_shipping.py')
    spec = importlib.util.spec_from_file_location('hu_migration', path)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    previous._create(name, *parts)
    columns = {column['name']: column for column in sa.inspect(op.get_bind()).get_columns(name)}
    for part in parts:
        if isinstance(part, sa.Column):
            actual = columns[part.name]['type']
            # MySQL reflects BOOL as TINYINT(1), including tables just created above.
            mysql_boolean = (
                op.get_bind().dialect.name == 'mysql'
                and isinstance(part.type, sa.Boolean)
                and isinstance(actual, TINYINT)
                and actual.display_width == 1
            )
            if actual._type_affinity is not part.type._type_affinity and not mysql_boolean:
                raise RuntimeError(f'Existing {name}.{part.name} type differs')
            if isinstance(part.type, sa.BigInteger) and not isinstance(actual, sa.BigInteger):
                raise RuntimeError(f'Existing {name}.{part.name} identity width differs')
    if sa.inspect(op.get_bind()).get_pk_constraint(name)['constrained_columns'] != ['id']:
        raise RuntimeError(f'Existing {name} primary key differs')


def upgrade():
    _create('mes_engineering_policy',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('material_id', sa.BigInteger(), nullable=False),
        sa.Column('required', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_engineering_policy_material'),
        sa.UniqueConstraint('material_id', name='uk_engineering_policy_material'))
    _create('mes_engineering_change',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('change_no', sa.String(100), nullable=False),
        sa.Column('reason', sa.String(1000), nullable=False),
        sa.Column('product_material_id', sa.BigInteger(), nullable=False),
        sa.Column('source_bom_id', sa.BigInteger(), nullable=False),
        sa.Column('source_routing_id', sa.BigInteger(), nullable=False),
        sa.Column('target_bom_id', sa.BigInteger(), nullable=False),
        sa.Column('target_routing_id', sa.BigInteger(), nullable=False),
        sa.Column('created_by', sa.BigInteger(), nullable=False),
        sa.Column('effective_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='DRAFT'),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('snapshot', sa.JSON(), nullable=True),
        sa.Column('snapshot_hash', sa.String(64), nullable=True),
        sa.Column('submitted_by', sa.BigInteger(), nullable=True),
        sa.Column('approved_by', sa.BigInteger(), nullable=True),
        sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('applied_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_eco_material'),
        sa.ForeignKeyConstraint(['source_bom_id'], ['mes_bom.id'], name='fk_eco_source_bom'),
        sa.ForeignKeyConstraint(['target_bom_id'], ['mes_bom.id'], name='fk_eco_target_bom'),
        sa.ForeignKeyConstraint(['source_routing_id'], ['mes_routing.id'], name='fk_eco_source_routing'),
        sa.ForeignKeyConstraint(['target_routing_id'], ['mes_routing.id'], name='fk_eco_target_routing'),
        sa.UniqueConstraint('change_no', name='uk_eco_number'),
        sa.UniqueConstraint('target_bom_id', name='uk_eco_target_bom'),
        sa.UniqueConstraint('target_routing_id', name='uk_eco_target_routing'),
        sa.Index('idx_eco_product_status', 'product_material_id', 'status'))
    _create('mes_engineering_action',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('change_id', sa.BigInteger(), nullable=False),
        sa.Column('operated_by', sa.BigInteger(), nullable=False),
        sa.Column('action', sa.String(30), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['change_id'], ['mes_engineering_change.id'], name='fk_eco_action_change'),
        sa.UniqueConstraint('idempotency_key', name='uk_eco_action_key'))
    _create('mes_engineering_impact',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('change_id', sa.BigInteger(), nullable=False),
        sa.Column('entity_id', sa.BigInteger(), nullable=False),
        sa.Column('entity_type', sa.String(30), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.Column('decision', sa.String(30), nullable=False, server_default='PENDING'),
        sa.Column('reason', sa.String(1000), nullable=True),
        sa.Column('confirmed_by', sa.BigInteger(), nullable=True),
        sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['change_id'], ['mes_engineering_change.id'], name='fk_eco_impact_change'),
        sa.UniqueConstraint('change_id', 'entity_type', 'entity_id', name='uk_eco_impact_entity'),
        sa.Index('idx_eco_impact_entity', 'entity_type', 'entity_id'))


def downgrade():
    names = ('mes_engineering_impact', 'mes_engineering_action', 'mes_engineering_change', 'mes_engineering_policy')
    for name in names:
        if op.get_bind().scalar(sa.text(f'SELECT COUNT(*) FROM {name}')):
            raise RuntimeError('Refusing to remove non-empty engineering business facts')
    for name in names:
        op.drop_table(name)
