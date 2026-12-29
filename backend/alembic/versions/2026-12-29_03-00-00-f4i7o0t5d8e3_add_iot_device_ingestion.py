"""Add IoT device/scale endpoint mappings, raw events, and OEE reconciliation tables."""

import sqlalchemy as sa
from alembic import op

revision = 'f4i7o0t5d8e3'
down_revision = 'e3s6p9c4q7r2'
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
    if not _has_table('mes_iot_device_endpoint'):
        op.create_table(
            'mes_iot_device_endpoint',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('endpoint_code', sa.String(100), nullable=False),
            sa.Column('endpoint_name', sa.String(200), nullable=False),
            sa.Column('equipment_id', sa.BigInteger(), nullable=False),
            sa.Column('device_type', sa.String(30), nullable=False, server_default='PLC_COUNTER'),
            sa.Column('protocol', sa.String(30), nullable=False, server_default='HTTP_WEBHOOK'),
            sa.Column('counter_mode', sa.String(20), nullable=False, server_default='DELTA'),
            sa.Column('scale_factor', sa.Numeric(18, 6), nullable=False, server_default='1'),
            sa.Column('field_mapping', sa.JSON(), nullable=True),
            sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_iot_endpoint_equipment'),
            sa.UniqueConstraint('endpoint_code', 'deleted', name='uk_mes_iot_endpoint_code'),
            comment='MES IoT device and scale endpoint mappings',
        )
        op.create_index('idx_mes_iot_endpoint_equipment', 'mes_iot_device_endpoint', ['equipment_id'])

    if not _has_table('mes_iot_raw_event'):
        op.create_table(
            'mes_iot_raw_event',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('endpoint_id', sa.BigInteger(), nullable=False),
            sa.Column('equipment_id', sa.BigInteger(), nullable=False),
            sa.Column('source_event_id', sa.String(150), nullable=False),
            sa.Column('event_type', sa.String(30), nullable=False),
            sa.Column('device_time', sa.DateTime(timezone=True), nullable=False),
            sa.Column('received_time', sa.DateTime(timezone=True), nullable=False),
            sa.Column('raw_payload', sa.JSON(), nullable=False),
            sa.Column('mapped_value', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('delta_value', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('unit', sa.String(30), nullable=False, server_default='PCS'),
            sa.Column('work_order_id', sa.BigInteger(), nullable=True),
            sa.Column('out_of_order', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('late_arrival', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('counter_reset_detected', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('replay_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('status', sa.String(30), nullable=False, server_default='PROCESSED'),
            sa.Column('error_message', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['endpoint_id'], ['mes_iot_device_endpoint.id'], name='fk_iot_event_endpoint'),
            sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_iot_event_equipment'),
            sa.UniqueConstraint('endpoint_id', 'source_event_id', 'deleted', name='uk_mes_iot_event_source'),
            comment='MES IoT raw device events with idempotency and replay tracking',
        )
        op.create_index('idx_mes_iot_event_ep_time', 'mes_iot_raw_event', ['endpoint_id', 'device_time'])
        op.create_index('idx_mes_iot_event_wo', 'mes_iot_raw_event', ['work_order_id'])

    if not _has_table('mes_iot_oee_reconciliation'):
        op.create_table(
            'mes_iot_oee_reconciliation',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('reconcile_no', sa.String(100), nullable=False),
            sa.Column('equipment_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('period_start', sa.DateTime(timezone=True), nullable=False),
            sa.Column('period_end', sa.DateTime(timezone=True), nullable=False),
            sa.Column('device_raw_count', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('device_weight_total', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('device_downtime_minutes', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('counter_reset_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('out_of_order_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('late_arrival_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('manual_good_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('manual_scrap_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('variance_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('status', sa.String(30), nullable=False, server_default='PENDING_REVIEW'),
            sa.Column('reconciliation_reason', sa.Text(), nullable=True),
            sa.Column('reconciled_by', sa.BigInteger(), nullable=True),
            sa.Column('reconciled_at', sa.DateTime(timezone=True), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_iot_rec_equipment'),
            sa.UniqueConstraint('reconcile_no', 'deleted', name='uk_mes_iot_reconcile_no'),
            comment='MES device telemetry vs manual production OEE reconciliation',
        )
        op.create_index('idx_mes_iot_rec_eq_wo', 'mes_iot_oee_reconciliation', ['equipment_id', 'work_order_id'])


def downgrade() -> None:
    for table in ('mes_iot_oee_reconciliation', 'mes_iot_raw_event', 'mes_iot_device_endpoint'):
        if _has_table(table):
            op.drop_table(table)
