"""Add carton picking and delivery trace; existing stock transactions stay intact."""
import sqlalchemy as sa
from alembic import op

revision = 'u1h4s6p8q0r2'
down_revision = 't0p3k5m7n9r1'
branch_labels = None
depends_on = None


def _create(name, *parts):
    parts += (
        sa.Column('created_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('deleted_time', sa.DateTime(timezone=True), nullable=True),
    )
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(name):
        actual = {col['name']: col for col in inspector.get_columns(name)}
        expected = {part.name: part for part in parts if isinstance(part, sa.Column)}
        uniques = {tuple(item['column_names']) for item in inspector.get_unique_constraints(name)}
        fks = {tuple(item['constrained_columns']): (item['referred_table'], tuple(item['referred_columns']))
               for item in inspector.get_foreign_keys(name)}
        required_unique = {tuple(part._pending_colargs) for part in parts if isinstance(part, sa.UniqueConstraint)}
        # Unbound ForeignKeyConstraint retains its explicit local and target identifiers.
        required_fk = {tuple(part.column_keys): (part.elements[0].target_fullname.rsplit('.', 1)[0],
                        tuple(element.target_fullname.rsplit('.', 1)[1] for element in part.elements))
                       for part in parts if isinstance(part, sa.ForeignKeyConstraint)}
        # Current-model create_all may precede historical migrations on a fresh CLI install.
        # Only the explicitly known nullable pallet extension may be present here.
        future = {'erp_hu_pick': {'source_codes'}, 'erp_hu_pick_line': {'pallet_id', 'pallet_code', 'pallet_version'}}.get(name, set())
        if (not set(expected) <= set(actual) or not (set(actual) - set(expected)) <= future
            or any(not actual[key]['nullable'] for key in set(actual) - set(expected))
            or not required_unique <= uniques or any(fks.get(key) != value for key, value in required_fk.items())):
            raise RuntimeError(f'Existing {name} schema differs; refusing migration completion')
        for key, column in expected.items():
            actual_column = actual[key]
            if (actual_column['nullable'] != column.nullable or
                getattr(actual_column['type'], 'length', None) != getattr(column.type, 'length', None) or
                getattr(actual_column['type'], 'precision', None) != getattr(column.type, 'precision', None) or
                getattr(actual_column['type'], 'scale', None) != getattr(column.type, 'scale', None)):
                raise RuntimeError(f'Existing {name}.{key} definition differs')
        return
    op.create_table(name, *parts)


def upgrade():
    _create('erp_hu_shipping_policy',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('material_id', sa.BigInteger(), nullable=False),
        sa.Column('required', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_hu_policy_material'),
        sa.UniqueConstraint('material_id', name='uk_hu_policy_material'))
    _create('erp_hu_pick',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('pick_no', sa.String(100), nullable=False),
        sa.Column('sales_order_id', sa.BigInteger(), nullable=False),
        sa.Column('sales_order_line_id', sa.BigInteger(), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='OPEN'),
        sa.Column('shipment_id', sa.BigInteger(), nullable=True),
        sa.Column('post_key', sa.String(180), nullable=True),
        sa.Column('cancel_reason', sa.String(500), nullable=True),
        sa.Column('created_by', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['sales_order_id'], ['erp_sales_order.id'], name='fk_hu_pick_order'),
        sa.ForeignKeyConstraint(['sales_order_line_id'], ['erp_sales_order_line.id'], name='fk_hu_pick_order_line'),
        sa.ForeignKeyConstraint(['shipment_id'], ['erp_shipment.id'], name='fk_hu_pick_shipment'),
        sa.UniqueConstraint('pick_no', name='uk_hu_pick_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_hu_pick_key'),
        sa.UniqueConstraint('post_key', name='uk_hu_pick_post_key'),
        sa.Index('idx_hu_pick_order_status', 'sales_order_line_id', 'status'))
    _create('erp_hu_pick_line',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('pick_id', sa.BigInteger(), nullable=False),
        sa.Column('hu_id', sa.BigInteger(), nullable=False),
        sa.Column('hu_code', sa.String(120), nullable=False),
        sa.Column('hu_version', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('warehouse_id', sa.BigInteger(), nullable=False),
        sa.Column('location_id', sa.BigInteger(), nullable=False),
        sa.Column('lot_id', sa.BigInteger(), nullable=True),
        sa.Column('active_slot', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_by', sa.BigInteger(), nullable=True),
        sa.Column('shipment_line_id', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['pick_id'], ['erp_hu_pick.id'], name='fk_hu_pick_line_head'),
        sa.ForeignKeyConstraint(['hu_id'], ['mes_packaging_handling_unit.id'], name='fk_hu_pick_line_hu'),
        sa.ForeignKeyConstraint(['shipment_line_id'], ['erp_shipment_line.id'], name='fk_hu_pick_line_shipment'),
        sa.UniqueConstraint('hu_id', 'active_slot', name='uk_hu_pick_active'),
        sa.Index('idx_hu_pick_line_pick', 'pick_id'))


def downgrade():
    for name in ('erp_hu_pick_line', 'erp_hu_pick', 'erp_hu_shipping_policy'):
        if op.get_bind().scalar(sa.text(f'SELECT COUNT(*) FROM {name}')):
            raise RuntimeError('Refusing to remove non-empty HU shipping business tables')
    op.drop_table('erp_hu_pick_line')
    op.drop_table('erp_hu_pick')
    op.drop_table('erp_hu_shipping_policy')
