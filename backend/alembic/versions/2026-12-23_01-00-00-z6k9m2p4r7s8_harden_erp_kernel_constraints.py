"""Harden ERP kernel constraints: ledger partner columns, org-scoped WO settlement UK, widen name columns."""

import sqlalchemy as sa
from alembic import op

revision = 'z6k9m2p4r7s8'
down_revision = 'y5r8c0n2v4p6'
branch_labels = None
depends_on = None


def _has_column(inspector, table: str, column: str) -> bool:
    return any(col['name'] == column for col in inspector.get_columns(table))


def _has_index(inspector, table: str, name: str) -> bool:
    return any(idx['name'] == name for idx in inspector.get_indexes(table))


def _unique_columns(inspector, table: str, name: str) -> list[str] | None:
    for uk in inspector.get_unique_constraints(table):
        if uk['name'] == name:
            return list(uk['column_names'])
    for idx in inspector.get_indexes(table):
        if idx['name'] == name and idx.get('unique'):
            return list(idx['column_names'])
    return None


def upgrade() -> None:
    as_sql = op.get_context().as_sql
    inspector = None if as_sql else sa.inspect(op.get_bind())

    # 1. Partner tracking columns on erp_kernel_stock_wip_ledger
    if as_sql or (inspector and not _has_column(inspector, 'erp_kernel_stock_wip_ledger', 'partner_code')):
        op.add_column('erp_kernel_stock_wip_ledger', sa.Column('partner_code', sa.String(80), nullable=True))
    if as_sql or (inspector and not _has_column(inspector, 'erp_kernel_stock_wip_ledger', 'partner_name')):
        op.add_column('erp_kernel_stock_wip_ledger', sa.Column('partner_name', sa.String(150), nullable=True))
    if as_sql or (inspector and not _has_index(inspector, 'erp_kernel_stock_wip_ledger', 'idx_kernel_ledger_partner')):
        op.create_index(
            'idx_kernel_ledger_partner',
            'erp_kernel_stock_wip_ledger',
            ['org_id', 'partner_code', 'business_date'],
        )

    # 2. Scope uk_kernel_settlement_wo by (org_id, work_order_no)
    uk_cols = None if as_sql else _unique_columns(inspector, 'erp_kernel_wo_settlement', 'uk_kernel_settlement_wo')
    if as_sql or uk_cols == ['work_order_no']:
        # Ensure fk_kernel_settle_org has a supporting index on MySQL before dropping/replacing UK
        if as_sql or (inspector and not _has_index(inspector, 'erp_kernel_wo_settlement', 'idx_kernel_settle_org')):
            op.create_index('idx_kernel_settle_org', 'erp_kernel_wo_settlement', ['org_id'])
        op.drop_constraint('uk_kernel_settlement_wo', 'erp_kernel_wo_settlement', type_='unique')
        op.create_unique_constraint(
            'uk_kernel_settlement_wo',
            'erp_kernel_wo_settlement',
            ['org_id', 'work_order_no'],
        )
        if not as_sql:
            inspector = sa.inspect(op.get_bind())
        if as_sql or (inspector and _has_index(inspector, 'erp_kernel_wo_settlement', 'idx_kernel_settle_org')):
            op.drop_index('idx_kernel_settle_org', table_name='erp_kernel_wo_settlement')

    # 3. Widen material/product/component name columns from 150 to 200 chars to match legacy snapshots
    widen_targets = (
        ('erp_kernel_stock_wip_ledger', 'material_name'),
        ('erp_kernel_stock_wip_balance', 'material_name'),
        ('erp_kernel_backflush_profile', 'product_name'),
        ('erp_kernel_backflush_profile', 'component_name'),
        ('erp_kernel_recon_line', 'material_name'),
        ('erp_kernel_partner_invoice_line', 'material_name'),
    )
    for table, col in widen_targets:
        op.alter_column(
            table,
            col,
            existing_type=sa.String(150),
            type_=sa.String(200),
            existing_nullable=False,
        )


def downgrade() -> None:
    as_sql = op.get_context().as_sql
    inspector = None if as_sql else sa.inspect(op.get_bind())

    widen_targets = (
        ('erp_kernel_partner_invoice_line', 'material_name'),
        ('erp_kernel_recon_line', 'material_name'),
        ('erp_kernel_backflush_profile', 'component_name'),
        ('erp_kernel_backflush_profile', 'product_name'),
        ('erp_kernel_stock_wip_balance', 'material_name'),
        ('erp_kernel_stock_wip_ledger', 'material_name'),
    )
    for table, col in widen_targets:
        op.alter_column(
            table,
            col,
            existing_type=sa.String(200),
            type_=sa.String(150),
            existing_nullable=False,
        )

    uk_cols = None if as_sql else _unique_columns(inspector, 'erp_kernel_wo_settlement', 'uk_kernel_settlement_wo')
    if as_sql or uk_cols == ['org_id', 'work_order_no']:
        # Create supporting index on org_id so MySQL FK fk_kernel_settle_org remains satisfied
        if as_sql or (inspector and not _has_index(inspector, 'erp_kernel_wo_settlement', 'idx_kernel_settle_org')):
            op.create_index('idx_kernel_settle_org', 'erp_kernel_wo_settlement', ['org_id'])
        op.drop_constraint('uk_kernel_settlement_wo', 'erp_kernel_wo_settlement', type_='unique')
        op.create_unique_constraint('uk_kernel_settlement_wo', 'erp_kernel_wo_settlement', ['work_order_no'])

    if as_sql or (inspector and _has_index(inspector, 'erp_kernel_stock_wip_ledger', 'idx_kernel_ledger_partner')):
        op.drop_index('idx_kernel_ledger_partner', table_name='erp_kernel_stock_wip_ledger')
    if as_sql or (inspector and _has_column(inspector, 'erp_kernel_stock_wip_ledger', 'partner_name')):
        op.drop_column('erp_kernel_stock_wip_ledger', 'partner_name')
    if as_sql or (inspector and _has_column(inspector, 'erp_kernel_stock_wip_ledger', 'partner_code')):
        op.drop_column('erp_kernel_stock_wip_ledger', 'partner_code')
