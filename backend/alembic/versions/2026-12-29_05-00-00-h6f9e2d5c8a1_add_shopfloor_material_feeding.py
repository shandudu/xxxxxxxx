"""Add shopfloor material feeding slots, mounted pool, transactions, and consumption feeding_id column."""

import sqlalchemy as sa
from alembic import op

revision = 'h6f9e2d5c8a1'
down_revision = 'g5q8u1o6t9m4'
branch_labels = None
depends_on = None


def _audit_columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column('created_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('deleted_time', sa.DateTime(timezone=True), nullable=True),
    )


def _has_table(name: str) -> bool:
    if op.get_context().as_sql:
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def _has_column(table: str, col: str) -> bool:
    if op.get_context().as_sql:
        return False
    return any(c['name'] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def _has_index(table: str, idx: str) -> bool:
    if op.get_context().as_sql:
        return False
    return any(i['name'] == idx for i in sa.inspect(op.get_bind()).get_indexes(table))


def upgrade() -> None:
    if not _has_table('mes_workstation_feeder_slot'):
        op.create_table(
            'mes_workstation_feeder_slot',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('workstation_id', sa.BigInteger(), nullable=False),
            sa.Column('slot_code', sa.String(80), nullable=False),
            sa.Column('slot_name', sa.String(150), nullable=False),
            sa.Column('equipment_id', sa.BigInteger(), nullable=True),
            sa.Column('allowed_material_id', sa.BigInteger(), nullable=True),
            sa.Column('allow_multiple_lots', sa.Boolean(), nullable=False, server_default=sa.text('1')),
            sa.Column('shortage_policy', sa.String(20), nullable=False, server_default='STRICT'),
            sa.Column('low_stock_threshold', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.UniqueConstraint('workstation_id', 'slot_code', 'deleted', name='uk_mes_feeder_slot_code'),
            comment='MES workstation feeder slot configuration',
        )
        op.create_index('idx_mes_feeder_slot_workstation', 'mes_workstation_feeder_slot', ['workstation_id', 'status'])
        op.create_index('idx_mes_feeder_slot_equipment', 'mes_workstation_feeder_slot', ['equipment_id'])

    if not _has_table('mes_station_material_feeding'):
        op.create_table(
            'mes_station_material_feeding',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('feeding_no', sa.String(100), nullable=False),
            sa.Column('workstation_id', sa.BigInteger(), nullable=False),
            sa.Column('feeder_slot_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_operation_id', sa.BigInteger(), nullable=False),
            sa.Column('requirement_id', sa.BigInteger(), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('source_mode', sa.String(30), nullable=False),
            sa.Column('loaded_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('remaining_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('fifo_seq', sa.BigInteger(), nullable=False),
            sa.Column('loaded_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('consumed_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('unloaded_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
            sa.Column('issue_line_id', sa.BigInteger(), nullable=True),
            sa.Column('line_side_location_id', sa.BigInteger(), nullable=True),
            sa.Column('lot_id', sa.BigInteger(), nullable=True),
            sa.Column('substitute_approval_id', sa.BigInteger(), nullable=True),
            sa.Column('carrier_barcode', sa.String(120), nullable=True),
            sa.Column('loaded_by', sa.BigInteger(), nullable=True),
            sa.Column('depleted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('unloaded_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['feeder_slot_id'], ['mes_workstation_feeder_slot.id'], name='fk_station_feeding_slot'
            ),
            sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_station_feeding_order'),
            sa.ForeignKeyConstraint(
                ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_station_feeding_op'
            ),
            sa.ForeignKeyConstraint(
                ['requirement_id'], ['mes_work_order_material_requirement.id'], name='fk_station_feeding_req'
            ),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_station_feeding_material'),
            sa.ForeignKeyConstraint(['issue_line_id'], ['mes_material_issue_line.id'], name='fk_station_feeding_issue'),
            sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_station_feeding_lot'),
            sa.UniqueConstraint('feeding_no', 'deleted', name='uk_mes_feeding_no'),
            comment='MES station mounted material feeding pool',
        )
        op.create_index(
            'idx_mes_feeding_ws_op_status',
            'mes_station_material_feeding',
            ['workstation_id', 'work_order_operation_id', 'status'],
        )
        op.create_index(
            'idx_mes_feeding_slot_fifo',
            'mes_station_material_feeding',
            ['feeder_slot_id', 'requirement_id', 'fifo_seq'],
        )
        op.create_index('idx_mes_feeding_carrier_status', 'mes_station_material_feeding', ['carrier_barcode', 'status'])
        op.create_index('idx_mes_feeding_sub_approval', 'mes_station_material_feeding', ['substitute_approval_id'])
        op.create_index('idx_mes_feeding_ls_loc', 'mes_station_material_feeding', ['line_side_location_id'])

    if not _has_table('mes_feeding_transaction'):
        op.create_table(
            'mes_feeding_transaction',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('tx_no', sa.String(100), nullable=False),
            sa.Column('feeding_id', sa.BigInteger(), nullable=False),
            sa.Column('tx_type', sa.String(30), nullable=False),
            sa.Column('quantity_delta', sa.Numeric(18, 6), nullable=False),
            sa.Column('before_remaining', sa.Numeric(18, 6), nullable=False),
            sa.Column('after_remaining', sa.Numeric(18, 6), nullable=False),
            sa.Column('idempotency_key', sa.String(180), nullable=False),
            sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('execution_id', sa.BigInteger(), nullable=True),
            sa.Column('consumption_id', sa.BigInteger(), nullable=True),
            sa.Column('stock_transaction_id', sa.BigInteger(), nullable=True),
            sa.Column('related_feeding_id', sa.BigInteger(), nullable=True),
            sa.Column('reason_code', sa.String(60), nullable=True),
            sa.Column('operator_id', sa.BigInteger(), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['feeding_id'], ['mes_station_material_feeding.id'], name='fk_feeding_tx_feeding'
            ),
            sa.UniqueConstraint('tx_no', 'deleted', name='uk_mes_feeding_tx_no'),
            sa.UniqueConstraint('idempotency_key', name='uk_mes_feeding_tx_idem'),
            comment='MES immutable material feeding transactions',
        )
        op.create_index('idx_mes_feeding_tx_feeding_time', 'mes_feeding_transaction', ['feeding_id', 'occurred_at'])
        op.create_index('idx_mes_feeding_tx_exec', 'mes_feeding_transaction', ['execution_id'])

    if _has_table('mes_material_consumption'):
        if not _has_column('mes_material_consumption', 'feeding_id'):
            op.add_column('mes_material_consumption', sa.Column('feeding_id', sa.BigInteger(), nullable=True))
        if not _has_index('mes_material_consumption', 'idx_mes_material_consumption_feeding'):
            op.create_index('idx_mes_material_consumption_feeding', 'mes_material_consumption', ['feeding_id'])


def downgrade() -> None:
    if _has_table('mes_material_consumption'):
        if _has_index('mes_material_consumption', 'idx_mes_material_consumption_feeding'):
            op.drop_index('idx_mes_material_consumption_feeding', table_name='mes_material_consumption')
        if _has_column('mes_material_consumption', 'feeding_id'):
            op.drop_column('mes_material_consumption', 'feeding_id')

    for table in ('mes_feeding_transaction', 'mes_station_material_feeding', 'mes_workstation_feeder_slot'):
        if _has_table(table):
            op.drop_table(table)
