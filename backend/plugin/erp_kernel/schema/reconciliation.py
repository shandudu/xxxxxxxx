from datetime import date, datetime
from decimal import Decimal

from pydantic import ConfigDict, Field, field_validator

from backend.common.schema import SchemaBase
from backend.plugin.erp_kernel.enums import InvoiceDirection, PartyType, PaymentDirection
from backend.plugin.erp_kernel.schema.erp_kernel import _strip_required


class StatementAdjustmentInput(SchemaBase):
    material_code: str = Field(default='ADJ', min_length=1, max_length=80)
    material_name: str = Field(default='对账调差/折让', min_length=1, max_length=200)
    quantity: Decimal = Field(default=Decimal('1'), max_digits=18, decimal_places=6)
    amount: Decimal = Field(max_digits=18, decimal_places=6)
    remark: str | None = Field(default=None, max_length=300)

    @field_validator('material_code', mode='before')
    @classmethod
    def norm_code(cls, value: str) -> str:
        return _strip_required(value, upper=True)


class GenerateStatementRequest(SchemaBase):
    org_id: int = Field(ge=1)
    party_type: PartyType
    party_code: str = Field(min_length=1, max_length=80)
    party_name: str = Field(min_length=1, max_length=150)
    period_start: date
    period_end: date
    ledger_ids: list[int] | None = None
    adjustments: list[StatementAdjustmentInput] = Field(default_factory=list)
    remark: str | None = Field(default=None, max_length=500)

    @field_validator('party_code', mode='before')
    @classmethod
    def norm_code(cls, value: str) -> str:
        return _strip_required(value, upper=True)


class CreateInvoiceLineInput(SchemaBase):
    material_code: str = Field(min_length=1, max_length=80)
    material_name: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    invoice_unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    source_ledger_id: int | None = Field(default=None, ge=1)

    @field_validator('material_code', mode='before')
    @classmethod
    def norm_code(cls, value: str) -> str:
        return _strip_required(value, upper=True)


class CreateInvoiceRequest(SchemaBase):
    org_id: int = Field(ge=1)
    direction: InvoiceDirection
    party_code: str = Field(min_length=1, max_length=80)
    party_name: str = Field(min_length=1, max_length=150)
    invoice_date: date
    due_date: date
    tax_rate: Decimal = Field(default=Decimal('0.13'), ge=0, le=1, max_digits=10, decimal_places=6)
    statement_id: int | None = Field(default=None, ge=1)
    invoice_no: str | None = Field(default=None, max_length=100)
    lines: list[CreateInvoiceLineInput] = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('party_code', mode='before')
    @classmethod
    def norm_code(cls, value: str) -> str:
        return _strip_required(value, upper=True)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class RecordPaymentAllocationInput(SchemaBase):
    invoice_id: int = Field(ge=1)
    allocated_amount: Decimal = Field(gt=0, max_digits=18, decimal_places=6)


class RecordPaymentRequest(SchemaBase):
    org_id: int = Field(ge=1)
    direction: PaymentDirection
    party_code: str = Field(min_length=1, max_length=80)
    party_name: str = Field(min_length=1, max_length=150)
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    bank_ref: str | None = Field(default=None, max_length=120)
    allocations: list[RecordPaymentAllocationInput] = Field(default_factory=list)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('party_code', mode='before')
    @classmethod
    def norm_code(cls, value: str) -> str:
        return _strip_required(value, upper=True)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class AllocatePaymentRequest(SchemaBase):
    payment_id: int = Field(ge=1)
    invoice_id: int = Field(ge=1)
    allocated_amount: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    allocation_date: date | None = None
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('idempotency_key', mode='before')
    @classmethod
    def norm_key(cls, value: str) -> str:
        return _strip_required(value, min_len=8)


class ReconLineDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    statement_id: int
    line_type: str
    material_code: str
    material_name: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    ledger_id: int | None
    remark: str | None


class ReconStatementDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    statement_no: str
    org_id: int
    period_id: int
    party_type: str
    party_code: str
    party_name: str
    period_start: date
    period_end: date
    subtotal_amount: Decimal
    adjustment_amount: Decimal
    total_amount: Decimal
    status: str
    confirmed_at: datetime | None
    confirmed_by: int | None
    remark: str | None
    lines: list[ReconLineDetail] = Field(default_factory=list)


class InvoiceLineDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    invoice_id: int
    line_no: int
    material_code: str
    material_name: str
    quantity: Decimal
    reference_unit_price: Decimal
    invoice_unit_price: Decimal
    net_amount: Decimal
    tax_amount: Decimal
    source_ledger_id: int | None
    price_variance: Decimal
    qty_variance: Decimal


class PartnerInvoiceDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    invoice_no: str
    org_id: int
    period_id: int
    direction: str
    party_code: str
    party_name: str
    invoice_date: date
    due_date: date
    net_amount: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    gross_amount: Decimal
    settled_amount: Decimal
    remaining_amount: Decimal
    three_way_status: str
    price_variance_amount: Decimal
    voucher_no: str | None
    statement_id: int | None
    status: str
    lines: list[InvoiceLineDetail] = Field(default_factory=list)


class PaymentSettlementDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    payment_no: str
    org_id: int
    period_id: int
    direction: str
    party_code: str
    party_name: str
    payment_date: date
    amount: Decimal
    allocated_amount: Decimal
    unallocated_amount: Decimal
    bank_ref: str | None
    voucher_no: str | None
    status: str


class SettlementAllocationDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    org_id: int
    period_id: int
    payment_id: int
    invoice_id: int
    allocated_amount: Decimal
    status: str
    allocated_at: datetime | None


class AgingBucketRow(SchemaBase):
    party_code: str
    party_name: str
    not_due: Decimal
    days_1_30: Decimal
    days_31_60: Decimal
    days_61_90: Decimal
    over_90: Decimal
    total_remaining: Decimal


class AgingReport(SchemaBase):
    org_id: int
    direction: str
    as_of_date: date
    total_remaining: Decimal
    rows: list[AgingBucketRow]


class StockInterimRow(SchemaBase):
    ledger_id: int
    doc_no: str
    business_date: date
    material_code: str
    material_name: str
    receipt_qty: Decimal
    invoiced_qty: Decimal
    open_qty: Decimal
    unit_cost: Decimal
    open_provisional_amount: Decimal


class StockInterimReport(SchemaBase):
    org_id: int
    total_open_amount: Decimal
    items: list[StockInterimRow]
