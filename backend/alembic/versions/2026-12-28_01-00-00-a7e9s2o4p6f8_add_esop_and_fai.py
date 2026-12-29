"""Add eSOP controlled documents, frozen snapshots, confirmations, and First Article Inspection (FAI)."""

import sqlalchemy as sa
from alembic import op

revision = 'a7e9s2o4p6f8'
down_revision = 'z6k9m2p4r7s8'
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
    if not _has_table('mes_esop_document'):
        op.create_table(
            'mes_esop_document',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('doc_code', sa.String(80), nullable=False),
            sa.Column('doc_title', sa.String(200), nullable=False),
            sa.Column('version', sa.String(30), nullable=False),
            sa.Column('operation_id', sa.BigInteger(), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=True),
            sa.Column('content_type', sa.String(20), nullable=False, server_default='STEP_GUIDE'),
            sa.Column('attachment_url', sa.String(500), nullable=True),
            sa.Column('steps_json', sa.Text(), nullable=True),
            sa.Column('require_confirmation', sa.Boolean(), nullable=False, server_default=sa.text('1')),
            sa.Column('require_fai', sa.Boolean(), nullable=False, server_default=sa.text('1')),
            sa.Column('status', sa.String(20), nullable=False, server_default='DRAFT'),
            sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('published_by', sa.BigInteger(), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['operation_id'], ['mes_operation.id'], name='fk_esop_doc_operation'),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_esop_doc_material'),
            sa.UniqueConstraint('doc_code', 'version', 'deleted', name='uk_mes_esop_doc_ver'),
            comment='MES controlled eSOP document versions',
        )
        op.create_index(
            'idx_mes_esop_scope_status',
            'mes_esop_document',
            ['operation_id', 'material_id', 'status'],
        )

    if not _has_table('mes_wo_operation_esop'):
        op.create_table(
            'mes_wo_operation_esop',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_operation_id', sa.BigInteger(), nullable=False),
            sa.Column('esop_document_id', sa.BigInteger(), nullable=False),
            sa.Column('doc_code_snapshot', sa.String(80), nullable=False),
            sa.Column('doc_title_snapshot', sa.String(200), nullable=False),
            sa.Column('version_snapshot', sa.String(30), nullable=False),
            sa.Column('content_type_snapshot', sa.String(20), nullable=False),
            sa.Column('frozen_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('attachment_url_snapshot', sa.String(500), nullable=True),
            sa.Column('steps_json_snapshot', sa.Text(), nullable=True),
            sa.Column('require_confirmation_snapshot', sa.Boolean(), nullable=False, server_default=sa.text('1')),
            sa.Column('require_fai_snapshot', sa.Boolean(), nullable=False, server_default=sa.text('1')),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_wo_op_esop_order'),
            sa.ForeignKeyConstraint(
                ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_wo_op_esop_operation'
            ),
            sa.ForeignKeyConstraint(['esop_document_id'], ['mes_esop_document.id'], name='fk_wo_op_esop_doc'),
            sa.UniqueConstraint('work_order_operation_id', 'deleted', name='uk_mes_wo_op_esop'),
            comment='MES frozen eSOP snapshots per work-order operation',
        )

    if not _has_table('mes_esop_confirmation'):
        op.create_table(
            'mes_esop_confirmation',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_operation_id', sa.BigInteger(), nullable=False),
            sa.Column('wo_operation_esop_id', sa.BigInteger(), nullable=False),
            sa.Column('operator_id', sa.BigInteger(), nullable=False),
            sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('step_ack_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_esop_confirm_order'),
            sa.ForeignKeyConstraint(
                ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_esop_confirm_operation'
            ),
            sa.ForeignKeyConstraint(
                ['wo_operation_esop_id'], ['mes_wo_operation_esop.id'], name='fk_esop_confirm_snapshot'
            ),
            sa.UniqueConstraint(
                'work_order_operation_id',
                'operator_id',
                'wo_operation_esop_id',
                'deleted',
                name='uk_mes_esop_confirm_op',
            ),
            comment='MES operator eSOP reading confirmations',
        )

    if not _has_table('mes_first_article_inspection'):
        op.create_table(
            'mes_first_article_inspection',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('fai_no', sa.String(100), nullable=False),
            sa.Column('work_order_id', sa.BigInteger(), nullable=False),
            sa.Column('work_order_operation_id', sa.BigInteger(), nullable=False),
            sa.Column('sample_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('submitted_by', sa.BigInteger(), nullable=False),
            sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('wo_operation_esop_id', sa.BigInteger(), nullable=True),
            sa.Column('attempt_no', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('status', sa.String(20), nullable=False, server_default='PENDING'),
            sa.Column('measurements_json', sa.Text(), nullable=True),
            sa.Column('result_summary', sa.Text(), nullable=True),
            sa.Column('decided_by', sa.BigInteger(), nullable=True),
            sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('decision_reason', sa.Text(), nullable=True),
            sa.Column('override_by', sa.BigInteger(), nullable=True),
            sa.Column('override_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('override_reason', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_fai_order'),
            sa.ForeignKeyConstraint(
                ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_fai_operation'
            ),
            sa.ForeignKeyConstraint(['wo_operation_esop_id'], ['mes_wo_operation_esop.id'], name='fk_fai_esop_snapshot'),
            sa.UniqueConstraint('fai_no', 'deleted', name='uk_mes_fai_no'),
            comment='MES first article inspection and release records',
        )
        op.create_index(
            'idx_mes_fai_wo_op_status',
            'mes_first_article_inspection',
            ['work_order_id', 'work_order_operation_id', 'status'],
        )


def downgrade() -> None:
    for name in (
        'mes_first_article_inspection',
        'mes_esop_confirmation',
        'mes_wo_operation_esop',
        'mes_esop_document',
    ):
        if op.get_context().as_sql or _has_table(name):
            op.drop_table(name)
