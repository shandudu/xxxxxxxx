"""Add ERP kernel Phase 2 reconciliation tables (statements, line-level 3-way match invoices, multi-to-multi allocations)."""

import sqlalchemy as sa
from alembic import op

revision = 'y5r8c0n2v4p6'
down_revision = 'x4k7m9p1r3s5'
branch_labels = None
depends_on = None


def _audit_columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column('created_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('deleted_time', sa.DateTime(timezone=True), nullable=True),
    )


def _create(name: str, *parts) -> None:
    if not op.get_context().as_sql:
        inspector = sa.inspect(op.get_bind())
        if inspector.has_table(name):
            return
    op.create_table(name, *parts, *_audit_columns())


def upgrade() -> None:
    _create(
        'erp_kernel_recon_statement',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('statement_no', sa.String(100), nullable=False),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('party_type', sa.String(20), nullable=False),
        sa.Column('party_code', sa.String(80), nullable=False),
        sa.Column('party_name', sa.String(150), nullable=False),
        sa.Column('period_start', sa.Date(), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('subtotal_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('total_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('adjustment_amount', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('status', sa.String(20), nullable=False, server_default='DRAFT'),
        sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('confirmed_by', sa.BigInteger(), nullable=True),
        sa.Column('remark', sa.String(500), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_recon_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_recon_period'),
        sa.UniqueConstraint('statement_no', name='uk_kernel_recon_no'),
    )
    _create(
        'erp_kernel_recon_line',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('statement_id', sa.BigInteger(), nullable=False),
        sa.Column('line_type', sa.String(20), nullable=False),
        sa.Column('material_code', sa.String(80), nullable=False),
        sa.Column('material_name', sa.String(150), nullable=False),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('unit_price', sa.Numeric(18, 6), nullable=False),
        sa.Column('amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('ledger_id', sa.BigInteger(), nullable=True),
        sa.Column('active_ledger_slot', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('remark', sa.String(300), nullable=True),
        sa.ForeignKeyConstraint(['statement_id'], ['erp_kernel_recon_statement.id'], name='fk_kernel_recon_line_stmt'),
        sa.ForeignKeyConstraint(['ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_recon_line_ledger'),
        sa.UniqueConstraint('ledger_id', 'active_ledger_slot', name='uk_kernel_recon_ledger_active'),
        sa.Index('idx_kernel_recon_line_stmt', 'statement_id'),
    )
    _create(
        'erp_kernel_partner_invoice',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('invoice_no', sa.String(100), nullable=False),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('direction', sa.String(10), nullable=False),
        sa.Column('party_code', sa.String(80), nullable=False),
        sa.Column('party_name', sa.String(150), nullable=False),
        sa.Column('invoice_date', sa.Date(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=False),
        sa.Column('net_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('tax_rate', sa.Numeric(10, 6), nullable=False),
        sa.Column('tax_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('gross_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('remaining_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('settled_amount', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('three_way_status', sa.String(30), nullable=False, server_default='NOT_APPLICABLE'),
        sa.Column('price_variance_amount', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('voucher_no', sa.String(100), nullable=True),
        sa.Column('statement_id', sa.BigInteger(), nullable=True),
        sa.Column('status', sa.String(30), nullable=False, server_default='OPEN'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_inv_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_inv_period'),
        sa.ForeignKeyConstraint(['statement_id'], ['erp_kernel_recon_statement.id'], name='fk_kernel_inv_stmt'),
        sa.UniqueConstraint('invoice_no', name='uk_kernel_inv_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_inv_key'),
        sa.Index('idx_kernel_inv_party', 'org_id', 'direction', 'party_code', 'status'),
    )
    _create(
        'erp_kernel_partner_invoice_line',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('invoice_id', sa.BigInteger(), nullable=False),
        sa.Column('line_no', sa.Integer(), nullable=False),
        sa.Column('material_code', sa.String(80), nullable=False),
        sa.Column('material_name', sa.String(150), nullable=False),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('reference_unit_price', sa.Numeric(18, 6), nullable=False),
        sa.Column('invoice_unit_price', sa.Numeric(18, 6), nullable=False),
        sa.Column('net_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('tax_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('source_ledger_id', sa.BigInteger(), nullable=True),
        sa.Column('price_variance', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('qty_variance', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.ForeignKeyConstraint(['invoice_id'], ['erp_kernel_partner_invoice.id'], name='fk_kernel_inv_line_head'),
        sa.ForeignKeyConstraint(['source_ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_inv_line_ledger'),
        sa.Index('idx_kernel_inv_line_ledger', 'source_ledger_id'),
    )
    _create(
        'erp_kernel_payment_settlement',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('payment_no', sa.String(100), nullable=False),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('direction', sa.String(20), nullable=False),
        sa.Column('party_code', sa.String(80), nullable=False),
        sa.Column('party_name', sa.String(150), nullable=False),
        sa.Column('payment_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('unallocated_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('allocated_amount', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('bank_ref', sa.String(120), nullable=True),
        sa.Column('voucher_no', sa.String(100), nullable=True),
        sa.Column('status', sa.String(30), nullable=False, server_default='OPEN'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_pay_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_pay_period'),
        sa.UniqueConstraint('payment_no', name='uk_kernel_pay_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_pay_key'),
    )
    _create(
        'erp_kernel_settlement_allocation',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('payment_id', sa.BigInteger(), nullable=False),
        sa.Column('invoice_id', sa.BigInteger(), nullable=False),
        sa.Column('allocated_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
        sa.Column('allocated_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_alloc_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_alloc_period'),
        sa.ForeignKeyConstraint(['payment_id'], ['erp_kernel_payment_settlement.id'], name='fk_kernel_alloc_pay'),
        sa.ForeignKeyConstraint(['invoice_id'], ['erp_kernel_partner_invoice.id'], name='fk_kernel_alloc_inv'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_alloc_key'),
        sa.Index('idx_kernel_alloc_inv', 'invoice_id'),
    )


def downgrade() -> None:
    tables = (
        'erp_kernel_settlement_allocation',
        'erp_kernel_payment_settlement',
        'erp_kernel_partner_invoice_line',
        'erp_kernel_partner_invoice',
        'erp_kernel_recon_line',
        'erp_kernel_recon_statement',
    )
    as_sql = op.get_context().as_sql
    inspector = None if as_sql else sa.inspect(op.get_bind())
    for table in tables:
        if as_sql or (inspector and inspector.has_table(table)):
            op.drop_table(table)
