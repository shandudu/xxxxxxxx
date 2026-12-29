from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from backend.common.schema import SchemaBase
from backend.plugin.erp_kernel.enums import IssueMode, PeriodStatus, ShortagePolicy


def _strip_required(value: str, *, upper: bool = False, min_len: int = 1) -> str:
    if not isinstance(value, str):
        raise ValueError('VALUE_MUST_BE_STRING')
    cleaned = value.strip()
    if len(cleaned) < min_len:
        raise ValueError('VALUE_TOO_SHORT')
    return cleaned.upper() if upper else cleaned


class BootstrapDiscreteDemoRequest(SchemaBase):
    company_code: str = Field(default='COMP-01', min_length=1, max_length=40)
    company_name: str = Field(default='精密离散制造示例有限公司', min_length=1, max_length=150)
    plant_code: str = Field(default='PLANT-01', min_length=1, max_length=40)
    plant_name: str = Field(default='铁芯壳体顶盖一号工厂', min_length=1, max_length=150)
    period_code: str | None = Field(default=None, max_length=20)
    seed_initial_stock: bool = True

    @field_validator('company_code', 'plant_code', mode='before')
    @classmethod
    def norm_codes(cls, value: str) -> str:
        return _strip_required(value, upper=True)


class CreatePeriodRequest(SchemaBase):
    org_id: int = Field(ge=1)
    period_code: str = Field(min_length=4, max_length=20)
    start_date: date
    end_date: date

    @field_validator('period_code', mode='before')
    @classmethod
    def norm_period(cls, value: str) -> str:
        return _strip_required(value, upper=True, min_len=4)


class CreateBackflushProfileRequest(SchemaBase):
    org_id: int = Field(ge=1)
    product_code: str = Field(min_length=1, max_length=80)
    product_name: str = Field(min_length=1, max_length=200)
    component_code: str = Field(min_length=1, max_length=80)
    component_name: str = Field(min_length=1, max_length=200)
    issue_mode: IssueMode
    qty_per_unit: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    valuation_class: str = Field(default='RAW', min_length=1, max_length=40)
    standard_unit_cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    scrap_rate: Decimal = Field(default=Decimal('0'), ge=0, le=1, max_digits=10, decimal_places=6)
    backflush_on_scrap: bool = True
    shortage_policy: ShortagePolicy = ShortagePolicy.BACKLOG
    line_side_location_id: int | None = Field(default=None, ge=1)
    operation_code: str | None = Field(default=None, max_length=60)
    require_lot_binding: bool = False

    @field_validator('product_code', 'component_code', 'valuation_class', mode='before')
    @classmethod
    def norm_codes(cls, value: str) -> str:
        return _strip_required(value, upper=True)


class PostMovementRequest(SchemaBase):
    org_id: int = Field(ge=1)
    business_date: date
    movement_type_code: str = Field(min_length=1, max_length=20)
    material_code: str = Field(min_length=1, max_length=80)
    material_name: str = Field(min_length=1, max_length=200)
    valuation_class: str = Field(default='RAW', min_length=1, max_length=40)
    from_location_id: int = Field(ge=1)
    to_location_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    lot_no: str = Field(default='', max_length=100)
    serial_no: str | None = Field(default=None, max_length=120)
    work_order_no: str | None = Field(default=None, max_length=100)
    operation_code: str | None = Field(default=None, max_length=60)
    partner_code: str | None = Field(default=None, max_length=80)
    partner_name: str | None = Field(default=None, max_length=150)
    reason_code: str | None = Field(default=None, max_length=80)
    reference_type: str | None = Field(default=None, max_length=50)
    reference_no: str | None = Field(default=None, max_length=120)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('movement_type_code', 'material_code', 'valuation_class', mode='before')
    @classmethod
    def norm_codes(cls, value: str) -> str:
        return _strip_required(value, upper=True)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)

    @field_validator('lot_no', mode='before')
    @classmethod
    def norm_lot(cls, value: str | None) -> str:
        return (value or '').strip().upper()

    @field_validator('work_order_no', 'operation_code', 'partner_code', 'reason_code', mode='before')
    @classmethod
    def norm_optional_upper(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class ReverseMovementRequest(SchemaBase):
    business_date: date
    reason_code: str = Field(min_length=2, max_length=80)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('reason_code', mode='before')
    @classmethod
    def norm_reason(cls, value: str) -> str:
        return _strip_required(value, min_len=2)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class ReportBackflushRequest(SchemaBase):
    org_id: int = Field(ge=1)
    business_date: date
    report_no: str = Field(min_length=1, max_length=100)
    work_order_no: str = Field(min_length=1, max_length=100)
    product_code: str = Field(min_length=1, max_length=80)
    product_name: str = Field(default='', max_length=200)
    good_qty: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    scrap_qty: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    operation_code: str | None = Field(default=None, max_length=60)
    component_lots: dict[str, str] = Field(default_factory=dict)
    excluded_component_codes: list[str] = Field(default_factory=list)
    post_finished_receipt: bool = True
    fg_location_id: int | None = Field(default=None, ge=1)
    fg_lot_no: str = Field(default='', max_length=100)
    fg_standard_unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('fg_lot_no', mode='before')
    @classmethod
    def norm_fg_lot(cls, value: str | None) -> str:
        return (value or '').strip().upper()

    @field_validator('report_no', 'work_order_no', 'product_code', mode='before')
    @classmethod
    def norm_codes(cls, value: str) -> str:
        return _strip_required(value, upper=True)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class ClearBacklogRequest(SchemaBase):
    business_date: date
    lot_no: str = Field(default='', max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('lot_no', mode='before')
    @classmethod
    def norm_lot(cls, value: str | None) -> str:
        return (value or '').strip().upper()

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class RecoverOffcutRequest(SchemaBase):
    org_id: int = Field(ge=1)
    business_date: date
    work_order_no: str = Field(min_length=1, max_length=100)
    material_code: str = Field(min_length=1, max_length=80)
    material_name: str = Field(min_length=1, max_length=200)
    offcut_location_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    unit_cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    lot_no: str = Field(default='', max_length=100)
    reason_code: str = Field(default='STAMPING_OFFCUT', max_length=80)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('work_order_no', 'material_code', mode='before')
    @classmethod
    def norm_codes(cls, value: str) -> str:
        return _strip_required(value, upper=True)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class SettleWorkOrderRequest(SchemaBase):
    org_id: int = Field(ge=1)
    business_date: date
    work_order_no: str = Field(min_length=1, max_length=100)
    product_code: str = Field(min_length=1, max_length=80)
    planned_qty: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    good_qty: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    scrap_qty: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    labor_overhead_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    price_variance: Decimal = Field(default=Decimal('0'), max_digits=18, decimal_places=6)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('work_order_no', 'product_code', mode='before')
    @classmethod
    def norm_codes(cls, value: str) -> str:
        return _strip_required(value, upper=True)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class KernelOrgDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    company_code: str
    company_name: str
    plant_code: str
    plant_name: str
    currency: str
    status: str


class KernelPeriodDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    period_code: str
    start_date: date
    end_date: date
    status: PeriodStatus
    closed_at: datetime | None
    closed_by: int | None


class KernelLocationDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    code: str
    name: str
    location_kind: str
    work_order_no: str | None
    allow_negative: bool
    status: str


class KernelMovementTypeDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    reverse_code: str
    from_kind: str
    to_kind: str
    requires_work_order: bool
    generates_accounting: bool
    is_reversal: bool


class KernelGlAccountDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    code: str
    name: str
    category: str
    normal_direction: str
    parent_code: str | None
    is_leaf: bool
    status: str


class KernelAccountRuleDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    movement_type_code: str
    valuation_class: str
    debit_account_id: int
    credit_account_id: int
    summary_template: str


class KernelBackflushProfileDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    product_code: str
    product_name: str
    component_code: str
    component_name: str
    issue_mode: str
    qty_per_unit: Decimal
    valuation_class: str
    standard_unit_cost: Decimal
    scrap_rate: Decimal
    backflush_on_scrap: bool
    shortage_policy: str
    line_side_location_id: int | None
    operation_code: str | None
    require_lot_binding: bool
    status: str


class KernelStockWipBalanceDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    location_id: int
    material_code: str
    material_name: str
    lot_no: str
    quantity: Decimal
    unit_cost: Decimal
    version: int
    location_code: str = ''
    location_name: str = ''
    location_kind: str = ''
    work_order_no: str | None = None


class KernelStockWipLedgerDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doc_no: str
    org_id: int
    period_id: int
    business_date: date
    movement_type_code: str
    material_code: str
    material_name: str
    valuation_class: str
    from_location_id: int
    to_location_id: int
    quantity: Decimal
    unit_cost: Decimal
    amount: Decimal
    lot_no: str
    serial_no: str | None
    work_order_no: str | None
    operation_code: str | None
    partner_code: str | None = None
    partner_name: str | None = None
    reason_code: str | None
    reference_type: str | None
    reference_no: str | None
    reversal_of_id: int | None
    operator_id: int | None
    created_time: datetime
    from_location_code: str = ''
    to_location_code: str = ''
    is_reversed: bool = False


class KernelUniversalJournalDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    voucher_no: str
    line_no: int
    org_id: int
    period_id: int
    posting_date: date
    account_id: int
    account_code: str
    account_name: str
    debit_amount: Decimal
    credit_amount: Decimal
    quantity: Decimal
    material_code: str | None
    work_order_no: str | None
    cost_center_code: str | None
    partner_code: str | None
    source_ledger_id: int | None
    reversal_of_voucher_no: str | None
    summary: str
    created_time: datetime


class KernelBackflushLogDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    report_no: str
    work_order_no: str
    product_code: str
    component_code: str
    line_side_location_id: int
    required_qty: Decimal
    flushed_qty: Decimal
    shortage_qty: Decimal
    lot_no: str
    operation_code: str | None
    stock_ledger_id: int | None
    status: str
    created_time: datetime


class KernelWorkOrderSettlementDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    period_id: int
    work_order_no: str
    product_code: str
    wip_location_id: int
    planned_qty: Decimal
    good_qty: Decimal
    scrap_qty: Decimal
    offcut_recovered_qty: Decimal
    std_material_cost: Decimal
    act_material_cost: Decimal
    offcut_credit_amount: Decimal
    labor_overhead_cost: Decimal
    output_std_cost: Decimal
    usage_variance: Decimal
    price_variance: Decimal
    wip_remaining_qty: Decimal
    settlement_voucher_no: str | None
    status: str
    settled_at: datetime | None


class WipSummaryRow(SchemaBase):
    work_order_no: str
    wip_location_id: int
    wip_location_code: str
    total_qty: Decimal
    item_count: int
    open_backlog_count: int
    can_settle: bool
    items: list[KernelStockWipBalanceDetail] = Field(default_factory=list)
    status: Literal['OPEN', 'READY_TO_SETTLE', 'SETTLED']


class TrialBalanceRow(SchemaBase):
    account_id: int
    account_code: str
    account_name: str
    category: str
    debit_total: Decimal
    credit_total: Decimal
    net_balance: Decimal


class TrialBalanceReport(SchemaBase):
    org_id: int
    period_id: int | None
    total_debit: Decimal
    total_credit: Decimal
    difference: Decimal
    balanced: bool
    rows: list[TrialBalanceRow]


class KernelDashboard(SchemaBase):
    org_count: int
    open_period_count: int
    active_wip_orders: int
    open_backflush_backlogs: int
    ledger_count: int
    journal_line_count: int
    trial_balance_diff: Decimal
    trial_balanced: bool
    settled_order_count: int


class ReportBackflushResult(SchemaBase):
    report_no: str
    work_order_no: str
    logs: list[KernelBackflushLogDetail]
    fg_ledger: KernelStockWipLedgerDetail | None = None
    wip_location_code: str


class BootstrapDemoResult(SchemaBase):
    org: KernelOrgDetail
    period: KernelPeriodDetail
    location_count: int
    movement_type_count: int
    account_count: int
    rule_count: int
    profile_count: int
    seeded_stock_docs: int


class KernelLedgerPage(SchemaBase):
    items: list[KernelStockWipLedgerDetail]
    total: int
    page: int
    size: int


class KernelJournalPage(SchemaBase):
    items: list[KernelUniversalJournalDetail]
    total: int
    page: int
    size: int


class ClosePeriodRequest(SchemaBase):
    carry_forward_pnl: bool = True


class FinancialStatementLine(SchemaBase):
    account_id: int
    account_code: str
    account_name: str
    category: str
    amount: Decimal


class IncomeStatementReport(SchemaBase):
    org_id: int
    period_id: int | None = None
    period_code: str | None = None
    revenue: Decimal
    cost_of_goods_sold: Decimal
    production_variance: Decimal
    purchase_price_variance: Decimal
    gross_profit: Decimal
    gross_margin_pct: Decimal
    net_profit: Decimal
    lines: list[FinancialStatementLine] = Field(default_factory=list)


class BalanceSheetReport(SchemaBase):
    org_id: int
    period_id: int | None = None
    as_of_date: date | None = None
    assets: list[FinancialStatementLine] = Field(default_factory=list)
    liabilities: list[FinancialStatementLine] = Field(default_factory=list)
    equity: list[FinancialStatementLine] = Field(default_factory=list)
    total_assets: Decimal
    total_liabilities: Decimal
    posted_equity: Decimal
    unclosed_net_profit: Decimal
    total_equity: Decimal
    total_liabilities_and_equity: Decimal
    difference: Decimal
    balanced: bool


class WorkOrderVarianceRow(SchemaBase):
    settlement_id: int
    period_id: int
    work_order_no: str
    product_code: str
    planned_qty: Decimal
    good_qty: Decimal
    scrap_qty: Decimal
    yield_pct: Decimal
    std_material_cost: Decimal
    act_material_cost: Decimal
    offcut_credit_amount: Decimal
    labor_overhead_cost: Decimal
    actual_net_cost: Decimal
    output_std_cost: Decimal
    usage_variance: Decimal
    price_variance: Decimal
    total_variance: Decimal
    variance_rate_pct: Decimal
    settlement_voucher_no: str | None = None
    settled_at: datetime | None = None


class WorkOrderVarianceReport(SchemaBase):
    org_id: int
    period_id: int | None = None
    settled_count: int
    total_output_std_cost: Decimal
    total_actual_net_cost: Decimal
    total_usage_variance: Decimal
    total_price_variance: Decimal
    total_variance: Decimal
    rows: list[WorkOrderVarianceRow] = Field(default_factory=list)


class PeriodCloseCheckItem(SchemaBase):
    code: str
    name: str
    severity: Literal['BLOCKING', 'WARNING', 'INFO']
    passed: bool
    detail: str


class PeriodCloseCheckReport(SchemaBase):
    org_id: int
    period_id: int
    period_code: str
    status: str
    can_close: bool
    blocking_count: int
    warning_count: int
    wip_open_order_count: int
    wip_book_value: Decimal
    inventory_subledger_value: Decimal
    inventory_gl_value: Decimal
    items: list[PeriodCloseCheckItem] = Field(default_factory=list)
