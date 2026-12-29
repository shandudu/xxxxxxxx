"""Add directional substitute material rules, frozen work-order approvals, MRP relief, and issue-line link."""

import sqlalchemy as sa
from alembic import op

revision = 'd2s5u8b3m6n9'
down_revision = 'c9r4f6q8a2b3'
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
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(table):
        return False
    return any(c['name'] == col for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_table('mes_material_substitute_rule'):
        op.create_table(
            'mes_material_substitute_rule',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('rule_code', sa.String(100), nullable=False),
            sa.Column('original_material_id', sa.BigInteger(), nullable=False),
            sa.Column('substitute_material_id', sa.BigInteger(), nullable=False),
            sa.Column('original_code_snapshot', sa.String(80), nullable=False),
            sa.Column('original_name_snapshot', sa.String(200), nullable=False),
            sa.Column('original_unit_id', sa.BigInteger(), nullable=False),
            sa.Column('original_unit_code_snapshot', sa.String(20), nullable=False),
            sa.Column('substitute_code_snapshot', sa.String(80), nullable=False),
            sa.Column('substitute_name_snapshot', sa.String(200), nullable=False),
            sa.Column('substitute_unit_id', sa.BigInteger(), nullable=False),
            sa.Column('substitute_unit_code_snapshot', sa.String(20), nullable=False),
            sa.Column('conversion_ratio', sa.Numeric(18, 6), nullable=False),
            sa.Column('priority', sa.Integer(), nullable=False, server_default='10'),
            sa.Column('product_material_id', sa.BigInteger(), nullable=True),
            sa.Column('operation_id', sa.BigInteger(), nullable=True),
            sa.Column('customer_id', sa.BigInteger(), nullable=True),
            sa.Column('customer_restriction_mode', sa.String(20), nullable=False, server_default='ANY'),
            sa.Column('effective_from', sa.DateTime(timezone=True), nullable=True),
            sa.Column('effective_to', sa.DateTime(timezone=True), nullable=True),
            sa.Column('status', sa.String(30), nullable=False, server_default='DRAFT'),
            sa.Column('submitted_by', sa.BigInteger(), nullable=True),
            sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('approved_by', sa.BigInteger(), nullable=True),
            sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('approval_notes', sa.Text(), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('created_by', sa.BigInteger(), nullable=True),
            sa.Column('updated_by', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['original_material_id'], ['mes_material.id'], name='fk_sub_rule_orig_material'),
            sa.ForeignKeyConstraint(['substitute_material_id'], ['mes_material.id'], name='fk_sub_rule_sub_material'),
            sa.ForeignKeyConstraint(['original_unit_id'], ['mes_unit.id'], name='fk_sub_rule_orig_unit'),
            sa.ForeignKeyConstraint(['substitute_unit_id'], ['mes_unit.id'], name='fk_sub_rule_sub_unit'),
            sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_sub_rule_product'),
            sa.ForeignKeyConstraint(['operation_id'], ['mes_operation.id'], name='fk_sub_rule_operation'),
            sa.ForeignKeyConstraint(['customer_id'], ['erp_customer.id'], name='fk_sub_rule_customer'),
            sa.UniqueConstraint('rule_code', 'deleted', name='uk_mes_sub_rule_code_deleted'),
            comment='MES directional substitute material rules and approvals',
        )
        op.create_index('idx_mes_sub_rule_orig_status', 'mes_material_substitute_rule', ['original_material_id', 'status'])
        op.create_index('idx_mes_sub_rule_sub_material', 'mes_material_substitute_rule', ['substitute_material_id'])

    if not _has_table('mes_work_order_substitute_approval'):
        op.create_table(
            'mes_work_order_substitute_approval',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('approval_no', sa.String(100), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('requirement_id', sa.BigInteger(), nullable=False),
            sa.Column('rule_id', sa.BigInteger(), nullable=False),
            sa.Column('original_material_id', sa.BigInteger(), nullable=False),
            sa.Column('substitute_material_id', sa.BigInteger(), nullable=False),
            sa.Column('original_code_snapshot', sa.String(80), nullable=False),
            sa.Column('original_name_snapshot', sa.String(200), nullable=False),
            sa.Column('substitute_code_snapshot', sa.String(80), nullable=False),
            sa.Column('substitute_name_snapshot', sa.String(200), nullable=False),
            sa.Column('substitute_unit_code_snapshot', sa.String(20), nullable=False),
            sa.Column('conversion_ratio_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('approved_original_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('approved_substitute_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('reason', sa.Text(), nullable=False),
            sa.Column('customer_id', sa.BigInteger(), nullable=True),
            sa.Column('issued_substitute_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('returned_substitute_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('consumed_substitute_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
            sa.Column('approved_by', sa.BigInteger(), nullable=True),
            sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_wo_sub_approval_wo'),
            sa.ForeignKeyConstraint(['requirement_id'], ['mes_work_order_material_requirement.id'], name='fk_wo_sub_approval_req'),
            sa.ForeignKeyConstraint(['rule_id'], ['mes_material_substitute_rule.id'], name='fk_wo_sub_approval_rule'),
            sa.ForeignKeyConstraint(['original_material_id'], ['mes_material.id'], name='fk_wo_sub_approval_orig'),
            sa.ForeignKeyConstraint(['substitute_material_id'], ['mes_material.id'], name='fk_wo_sub_approval_sub'),
            sa.ForeignKeyConstraint(['customer_id'], ['erp_customer.id'], name='fk_wo_sub_approval_customer'),
            sa.UniqueConstraint('approval_no', 'deleted', name='uk_mes_wo_sub_approval_no'),
            comment='MES frozen work-order substitute material approvals',
        )
        op.create_index('idx_mes_wo_sub_approval_wo_req', 'mes_work_order_substitute_approval', ['work_order_id', 'requirement_id'])

    if not _has_table('mes_mrp_substitute_relief'):
        op.create_table(
            'mes_mrp_substitute_relief',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('mrp_run_id', sa.BigInteger(), nullable=False),
            sa.Column('mrp_requirement_id', sa.BigInteger(), nullable=False),
            sa.Column('rule_id', sa.BigInteger(), nullable=False),
            sa.Column('original_material_id', sa.BigInteger(), nullable=False),
            sa.Column('substitute_material_id', sa.BigInteger(), nullable=False),
            sa.Column('original_code_snapshot', sa.String(80), nullable=False),
            sa.Column('substitute_code_snapshot', sa.String(80), nullable=False),
            sa.Column('conversion_ratio_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('shortage_original_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('relieved_original_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('allocated_substitute_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('remaining_shortage_quantity', sa.Numeric(18, 6), nullable=False),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['mrp_run_id'], ['mes_mrp_run.id'], name='fk_mrp_sub_relief_run'),
            sa.ForeignKeyConstraint(['mrp_requirement_id'], ['mes_mrp_requirement.id'], name='fk_mrp_sub_relief_req'),
            sa.ForeignKeyConstraint(['rule_id'], ['mes_material_substitute_rule.id'], name='fk_mrp_sub_relief_rule'),
            sa.ForeignKeyConstraint(['original_material_id'], ['mes_material.id'], name='fk_mrp_sub_relief_orig'),
            sa.ForeignKeyConstraint(['substitute_material_id'], ['mes_material.id'], name='fk_mrp_sub_relief_sub'),
            comment='MES MRP shortage substitute stock relief allocations',
        )
        op.create_index('idx_mes_mrp_sub_relief_run', 'mes_mrp_substitute_relief', ['mrp_run_id'])

    if _has_table('mes_material_issue_line') and not _has_column('mes_material_issue_line', 'substitute_approval_id'):
        op.add_column('mes_material_issue_line', sa.Column('substitute_approval_id', sa.BigInteger(), nullable=True))
        op.create_index('idx_mes_material_issue_line_sub_approval', 'mes_material_issue_line', ['substitute_approval_id'])


def downgrade() -> None:
    if _has_column('mes_material_issue_line', 'substitute_approval_id'):
        op.drop_index('idx_mes_material_issue_line_sub_approval', table_name='mes_material_issue_line')
        op.drop_column('mes_material_issue_line', 'substitute_approval_id')
    for table in (
        'mes_mrp_substitute_relief',
        'mes_work_order_substitute_approval',
        'mes_material_substitute_rule',
    ):
        if _has_table(table):
            op.drop_table(table)
