"""Add purchasing RFQ, versioned supplier quotations, award decisions, and PO conversions."""

import sqlalchemy as sa
from alembic import op

revision = 'c9r4f6q8a2b3'
down_revision = 'b8s3u5b7c9n1'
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
    if not _has_table('erp_rfq'):
        op.create_table(
            'erp_rfq',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('rfq_no', sa.String(100), nullable=False),
            sa.Column('title', sa.String(200), nullable=False),
            sa.Column('base_currency', sa.String(10), nullable=False, server_default='CNY'),
            sa.Column('status', sa.String(30), nullable=False, server_default='DRAFT'),
            sa.Column('source_type', sa.String(30), nullable=False, server_default='MANUAL'),
            sa.Column('source_ref_no', sa.String(100), nullable=True),
            sa.Column('deadline_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('created_by', sa.BigInteger(), nullable=True),
            sa.Column('updated_by', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.UniqueConstraint('rfq_no', 'deleted', name='uk_erp_rfq_no_deleted'),
            comment='ERP purchasing request for quotation header',
        )
        op.create_index('idx_erp_rfq_status', 'erp_rfq', ['status'])
        op.create_index('idx_erp_rfq_source', 'erp_rfq', ['source_type', 'source_ref_no'])

    if not _has_table('erp_rfq_line'):
        op.create_table(
            'erp_rfq_line',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('rfq_id', sa.BigInteger(), nullable=False),
            sa.Column('line_no', sa.Integer(), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('unit_id', sa.BigInteger(), nullable=False),
            sa.Column('requested_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('material_code_snapshot', sa.String(80), nullable=False),
            sa.Column('material_name_snapshot', sa.String(200), nullable=False),
            sa.Column('unit_code_snapshot', sa.String(20), nullable=False),
            sa.Column('unit_name_snapshot', sa.String(50), nullable=False),
            sa.Column('awarded_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('converted_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('target_delivery_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['rfq_id'], ['erp_rfq.id'], name='fk_rfq_line_header'),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_rfq_line_material'),
            sa.ForeignKeyConstraint(['unit_id'], ['mes_unit.id'], name='fk_rfq_line_unit'),
            sa.UniqueConstraint('rfq_id', 'line_no', 'deleted', name='uk_erp_rfq_line_no'),
            comment='ERP purchasing RFQ lines',
        )
        op.create_index('idx_erp_rfq_line_material', 'erp_rfq_line', ['material_id'])

    if not _has_table('erp_supplier_quotation'):
        op.create_table(
            'erp_supplier_quotation',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('quote_no', sa.String(100), nullable=False),
            sa.Column('rfq_id', sa.BigInteger(), nullable=False),
            sa.Column('supplier_id', sa.BigInteger(), nullable=False),
            sa.Column('version_no', sa.Integer(), nullable=False),
            sa.Column('supplier_code_snapshot', sa.String(80), nullable=False),
            sa.Column('supplier_name_snapshot', sa.String(200), nullable=False),
            sa.Column('valid_until', sa.DateTime(timezone=True), nullable=False),
            sa.Column('currency', sa.String(10), nullable=False, server_default='CNY'),
            sa.Column('exchange_rate', sa.Numeric(18, 6), nullable=False, server_default='1'),
            sa.Column('valid_from', sa.DateTime(timezone=True), nullable=True),
            sa.Column('payment_terms', sa.String(200), nullable=True),
            sa.Column('status', sa.String(20), nullable=False, server_default='SUBMITTED'),
            sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('created_by', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['rfq_id'], ['erp_rfq.id'], name='fk_supplier_quote_rfq'),
            sa.ForeignKeyConstraint(['supplier_id'], ['erp_supplier.id'], name='fk_supplier_quote_supplier'),
            sa.UniqueConstraint('quote_no', 'deleted', name='uk_erp_supplier_quote_no'),
            sa.UniqueConstraint('rfq_id', 'supplier_id', 'version_no', 'deleted', name='uk_erp_supplier_quote_ver'),
            comment='ERP versioned supplier quotations',
        )
        op.create_index('idx_erp_supplier_quote_rfq_status', 'erp_supplier_quotation', ['rfq_id', 'status'])
        op.create_index('idx_erp_supplier_quote_supplier', 'erp_supplier_quotation', ['supplier_id'])

    if not _has_table('erp_supplier_quotation_line'):
        op.create_table(
            'erp_supplier_quotation_line',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('quotation_id', sa.BigInteger(), nullable=False),
            sa.Column('rfq_line_id', sa.BigInteger(), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('quote_unit_id', sa.BigInteger(), nullable=False),
            sa.Column('quote_unit_code_snapshot', sa.String(20), nullable=False),
            sa.Column('unit_price', sa.Numeric(18, 6), nullable=False),
            sa.Column('normalized_unit_price', sa.Numeric(18, 6), nullable=False),
            sa.Column('normalized_excl_tax_price', sa.Numeric(18, 6), nullable=False),
            sa.Column('unit_conversion_factor', sa.Numeric(18, 6), nullable=False, server_default='1'),
            sa.Column('tax_rate', sa.Numeric(8, 6), nullable=False, server_default='0.13'),
            sa.Column('moq', sa.Numeric(18, 6), nullable=True),
            sa.Column('lead_time_days', sa.Integer(), nullable=False, server_default='7'),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['quotation_id'], ['erp_supplier_quotation.id'], name='fk_quote_line_header'),
            sa.ForeignKeyConstraint(['rfq_line_id'], ['erp_rfq_line.id'], name='fk_quote_line_rfq_line'),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_quote_line_material'),
            sa.ForeignKeyConstraint(['quote_unit_id'], ['mes_unit.id'], name='fk_quote_line_unit'),
            sa.UniqueConstraint('quotation_id', 'rfq_line_id', 'deleted', name='uk_erp_supplier_quote_line'),
            comment='ERP supplier quotation lines',
        )
        op.create_index('idx_erp_supplier_quote_line_rfq_line', 'erp_supplier_quotation_line', ['rfq_line_id'])

    if not _has_table('erp_rfq_award'):
        op.create_table(
            'erp_rfq_award',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('award_no', sa.String(100), nullable=False),
            sa.Column('rfq_id', sa.BigInteger(), nullable=False),
            sa.Column('rfq_line_id', sa.BigInteger(), nullable=False),
            sa.Column('quotation_id', sa.BigInteger(), nullable=False),
            sa.Column('quotation_line_id', sa.BigInteger(), nullable=False),
            sa.Column('supplier_id', sa.BigInteger(), nullable=False),
            sa.Column('supplier_code_snapshot', sa.String(80), nullable=False),
            sa.Column('supplier_name_snapshot', sa.String(200), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('awarded_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('currency_snapshot', sa.String(10), nullable=False),
            sa.Column('exchange_rate_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('unit_conversion_factor_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('unit_price_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('tax_rate_snapshot', sa.Numeric(8, 6), nullable=False),
            sa.Column('normalized_unit_price_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('lead_time_days_snapshot', sa.Integer(), nullable=False),
            sa.Column('selection_reason', sa.Text(), nullable=False),
            sa.Column('converted_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('sqm_score_snapshot', sa.Numeric(7, 2), nullable=True),
            sa.Column('otif_rate_snapshot', sa.Numeric(7, 2), nullable=True),
            sa.Column('avl_status_snapshot', sa.String(30), nullable=False, server_default='NOT_ENROLLED'),
            sa.Column('status', sa.String(30), nullable=False, server_default='AWARDED'),
            sa.Column('awarded_by', sa.BigInteger(), nullable=True),
            sa.Column('awarded_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('last_po_id', sa.BigInteger(), nullable=True),
            sa.Column('last_po_no', sa.String(100), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['rfq_id'], ['erp_rfq.id'], name='fk_rfq_award_rfq'),
            sa.ForeignKeyConstraint(['rfq_line_id'], ['erp_rfq_line.id'], name='fk_rfq_award_rfq_line'),
            sa.ForeignKeyConstraint(['quotation_id'], ['erp_supplier_quotation.id'], name='fk_rfq_award_quote'),
            sa.ForeignKeyConstraint(['quotation_line_id'], ['erp_supplier_quotation_line.id'], name='fk_rfq_award_quote_line'),
            sa.ForeignKeyConstraint(['supplier_id'], ['erp_supplier.id'], name='fk_rfq_award_supplier'),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_rfq_award_material'),
            sa.UniqueConstraint('award_no', 'deleted', name='uk_erp_rfq_award_no'),
            comment='ERP RFQ award decisions and immutable snapshots',
        )
        op.create_index('idx_erp_rfq_award_rfq_line', 'erp_rfq_award', ['rfq_id', 'rfq_line_id'])
        op.create_index('idx_erp_rfq_award_supplier', 'erp_rfq_award', ['supplier_id'])

    if not _has_table('erp_rfq_po_conversion'):
        op.create_table(
            'erp_rfq_po_conversion',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('award_id', sa.BigInteger(), nullable=False),
            sa.Column('purchase_order_id', sa.BigInteger(), nullable=False),
            sa.Column('purchase_order_no', sa.String(100), nullable=False),
            sa.Column('purchase_order_line_id', sa.BigInteger(), nullable=False),
            sa.Column('converted_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('unit_price_snapshot', sa.Numeric(18, 6), nullable=False),
            sa.Column('currency_snapshot', sa.String(10), nullable=False),
            sa.Column('converted_by', sa.BigInteger(), nullable=True),
            sa.Column('converted_at', sa.DateTime(timezone=True), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['award_id'], ['erp_rfq_award.id'], name='fk_rfq_conv_award'),
            sa.ForeignKeyConstraint(['purchase_order_id'], ['erp_purchase_order.id'], name='fk_rfq_conv_po'),
            sa.ForeignKeyConstraint(['purchase_order_line_id'], ['erp_purchase_order_line.id'], name='fk_rfq_conv_po_line'),
            comment='ERP RFQ award to purchase order conversion links',
        )
        op.create_index('idx_erp_rfq_conv_award', 'erp_rfq_po_conversion', ['award_id'])
        op.create_index('idx_erp_rfq_conv_po', 'erp_rfq_po_conversion', ['purchase_order_id'])


def downgrade() -> None:
    for table in (
        'erp_rfq_po_conversion',
        'erp_rfq_award',
        'erp_supplier_quotation_line',
        'erp_supplier_quotation',
        'erp_rfq_line',
        'erp_rfq',
    ):
        if _has_table(table):
            op.drop_table(table)
