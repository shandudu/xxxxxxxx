"""Add SAP-inspired unified ERP+MOM kernel tables (stock/WIP ledger, Mini-OBYC, Mini-ACDOCA, backflush, settlement)."""

import sqlalchemy as sa
from alembic import op

revision = 'x4k7m9p1r3s5'
down_revision = 'w3e6c8o0a2p4'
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
        'erp_kernel_org',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('company_code', sa.String(40), nullable=False),
        sa.Column('company_name', sa.String(150), nullable=False),
        sa.Column('plant_code', sa.String(40), nullable=False),
        sa.Column('plant_name', sa.String(150), nullable=False),
        sa.Column('currency', sa.String(10), nullable=False, server_default='CNY'),
        sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
        sa.UniqueConstraint('company_code', 'plant_code', name='uk_kernel_org_code'),
    )
    _create(
        'erp_kernel_period',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_code', sa.String(20), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='OPEN'),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_period_org'),
        sa.UniqueConstraint('org_id', 'period_code', name='uk_kernel_period_code'),
    )
    _create(
        'erp_kernel_location',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('code', sa.String(100), nullable=False),
        sa.Column('name', sa.String(150), nullable=False),
        sa.Column('location_kind', sa.String(30), nullable=False),
        sa.Column('work_order_no', sa.String(100), nullable=True),
        sa.Column('allow_negative', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_loc_org'),
        sa.UniqueConstraint('org_id', 'code', name='uk_kernel_loc_code'),
        sa.Index('idx_kernel_loc_wo', 'org_id', 'work_order_no'),
    )
    _create(
        'erp_kernel_movement_type',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('code', sa.String(20), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('reverse_code', sa.String(20), nullable=False),
        sa.Column('from_kind', sa.String(30), nullable=False),
        sa.Column('to_kind', sa.String(30), nullable=False),
        sa.Column('requires_work_order', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('generates_accounting', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('is_reversal', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint('code', name='uk_kernel_mt_code'),
    )
    _create(
        'erp_kernel_stock_wip_ledger',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('doc_no', sa.String(100), nullable=False),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('business_date', sa.Date(), nullable=False),
        sa.Column('movement_type_code', sa.String(20), nullable=False),
        sa.Column('material_code', sa.String(80), nullable=False),
        sa.Column('material_name', sa.String(150), nullable=False),
        sa.Column('valuation_class', sa.String(40), nullable=False),
        sa.Column('from_location_id', sa.BigInteger(), nullable=False),
        sa.Column('to_location_id', sa.BigInteger(), nullable=False),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('unit_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('lot_no', sa.String(100), nullable=False, server_default=''),
        sa.Column('serial_no', sa.String(120), nullable=True),
        sa.Column('work_order_no', sa.String(100), nullable=True),
        sa.Column('operation_code', sa.String(60), nullable=True),
        sa.Column('reason_code', sa.String(80), nullable=True),
        sa.Column('reference_type', sa.String(50), nullable=True),
        sa.Column('reference_no', sa.String(120), nullable=True),
        sa.Column('reversal_of_id', sa.BigInteger(), nullable=True),
        sa.Column('operator_id', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_ledger_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_ledger_period'),
        sa.ForeignKeyConstraint(['from_location_id'], ['erp_kernel_location.id'], name='fk_kernel_ledger_from'),
        sa.ForeignKeyConstraint(['to_location_id'], ['erp_kernel_location.id'], name='fk_kernel_ledger_to'),
        sa.ForeignKeyConstraint(['reversal_of_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_ledger_rev'),
        sa.UniqueConstraint('doc_no', name='uk_kernel_ledger_doc'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_ledger_key'),
        sa.Index('idx_kernel_ledger_wo', 'org_id', 'work_order_no'),
        sa.Index('idx_kernel_ledger_period', 'org_id', 'period_id'),
    )
    _create(
        'erp_kernel_stock_wip_balance',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('location_id', sa.BigInteger(), nullable=False),
        sa.Column('material_code', sa.String(80), nullable=False),
        sa.Column('material_name', sa.String(150), nullable=False),
        sa.Column('lot_no', sa.String(100), nullable=False, server_default=''),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('unit_cost', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_bal_org'),
        sa.ForeignKeyConstraint(['location_id'], ['erp_kernel_location.id'], name='fk_kernel_bal_loc'),
        sa.UniqueConstraint('org_id', 'location_id', 'material_code', 'lot_no', name='uk_kernel_balance_pos'),
    )
    _create(
        'erp_kernel_gl_account',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('code', sa.String(40), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('category', sa.String(30), nullable=False),
        sa.Column('normal_direction', sa.String(10), nullable=False),
        sa.Column('parent_code', sa.String(40), nullable=True),
        sa.Column('is_leaf', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_gl_org'),
        sa.UniqueConstraint('org_id', 'code', name='uk_kernel_gl_code'),
    )
    _create(
        'erp_kernel_account_rule',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('movement_type_code', sa.String(20), nullable=False),
        sa.Column('valuation_class', sa.String(40), nullable=False),
        sa.Column('debit_account_id', sa.BigInteger(), nullable=False),
        sa.Column('credit_account_id', sa.BigInteger(), nullable=False),
        sa.Column('summary_template', sa.String(200), nullable=False, server_default='{movement_type} {material_code}'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_obyc_org'),
        sa.ForeignKeyConstraint(['debit_account_id'], ['erp_kernel_gl_account.id'], name='fk_kernel_obyc_debit'),
        sa.ForeignKeyConstraint(['credit_account_id'], ['erp_kernel_gl_account.id'], name='fk_kernel_obyc_credit'),
        sa.UniqueConstraint('org_id', 'movement_type_code', 'valuation_class', name='uk_kernel_obyc_rule'),
    )
    _create(
        'erp_kernel_universal_journal',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('voucher_no', sa.String(100), nullable=False),
        sa.Column('line_no', sa.Integer(), nullable=False),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('posting_date', sa.Date(), nullable=False),
        sa.Column('account_id', sa.BigInteger(), nullable=False),
        sa.Column('account_code', sa.String(40), nullable=False),
        sa.Column('account_name', sa.String(120), nullable=False),
        sa.Column('debit_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('credit_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('material_code', sa.String(80), nullable=True),
        sa.Column('work_order_no', sa.String(100), nullable=True),
        sa.Column('cost_center_code', sa.String(60), nullable=True),
        sa.Column('partner_code', sa.String(80), nullable=True),
        sa.Column('source_ledger_id', sa.BigInteger(), nullable=True),
        sa.Column('reversal_of_voucher_no', sa.String(100), nullable=True),
        sa.Column('summary', sa.String(300), nullable=False, server_default=''),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_uj_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_uj_period'),
        sa.ForeignKeyConstraint(['account_id'], ['erp_kernel_gl_account.id'], name='fk_kernel_uj_account'),
        sa.ForeignKeyConstraint(['source_ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_uj_ledger'),
        sa.UniqueConstraint('voucher_no', 'line_no', name='uk_kernel_uj_line'),
        sa.Index('idx_kernel_uj_period_wo', 'org_id', 'period_id', 'work_order_no'),
    )
    _create(
        'erp_kernel_backflush_profile',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('product_code', sa.String(80), nullable=False),
        sa.Column('product_name', sa.String(150), nullable=False),
        sa.Column('component_code', sa.String(80), nullable=False),
        sa.Column('component_name', sa.String(150), nullable=False),
        sa.Column('issue_mode', sa.String(30), nullable=False),
        sa.Column('qty_per_unit', sa.Numeric(18, 6), nullable=False),
        sa.Column('valuation_class', sa.String(40), nullable=False),
        sa.Column('standard_unit_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('scrap_rate', sa.Numeric(10, 6), nullable=False, server_default='0'),
        sa.Column('backflush_on_scrap', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('shortage_policy', sa.String(20), nullable=False, server_default='BACKLOG'),
        sa.Column('line_side_location_id', sa.BigInteger(), nullable=True),
        sa.Column('operation_code', sa.String(60), nullable=True),
        sa.Column('require_lot_binding', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(20), nullable=False, server_default='ACTIVE'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_bfp_org'),
        sa.ForeignKeyConstraint(['line_side_location_id'], ['erp_kernel_location.id'], name='fk_kernel_bfp_loc'),
        sa.UniqueConstraint('org_id', 'product_code', 'component_code', name='uk_kernel_bf_profile'),
    )
    _create(
        'erp_kernel_backflush_log',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('report_no', sa.String(100), nullable=False),
        sa.Column('work_order_no', sa.String(100), nullable=False),
        sa.Column('product_code', sa.String(80), nullable=False),
        sa.Column('component_code', sa.String(80), nullable=False),
        sa.Column('line_side_location_id', sa.BigInteger(), nullable=False),
        sa.Column('required_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('flushed_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('shortage_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('lot_no', sa.String(100), nullable=False, server_default=''),
        sa.Column('operation_code', sa.String(60), nullable=True),
        sa.Column('stock_ledger_id', sa.BigInteger(), nullable=True),
        sa.Column('status', sa.String(30), nullable=False, server_default='POSTED'),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_bfl_org'),
        sa.ForeignKeyConstraint(['line_side_location_id'], ['erp_kernel_location.id'], name='fk_kernel_bfl_loc'),
        sa.ForeignKeyConstraint(['stock_ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_bfl_ledger'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_bf_log_key'),
        sa.Index('idx_kernel_bfl_wo_status', 'org_id', 'work_order_no', 'status'),
    )
    _create(
        'erp_kernel_wo_settlement',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('org_id', sa.BigInteger(), nullable=False),
        sa.Column('period_id', sa.BigInteger(), nullable=False),
        sa.Column('work_order_no', sa.String(100), nullable=False),
        sa.Column('product_code', sa.String(80), nullable=False),
        sa.Column('wip_location_id', sa.BigInteger(), nullable=False),
        sa.Column('planned_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('good_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('scrap_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('offcut_recovered_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('std_material_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('act_material_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('offcut_credit_amount', sa.Numeric(18, 6), nullable=False),
        sa.Column('labor_overhead_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('output_std_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('usage_variance', sa.Numeric(18, 6), nullable=False),
        sa.Column('price_variance', sa.Numeric(18, 6), nullable=False),
        sa.Column('wip_remaining_qty', sa.Numeric(18, 6), nullable=False),
        sa.Column('settlement_voucher_no', sa.String(100), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='SETTLED'),
        sa.Column('settled_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_settle_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_settle_period'),
        sa.ForeignKeyConstraint(['wip_location_id'], ['erp_kernel_location.id'], name='fk_kernel_settle_wip'),
        sa.UniqueConstraint('work_order_no', name='uk_kernel_settlement_wo'),
    )


def downgrade() -> None:
    tables = (
        'erp_kernel_wo_settlement',
        'erp_kernel_backflush_log',
        'erp_kernel_backflush_profile',
        'erp_kernel_universal_journal',
        'erp_kernel_account_rule',
        'erp_kernel_gl_account',
        'erp_kernel_stock_wip_balance',
        'erp_kernel_stock_wip_ledger',
        'erp_kernel_movement_type',
        'erp_kernel_location',
        'erp_kernel_period',
        'erp_kernel_org',
    )
    as_sql = op.get_context().as_sql
    inspector = None if as_sql else sa.inspect(op.get_bind())
    for table in tables:
        if as_sql or (inspector and inspector.has_table(table)):
            op.drop_table(table)
