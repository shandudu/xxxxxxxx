"""Add customer-side manufacturing quotation and quantity pricing tier tables."""

import sqlalchemy as sa
from alembic import op

revision = 'g5q8u1o6t9m4'
down_revision = 'f4i7o0t5d8e3'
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
    if not _has_table('erp_manufacturing_quotation'):
        op.create_table(
            'erp_manufacturing_quotation',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('quote_no', sa.String(100), nullable=False),
            sa.Column('quote_group_code', sa.String(100), nullable=False),
            sa.Column('version_no', sa.Integer(), nullable=False),
            sa.Column('customer_id', sa.BigInteger(), nullable=False),
            sa.Column('customer_code_snapshot', sa.String(80), nullable=False),
            sa.Column('customer_name_snapshot', sa.String(200), nullable=False),
            sa.Column('product_material_id', sa.BigInteger(), nullable=False),
            sa.Column('product_code_snapshot', sa.String(80), nullable=False),
            sa.Column('product_name_snapshot', sa.String(200), nullable=False),
            sa.Column('valid_until', sa.DateTime(timezone=True), nullable=False),
            sa.Column('currency', sa.String(10), nullable=False, server_default='CNY'),
            sa.Column('bom_id', sa.BigInteger(), nullable=True),
            sa.Column('bom_version_snapshot', sa.String(40), nullable=True),
            sa.Column('routing_id', sa.BigInteger(), nullable=True),
            sa.Column('routing_version_snapshot', sa.String(40), nullable=True),
            sa.Column('material_unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('labor_unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('overhead_unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('subcontract_unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('tooling_amortized_unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('estimated_total_unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('target_margin_rate', sa.Numeric(8, 6), nullable=False, server_default='0.25'),
            sa.Column('bom_routing_snapshot', sa.JSON(), nullable=True),
            sa.Column('status', sa.String(20), nullable=False, server_default='DRAFT'),
            sa.Column('submitted_by', sa.BigInteger(), nullable=True),
            sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('approved_by', sa.BigInteger(), nullable=True),
            sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('approval_notes', sa.Text(), nullable=True),
            sa.Column('sales_order_id', sa.BigInteger(), nullable=True),
            sa.Column('sales_order_no', sa.String(100), nullable=True),
            sa.Column('converted_quantity', sa.Numeric(18, 6), nullable=True),
            sa.Column('converted_unit_price', sa.Numeric(18, 6), nullable=True),
            sa.Column('converted_estimated_unit_cost', sa.Numeric(18, 6), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('created_by', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['customer_id'], ['erp_customer.id'], name='fk_mfg_quote_customer'),
            sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_mfg_quote_product'),
            sa.ForeignKeyConstraint(['bom_id'], ['mes_bom.id'], name='fk_mfg_quote_bom'),
            sa.ForeignKeyConstraint(['routing_id'], ['mes_routing.id'], name='fk_mfg_quote_routing'),
            sa.ForeignKeyConstraint(['sales_order_id'], ['erp_sales_order.id'], name='fk_mfg_quote_sales_order'),
            sa.UniqueConstraint('quote_no', 'deleted', name='uk_erp_mfg_quote_no'),
            sa.UniqueConstraint('quote_group_code', 'version_no', 'deleted', name='uk_erp_mfg_quote_group_ver'),
            comment='ERP customer-side manufacturing quotations with cost snapshots',
        )
        op.create_index('idx_erp_mfg_quote_customer_status', 'erp_manufacturing_quotation', ['customer_id', 'status'])
        op.create_index('idx_erp_mfg_quote_product', 'erp_manufacturing_quotation', ['product_material_id'])

    if not _has_table('erp_manufacturing_quotation_tier'):
        op.create_table(
            'erp_manufacturing_quotation_tier',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('quotation_id', sa.BigInteger(), nullable=False),
            sa.Column('tier_no', sa.Integer(), nullable=False),
            sa.Column('min_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('quoted_unit_price', sa.Numeric(18, 6), nullable=False),
            sa.Column('estimated_unit_cost', sa.Numeric(18, 6), nullable=False),
            sa.Column('estimated_margin_rate', sa.Numeric(8, 6), nullable=False),
            sa.Column('max_quantity', sa.Numeric(18, 6), nullable=True),
            sa.Column('discount_rate', sa.Numeric(8, 6), nullable=False, server_default='0'),
            sa.Column('lead_time_days', sa.Integer(), nullable=False, server_default='14'),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['quotation_id'], ['erp_manufacturing_quotation.id'], name='fk_mfg_quote_tier_header'),
            sa.UniqueConstraint('quotation_id', 'tier_no', 'deleted', name='uk_erp_mfg_quote_tier_no'),
            comment='ERP manufacturing quotation quantity pricing tiers',
        )


def downgrade() -> None:
    for table in ('erp_manufacturing_quotation_tier', 'erp_manufacturing_quotation'):
        if _has_table(table):
            op.drop_table(table)
