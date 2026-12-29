"""Add IPQC SPC control plans, subgroups, individual readings, and anomaly alerts."""

import sqlalchemy as sa
from alembic import op

revision = 'e3s6p9c4q7r2'
down_revision = 'd2s5u8b3m6n9'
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
    if not _has_table('mes_spc_control_plan'):
        op.create_table(
            'mes_spc_control_plan',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('plan_code', sa.String(100), nullable=False),
            sa.Column('plan_name', sa.String(200), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('characteristic_name', sa.String(150), nullable=False),
            sa.Column('unit', sa.String(30), nullable=False, server_default='mm'),
            sa.Column('chart_type', sa.String(20), nullable=False, server_default='XBAR_R'),
            sa.Column('subgroup_size', sa.Integer(), nullable=False, server_default='5'),
            sa.Column('sampling_interval_minutes', sa.Integer(), nullable=False, server_default='60'),
            sa.Column('min_subgroups_for_capability', sa.Integer(), nullable=False, server_default='25'),
            sa.Column('operation_id', sa.BigInteger(), nullable=True),
            sa.Column('equipment_id', sa.BigInteger(), nullable=True),
            sa.Column('usl', sa.Numeric(18, 6), nullable=True),
            sa.Column('lsl', sa.Numeric(18, 6), nullable=True),
            sa.Column('target_value', sa.Numeric(18, 6), nullable=True),
            sa.Column('ucl_x', sa.Numeric(18, 6), nullable=True),
            sa.Column('cl_x', sa.Numeric(18, 6), nullable=True),
            sa.Column('lcl_x', sa.Numeric(18, 6), nullable=True),
            sa.Column('ucl_r', sa.Numeric(18, 6), nullable=True),
            sa.Column('cl_r', sa.Numeric(18, 6), nullable=True),
            sa.Column('lcl_r', sa.Numeric(18, 6), nullable=True),
            sa.Column('sigma_within', sa.Numeric(18, 6), nullable=True),
            sa.Column('sigma_overall', sa.Numeric(18, 6), nullable=True),
            sa.Column('limits_locked', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('auto_trigger_andon', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('created_by', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_spc_plan_material'),
            sa.ForeignKeyConstraint(['operation_id'], ['mes_operation.id'], name='fk_spc_plan_operation'),
            sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_spc_plan_equipment'),
            sa.UniqueConstraint('plan_code', 'deleted', name='uk_mes_spc_plan_code_deleted'),
            comment='MES IPQC SPC control plans',
        )
        op.create_index('idx_mes_spc_plan_material_status', 'mes_spc_control_plan', ['material_id', 'status'])

    if not _has_table('mes_spc_subgroup'):
        op.create_table(
            'mes_spc_subgroup',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('control_plan_id', sa.BigInteger(), nullable=False),
            sa.Column('subgroup_no', sa.Integer(), nullable=False),
            sa.Column('sampled_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('sample_size', sa.Integer(), nullable=False),
            sa.Column('x_bar', sa.Numeric(18, 6), nullable=False),
            sa.Column('r_value', sa.Numeric(18, 6), nullable=False),
            sa.Column('std_dev', sa.Numeric(18, 6), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=True),
            sa.Column('equipment_id', sa.BigInteger(), nullable=True),
            sa.Column('spec_violation', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('ooc_status', sa.String(30), nullable=False, server_default='INSUFFICIENT_DATA'),
            sa.Column('violated_rules', sa.String(500), nullable=True),
            sa.Column('inspector_id', sa.BigInteger(), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['control_plan_id'], ['mes_spc_control_plan.id'], name='fk_spc_subgroup_plan'),
            sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_spc_subgroup_wo'),
            sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_spc_subgroup_equipment'),
            sa.UniqueConstraint('control_plan_id', 'subgroup_no', 'deleted', name='uk_mes_spc_subgroup_no'),
            comment='MES SPC patrol subgroups',
        )
        op.create_index('idx_mes_spc_subgroup_plan_time', 'mes_spc_subgroup', ['control_plan_id', 'sampled_at'])

    if not _has_table('mes_spc_sample_reading'):
        op.create_table(
            'mes_spc_sample_reading',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('subgroup_id', sa.BigInteger(), nullable=False),
            sa.Column('sample_index', sa.Integer(), nullable=False),
            sa.Column('measured_value', sa.Numeric(18, 6), nullable=False),
            sa.Column('out_of_spec', sa.Boolean(), nullable=False, server_default=sa.false()),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['subgroup_id'], ['mes_spc_subgroup.id'], name='fk_spc_reading_subgroup'),
            sa.UniqueConstraint('subgroup_id', 'sample_index', 'deleted', name='uk_mes_spc_reading_idx'),
            comment='MES SPC individual sample readings',
        )

    if not _has_table('mes_spc_alert'):
        op.create_table(
            'mes_spc_alert',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('alert_no', sa.String(100), nullable=False),
            sa.Column('control_plan_id', sa.BigInteger(), nullable=False),
            sa.Column('subgroup_id', sa.BigInteger(), nullable=False),
            sa.Column('rule_code', sa.String(120), nullable=False),
            sa.Column('severity', sa.String(20), nullable=False, server_default='HIGH'),
            sa.Column('status', sa.String(20), nullable=False, server_default='OPEN'),
            sa.Column('andon_event_id', sa.BigInteger(), nullable=True),
            sa.Column('ncr_id', sa.BigInteger(), nullable=True),
            sa.Column('disposition_notes', sa.Text(), nullable=True),
            sa.Column('resolved_by', sa.BigInteger(), nullable=True),
            sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['control_plan_id'], ['mes_spc_control_plan.id'], name='fk_spc_alert_plan'),
            sa.ForeignKeyConstraint(['subgroup_id'], ['mes_spc_subgroup.id'], name='fk_spc_alert_subgroup'),
            sa.ForeignKeyConstraint(['andon_event_id'], ['mes_production_andon_event.id'], name='fk_spc_alert_andon'),
            sa.ForeignKeyConstraint(['ncr_id'], ['mes_nonconformance_report.id'], name='fk_spc_alert_ncr'),
            sa.UniqueConstraint('alert_no', 'deleted', name='uk_mes_spc_alert_no'),
            comment='MES SPC anomaly alerts and disposition',
        )
        op.create_index('idx_mes_spc_alert_plan_status', 'mes_spc_alert', ['control_plan_id', 'status'])


def downgrade() -> None:
    for table in ('mes_spc_alert', 'mes_spc_sample_reading', 'mes_spc_subgroup', 'mes_spc_control_plan'):
        if _has_table(table):
            op.drop_table(table)
