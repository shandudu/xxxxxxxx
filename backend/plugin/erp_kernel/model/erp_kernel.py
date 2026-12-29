from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, id_key


class KernelOrg(Base):
    """Legal company and physical manufacturing plant organization."""

    __tablename__ = 'erp_kernel_org'
    __table_args__ = (
        sa.UniqueConstraint('company_code', 'plant_code', name='uk_kernel_org_code'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    company_code: Mapped[str] = mapped_column(sa.String(40))
    company_name: Mapped[str] = mapped_column(sa.String(150))
    plant_code: Mapped[str] = mapped_column(sa.String(40))
    plant_name: Mapped[str] = mapped_column(sa.String(150))
    currency: Mapped[str] = mapped_column(sa.String(10), default='CNY', server_default='CNY')
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')


class KernelPeriod(Base):
    """Accounting and logistics posting period lock."""

    __tablename__ = 'erp_kernel_period'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_period_org'),
        sa.UniqueConstraint('org_id', 'period_code', name='uk_kernel_period_code'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_code: Mapped[str] = mapped_column(sa.String(20))
    start_date: Mapped[date] = mapped_column(sa.Date)
    end_date: Mapped[date] = mapped_column(sa.Date)
    status: Mapped[str] = mapped_column(sa.String(20), default='OPEN', server_default='OPEN')
    closed_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    closed_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)


class KernelLocation(Base):
    """Unified physical storage, line-side, virtual WIP order, offcut, and external location."""

    __tablename__ = 'erp_kernel_location'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_loc_org'),
        sa.UniqueConstraint('org_id', 'code', name='uk_kernel_loc_code'),
        sa.Index('idx_kernel_loc_wo', 'org_id', 'work_order_no'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    code: Mapped[str] = mapped_column(sa.String(100))
    name: Mapped[str] = mapped_column(sa.String(150))
    location_kind: Mapped[str] = mapped_column(sa.String(30))
    work_order_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    allow_negative: Mapped[bool] = mapped_column(sa.Boolean, default=False, server_default=sa.false())
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')


class KernelMovementType(Base):
    """SAP-style paired movement type configuration."""

    __tablename__ = 'erp_kernel_movement_type'
    __table_args__ = (
        sa.UniqueConstraint('code', name='uk_kernel_mt_code'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    code: Mapped[str] = mapped_column(sa.String(20))
    name: Mapped[str] = mapped_column(sa.String(120))
    reverse_code: Mapped[str] = mapped_column(sa.String(20))
    from_kind: Mapped[str] = mapped_column(sa.String(30))
    to_kind: Mapped[str] = mapped_column(sa.String(30))
    requires_work_order: Mapped[bool] = mapped_column(sa.Boolean, default=False, server_default=sa.false())
    generates_accounting: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.true())
    is_reversal: Mapped[bool] = mapped_column(sa.Boolean, default=False, server_default=sa.false())


class KernelStockWipLedger(Base):
    """Append-only immutable physical stock and WIP movement ledger (MATDOC equivalent)."""

    __tablename__ = 'erp_kernel_stock_wip_ledger'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_ledger_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_ledger_period'),
        sa.ForeignKeyConstraint(['from_location_id'], ['erp_kernel_location.id'], name='fk_kernel_ledger_from'),
        sa.ForeignKeyConstraint(['to_location_id'], ['erp_kernel_location.id'], name='fk_kernel_ledger_to'),
        sa.ForeignKeyConstraint(['reversal_of_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_ledger_rev'),
        sa.UniqueConstraint('doc_no', name='uk_kernel_ledger_doc'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_ledger_key'),
        sa.Index('idx_kernel_ledger_wo', 'org_id', 'work_order_no'),
        sa.Index('idx_kernel_ledger_period', 'org_id', 'period_id'),
        sa.Index('idx_kernel_ledger_partner', 'org_id', 'partner_code', 'business_date'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    doc_no: Mapped[str] = mapped_column(sa.String(100))
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    business_date: Mapped[date] = mapped_column(sa.Date)
    movement_type_code: Mapped[str] = mapped_column(sa.String(20))
    material_code: Mapped[str] = mapped_column(sa.String(80))
    material_name: Mapped[str] = mapped_column(sa.String(200))
    valuation_class: Mapped[str] = mapped_column(sa.String(40))
    from_location_id: Mapped[int] = mapped_column(sa.BigInteger)
    to_location_id: Mapped[int] = mapped_column(sa.BigInteger)
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    lot_no: Mapped[str] = mapped_column(sa.String(100), default='', server_default='')
    serial_no: Mapped[str | None] = mapped_column(sa.String(120), default=None)
    work_order_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    operation_code: Mapped[str | None] = mapped_column(sa.String(60), default=None)
    partner_code: Mapped[str | None] = mapped_column(sa.String(80), default=None)
    partner_name: Mapped[str | None] = mapped_column(sa.String(150), default=None)
    reason_code: Mapped[str | None] = mapped_column(sa.String(80), default=None)
    reference_type: Mapped[str | None] = mapped_column(sa.String(50), default=None)
    reference_no: Mapped[str | None] = mapped_column(sa.String(120), default=None)
    reversal_of_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    operator_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)


class KernelStockWipBalance(Base):
    """Real-time balance per location, material, and lot (non-null lot_no prevents MySQL unique bypass)."""

    __tablename__ = 'erp_kernel_stock_wip_balance'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_bal_org'),
        sa.ForeignKeyConstraint(['location_id'], ['erp_kernel_location.id'], name='fk_kernel_bal_loc'),
        sa.UniqueConstraint('org_id', 'location_id', 'material_code', 'lot_no', name='uk_kernel_balance_pos'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    location_id: Mapped[int] = mapped_column(sa.BigInteger)
    material_code: Mapped[str] = mapped_column(sa.String(80))
    material_name: Mapped[str] = mapped_column(sa.String(200))
    lot_no: Mapped[str] = mapped_column(sa.String(100), default='', server_default='')
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    version: Mapped[int] = mapped_column(sa.Integer, default=1, server_default='1')


class KernelGlAccount(Base):
    """Chart of Accounts (COA) master table."""

    __tablename__ = 'erp_kernel_gl_account'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_gl_org'),
        sa.UniqueConstraint('org_id', 'code', name='uk_kernel_gl_code'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    code: Mapped[str] = mapped_column(sa.String(40))
    name: Mapped[str] = mapped_column(sa.String(120))
    category: Mapped[str] = mapped_column(sa.String(30))
    normal_direction: Mapped[str] = mapped_column(sa.String(10))
    parent_code: Mapped[str | None] = mapped_column(sa.String(40), default=None)
    is_leaf: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.true())
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')


class KernelAccountRule(Base):
    """Mini-OBYC automatic account determination matrix."""

    __tablename__ = 'erp_kernel_account_rule'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_obyc_org'),
        sa.ForeignKeyConstraint(['debit_account_id'], ['erp_kernel_gl_account.id'], name='fk_kernel_obyc_debit'),
        sa.ForeignKeyConstraint(['credit_account_id'], ['erp_kernel_gl_account.id'], name='fk_kernel_obyc_credit'),
        sa.UniqueConstraint('org_id', 'movement_type_code', 'valuation_class', name='uk_kernel_obyc_rule'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    movement_type_code: Mapped[str] = mapped_column(sa.String(20))
    valuation_class: Mapped[str] = mapped_column(sa.String(40))
    debit_account_id: Mapped[int] = mapped_column(sa.BigInteger)
    credit_account_id: Mapped[int] = mapped_column(sa.BigInteger)
    summary_template: Mapped[str] = mapped_column(
        sa.String(200),
        default='{movement_type} {material_code}',
        server_default='{movement_type} {material_code}',
    )


class KernelUniversalJournal(Base):
    """Mini-ACDOCA universal financial and management accounting journal."""

    __tablename__ = 'erp_kernel_universal_journal'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_uj_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_uj_period'),
        sa.ForeignKeyConstraint(['account_id'], ['erp_kernel_gl_account.id'], name='fk_kernel_uj_account'),
        sa.ForeignKeyConstraint(['source_ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_uj_ledger'),
        sa.UniqueConstraint('voucher_no', 'line_no', name='uk_kernel_uj_line'),
        sa.Index('idx_kernel_uj_period_wo', 'org_id', 'period_id', 'work_order_no'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    voucher_no: Mapped[str] = mapped_column(sa.String(100))
    line_no: Mapped[int] = mapped_column(sa.Integer)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    posting_date: Mapped[date] = mapped_column(sa.Date)
    account_id: Mapped[int] = mapped_column(sa.BigInteger)
    account_code: Mapped[str] = mapped_column(sa.String(40))
    account_name: Mapped[str] = mapped_column(sa.String(120))
    debit_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    credit_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    material_code: Mapped[str | None] = mapped_column(sa.String(80), default=None)
    work_order_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    cost_center_code: Mapped[str | None] = mapped_column(sa.String(60), default=None)
    partner_code: Mapped[str | None] = mapped_column(sa.String(80), default=None)
    source_ledger_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    reversal_of_voucher_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    summary: Mapped[str] = mapped_column(sa.String(300), default='', server_default='')


class KernelBackflushProfile(Base):
    """Hybrid BOM issue mode configuration (DIRECT / BACKFLUSH_OP / BACKFLUSH_COMPLETE / OVERHEAD_EXPENSE)."""

    __tablename__ = 'erp_kernel_backflush_profile'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_bfp_org'),
        sa.ForeignKeyConstraint(['line_side_location_id'], ['erp_kernel_location.id'], name='fk_kernel_bfp_loc'),
        sa.UniqueConstraint('org_id', 'product_code', 'component_code', name='uk_kernel_bf_profile'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    product_code: Mapped[str] = mapped_column(sa.String(80))
    product_name: Mapped[str] = mapped_column(sa.String(200))
    component_code: Mapped[str] = mapped_column(sa.String(80))
    component_name: Mapped[str] = mapped_column(sa.String(200))
    issue_mode: Mapped[str] = mapped_column(sa.String(30))
    qty_per_unit: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    valuation_class: Mapped[str] = mapped_column(sa.String(40))
    standard_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    scrap_rate: Mapped[Decimal] = mapped_column(sa.Numeric(10, 6), default=Decimal('0'), server_default='0')
    backflush_on_scrap: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.true())
    shortage_policy: Mapped[str] = mapped_column(sa.String(20), default='BACKLOG', server_default='BACKLOG')
    line_side_location_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    operation_code: Mapped[str | None] = mapped_column(sa.String(60), default=None)
    require_lot_binding: Mapped[bool] = mapped_column(sa.Boolean, default=False, server_default=sa.false())
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')


class KernelBackflushLog(Base):
    """Execution audit log and shortage backlog queue for reporting-triggered backflush."""

    __tablename__ = 'erp_kernel_backflush_log'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_bfl_org'),
        sa.ForeignKeyConstraint(['line_side_location_id'], ['erp_kernel_location.id'], name='fk_kernel_bfl_loc'),
        sa.ForeignKeyConstraint(['stock_ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_bfl_ledger'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_bf_log_key'),
        sa.Index('idx_kernel_bfl_wo_status', 'org_id', 'work_order_no', 'status'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    report_no: Mapped[str] = mapped_column(sa.String(100))
    work_order_no: Mapped[str] = mapped_column(sa.String(100))
    product_code: Mapped[str] = mapped_column(sa.String(80))
    component_code: Mapped[str] = mapped_column(sa.String(80))
    line_side_location_id: Mapped[int] = mapped_column(sa.BigInteger)
    required_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    flushed_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    shortage_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    lot_no: Mapped[str] = mapped_column(sa.String(100), default='', server_default='')
    operation_code: Mapped[str | None] = mapped_column(sa.String(60), default=None)
    stock_ledger_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    status: Mapped[str] = mapped_column(sa.String(30), default='POSTED', server_default='POSTED')


class KernelWorkOrderSettlement(Base):
    """Work-order settlement with WIP zeroing gate, offcut credit, and variance analysis."""

    __tablename__ = 'erp_kernel_wo_settlement'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_settle_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_settle_period'),
        sa.ForeignKeyConstraint(['wip_location_id'], ['erp_kernel_location.id'], name='fk_kernel_settle_wip'),
        sa.UniqueConstraint('org_id', 'work_order_no', name='uk_kernel_settlement_wo'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_no: Mapped[str] = mapped_column(sa.String(100))
    product_code: Mapped[str] = mapped_column(sa.String(80))
    wip_location_id: Mapped[int] = mapped_column(sa.BigInteger)
    planned_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    good_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    scrap_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    offcut_recovered_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    std_material_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    act_material_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    offcut_credit_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    labor_overhead_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    output_std_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    usage_variance: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    price_variance: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    wip_remaining_qty: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    settlement_voucher_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    status: Mapped[str] = mapped_column(sa.String(20), default='SETTLED', server_default='SETTLED')
    settled_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)


class KernelReconciliationStatement(Base):
    """Kingdee-style monthly supplier AP / customer AR reconciliation statement."""

    __tablename__ = 'erp_kernel_recon_statement'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_recon_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_recon_period'),
        sa.UniqueConstraint('statement_no', name='uk_kernel_recon_no'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    statement_no: Mapped[str] = mapped_column(sa.String(100))
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    party_type: Mapped[str] = mapped_column(sa.String(20))
    party_code: Mapped[str] = mapped_column(sa.String(80))
    party_name: Mapped[str] = mapped_column(sa.String(150))
    period_start: Mapped[date] = mapped_column(sa.Date)
    period_end: Mapped[date] = mapped_column(sa.Date)
    subtotal_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    total_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    adjustment_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    status: Mapped[str] = mapped_column(sa.String(20), default='DRAFT', server_default='DRAFT')
    confirmed_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    confirmed_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    remark: Mapped[str | None] = mapped_column(sa.String(500), default=None)


class KernelReconciliationLine(Base):
    """Lines belonging to a monthly statement; active_ledger_slot prevents duplicate reconciliation."""

    __tablename__ = 'erp_kernel_recon_line'
    __table_args__ = (
        sa.ForeignKeyConstraint(['statement_id'], ['erp_kernel_recon_statement.id'], name='fk_kernel_recon_line_stmt'),
        sa.ForeignKeyConstraint(['ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_recon_line_ledger'),
        sa.UniqueConstraint('ledger_id', 'active_ledger_slot', name='uk_kernel_recon_ledger_active'),
        sa.Index('idx_kernel_recon_line_stmt', 'statement_id'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    statement_id: Mapped[int] = mapped_column(sa.BigInteger)
    line_type: Mapped[str] = mapped_column(sa.String(20))
    material_code: Mapped[str] = mapped_column(sa.String(80))
    material_name: Mapped[str] = mapped_column(sa.String(200))
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    ledger_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    active_ledger_slot: Mapped[int] = mapped_column(sa.BigInteger, default=0, server_default='0')
    remark: Mapped[str | None] = mapped_column(sa.String(300), default=None)


class KernelPartnerInvoice(Base):
    """AP / AR invoice header with Stock Interim clearance and aging tracking."""

    __tablename__ = 'erp_kernel_partner_invoice'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_inv_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_inv_period'),
        sa.ForeignKeyConstraint(['statement_id'], ['erp_kernel_recon_statement.id'], name='fk_kernel_inv_stmt'),
        sa.UniqueConstraint('invoice_no', name='uk_kernel_inv_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_inv_key'),
        sa.Index('idx_kernel_inv_party', 'org_id', 'direction', 'party_code', 'status'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    invoice_no: Mapped[str] = mapped_column(sa.String(100))
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    direction: Mapped[str] = mapped_column(sa.String(10))
    party_code: Mapped[str] = mapped_column(sa.String(80))
    party_name: Mapped[str] = mapped_column(sa.String(150))
    invoice_date: Mapped[date] = mapped_column(sa.Date)
    due_date: Mapped[date] = mapped_column(sa.Date)
    net_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    tax_rate: Mapped[Decimal] = mapped_column(sa.Numeric(10, 6))
    tax_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    gross_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    remaining_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    settled_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    three_way_status: Mapped[str] = mapped_column(
        sa.String(30), default='NOT_APPLICABLE', server_default='NOT_APPLICABLE'
    )
    price_variance_amount: Mapped[Decimal] = mapped_column(
        sa.Numeric(18, 6), default=Decimal('0'), server_default='0'
    )
    voucher_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    statement_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    status: Mapped[str] = mapped_column(sa.String(30), default='OPEN', server_default='OPEN')


class KernelPartnerInvoiceLine(Base):
    """Invoice line enabling exact line-level three-way matching against stock receipt ledgers."""

    __tablename__ = 'erp_kernel_partner_invoice_line'
    __table_args__ = (
        sa.ForeignKeyConstraint(['invoice_id'], ['erp_kernel_partner_invoice.id'], name='fk_kernel_inv_line_head'),
        sa.ForeignKeyConstraint(['source_ledger_id'], ['erp_kernel_stock_wip_ledger.id'], name='fk_kernel_inv_line_ledger'),
        sa.Index('idx_kernel_inv_line_ledger', 'source_ledger_id'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    invoice_id: Mapped[int] = mapped_column(sa.BigInteger)
    line_no: Mapped[int] = mapped_column(sa.Integer)
    material_code: Mapped[str] = mapped_column(sa.String(80))
    material_name: Mapped[str] = mapped_column(sa.String(200))
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    reference_unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    invoice_unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    net_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    tax_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    source_ledger_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    price_variance: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    qty_variance: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')


class KernelPaymentSettlement(Base):
    """AP payment / AR receipt bank transaction record for multi-to-multi invoice allocation."""

    __tablename__ = 'erp_kernel_payment_settlement'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_pay_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_pay_period'),
        sa.UniqueConstraint('payment_no', name='uk_kernel_pay_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_pay_key'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    payment_no: Mapped[str] = mapped_column(sa.String(100))
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    direction: Mapped[str] = mapped_column(sa.String(20))
    party_code: Mapped[str] = mapped_column(sa.String(80))
    party_name: Mapped[str] = mapped_column(sa.String(150))
    payment_date: Mapped[date] = mapped_column(sa.Date)
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unallocated_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    allocated_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    bank_ref: Mapped[str | None] = mapped_column(sa.String(120), default=None)
    voucher_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    status: Mapped[str] = mapped_column(sa.String(30), default='OPEN', server_default='OPEN')


class KernelSettlementAllocation(Base):
    """Odoo-style partial/full many-to-many allocation between payments and invoices."""

    __tablename__ = 'erp_kernel_settlement_allocation'
    __table_args__ = (
        sa.ForeignKeyConstraint(['org_id'], ['erp_kernel_org.id'], name='fk_kernel_alloc_org'),
        sa.ForeignKeyConstraint(['period_id'], ['erp_kernel_period.id'], name='fk_kernel_alloc_period'),
        sa.ForeignKeyConstraint(['payment_id'], ['erp_kernel_payment_settlement.id'], name='fk_kernel_alloc_pay'),
        sa.ForeignKeyConstraint(['invoice_id'], ['erp_kernel_partner_invoice.id'], name='fk_kernel_alloc_inv'),
        sa.UniqueConstraint('idempotency_key', name='uk_kernel_alloc_key'),
        sa.Index('idx_kernel_alloc_inv', 'invoice_id'),
    )

    id: Mapped[id_key] = mapped_column(init=False)
    org_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_id: Mapped[int] = mapped_column(sa.BigInteger)
    payment_id: Mapped[int] = mapped_column(sa.BigInteger)
    invoice_id: Mapped[int] = mapped_column(sa.BigInteger)
    allocated_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')
    allocated_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
