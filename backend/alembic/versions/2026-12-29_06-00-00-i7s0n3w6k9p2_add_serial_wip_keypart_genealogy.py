"""Add serial WIP routing units, station pass logs, and keypart 1:1 binding genealogy tables."""

import sqlalchemy as sa
from alembic import op

revision = 'i7s0n3w6k9p2'
down_revision = 'h6f9e2d5c8a1'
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


def upgrade() -> None:
    if not _has_table('mes_wip_serial_unit'):
        op.create_table(
            'mes_wip_serial_unit',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('serial_id', sa.BigInteger(), nullable=False),
            sa.Column('serial_no', sa.String(120), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('product_material_id', sa.BigInteger(), nullable=False),
            sa.Column('wip_status', sa.String(30), nullable=False, server_default='REGISTERED'),
            sa.Column('rework_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('lot_id', sa.BigInteger(), nullable=True),
            sa.Column('current_operation_id', sa.BigInteger(), nullable=True),
            sa.Column('current_sequence_no', sa.Integer(), nullable=True),
            sa.Column('next_operation_id', sa.BigInteger(), nullable=True),
            sa.Column('last_passed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.UniqueConstraint('serial_no', 'deleted', name='uk_mes_wip_serial_no'),
            comment='MES piece-level serial WIP routing state',
        )
        op.create_index('idx_mes_wip_serial_wo_status', 'mes_wip_serial_unit', ['work_order_id', 'wip_status'])
        op.create_index('idx_mes_wip_serial_next_op', 'mes_wip_serial_unit', ['next_operation_id'])
        op.create_index('idx_mes_wip_serial_ref', 'mes_wip_serial_unit', ['serial_id'])

    if not _has_table('mes_wip_serial_pass_log'):
        op.create_table(
            'mes_wip_serial_pass_log',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('pass_no', sa.String(100), nullable=False),
            sa.Column('wip_serial_id', sa.BigInteger(), nullable=False),
            sa.Column('serial_no', sa.String(120), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_operation_id', sa.BigInteger(), nullable=False),
            sa.Column('sequence_no', sa.Integer(), nullable=False),
            sa.Column('action', sa.String(30), nullable=False),
            sa.Column('result', sa.String(10), nullable=False),
            sa.Column('idempotency_key', sa.String(180), nullable=False),
            sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('workstation_id', sa.BigInteger(), nullable=True),
            sa.Column('equipment_id', sa.BigInteger(), nullable=True),
            sa.Column('process_params_json', sa.JSON(), nullable=True),
            sa.Column('defect_code', sa.String(60), nullable=True),
            sa.Column('operator_id', sa.BigInteger(), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['wip_serial_id'], ['mes_wip_serial_unit.id'], name='fk_wip_pass_log_unit'
            ),
            sa.UniqueConstraint('pass_no', 'deleted', name='uk_mes_wip_pass_no'),
            sa.UniqueConstraint('idempotency_key', name='uk_mes_wip_pass_idem'),
            comment='MES immutable serial WIP pass-station and process-parameter logs',
        )
        op.create_index('idx_mes_wip_pass_unit_time', 'mes_wip_serial_pass_log', ['wip_serial_id', 'occurred_at'])
        op.create_index('idx_mes_wip_pass_wo_op', 'mes_wip_serial_pass_log', ['work_order_id', 'work_order_operation_id'])

    if not _has_table('mes_wip_keypart_binding'):
        op.create_table(
            'mes_wip_keypart_binding',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('binding_no', sa.String(100), nullable=False),
            sa.Column('wip_serial_id', sa.BigInteger(), nullable=False),
            sa.Column('parent_serial_no', sa.String(120), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_operation_id', sa.BigInteger(), nullable=False),
            sa.Column('requirement_id', sa.BigInteger(), nullable=False),
            sa.Column('component_material_id', sa.BigInteger(), nullable=False),
            sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('status', sa.String(30), nullable=False, server_default='BOUND'),
            sa.Column('bound_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('component_serial_id', sa.BigInteger(), nullable=True),
            sa.Column('component_serial_no', sa.String(120), nullable=True),
            sa.Column('component_lot_id', sa.BigInteger(), nullable=True),
            sa.Column('component_lot_no', sa.String(100), nullable=True),
            sa.Column('feeding_id', sa.BigInteger(), nullable=True),
            sa.Column('substitute_approval_id', sa.BigInteger(), nullable=True),
            sa.Column('trace_relation_id', sa.BigInteger(), nullable=True),
            sa.Column('bound_by', sa.BigInteger(), nullable=True),
            sa.Column('unbound_by', sa.BigInteger(), nullable=True),
            sa.Column('unbound_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('unbound_reason', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['wip_serial_id'], ['mes_wip_serial_unit.id'], name='fk_wip_kp_binding_unit'
            ),
            sa.UniqueConstraint('binding_no', 'deleted', name='uk_mes_wip_kp_no'),
            comment='MES piece-level keypart 1:1 and lot binding genealogy',
        )
        op.create_index('idx_mes_wip_kp_parent_status', 'mes_wip_keypart_binding', ['wip_serial_id', 'status'])
        op.create_index(
            'idx_mes_wip_kp_comp_sn_status', 'mes_wip_keypart_binding', ['component_serial_no', 'status']
        )
        op.create_index('idx_mes_wip_kp_comp_lot', 'mes_wip_keypart_binding', ['component_lot_no'])


def downgrade() -> None:
    for table in ('mes_wip_keypart_binding', 'mes_wip_serial_pass_log', 'mes_wip_serial_unit'):
        if _has_table(table):
            op.drop_table(table)
