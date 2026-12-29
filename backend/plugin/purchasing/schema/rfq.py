"""Pydantic schemas for ERP purchasing RFQ, quotations, comparison matrix, awards, and PO conversion."""

from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase
from backend.plugin.purchasing.enums import (
    RfqAwardStatus,
    RfqSourceType,
    RfqStatus,
    SupplierQuotationStatus,
)


class CreateRfqLineInput(SchemaBase):
    material_id: int = Field(ge=1)
    requested_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    target_delivery_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=500)


class CreateRfqInput(SchemaBase):
    rfq_no: str | None = Field(default=None, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    base_currency: str = Field(default='CNY', min_length=3, max_length=10)
    source_type: RfqSourceType = RfqSourceType.MANUAL
    source_ref_no: str | None = Field(default=None, max_length=100)
    deadline_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=1000)
    lines: list[CreateRfqLineInput] = Field(min_length=1, max_length=500)


class CreateQuotationLineInput(SchemaBase):
    rfq_line_id: int = Field(ge=1)
    quote_unit_id: int | None = Field(default=None, ge=1)
    unit_conversion_factor: Decimal = Field(default=Decimal('1'), gt=0, max_digits=18, decimal_places=6)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    tax_rate: Decimal = Field(default=Decimal('0.13'), ge=0, lt=1, max_digits=8, decimal_places=6)
    moq: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    lead_time_days: int = Field(default=7, ge=0, le=3650)
    remark: str | None = Field(default=None, max_length=500)


class CreateQuotationInput(SchemaBase):
    supplier_id: int = Field(ge=1)
    currency: str = Field(default='CNY', min_length=3, max_length=10)
    exchange_rate: Decimal = Field(default=Decimal('1'), gt=0, max_digits=18, decimal_places=6)
    valid_from: datetime | None = None
    valid_until: datetime
    payment_terms: str | None = Field(default=None, max_length=200)
    remark: str | None = Field(default=None, max_length=1000)
    lines: list[CreateQuotationLineInput] = Field(min_length=1, max_length=500)


class CreateRfqAwardInput(SchemaBase):
    rfq_line_id: int = Field(ge=1)
    quotation_line_id: int = Field(ge=1)
    awarded_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    selection_reason: str = Field(min_length=2, max_length=1000)


class ConvertAwardToPoInput(SchemaBase):
    convert_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    requested_delivery_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=500)


class RfqLineDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rfq_id: int
    line_no: int
    material_id: int
    unit_id: int
    requested_quantity: Decimal
    awarded_quantity: Decimal
    converted_quantity: Decimal
    material_code_snapshot: str
    material_name_snapshot: str
    unit_code_snapshot: str
    unit_name_snapshot: str
    target_delivery_at: datetime | None = None
    remark: str | None = None


class SupplierQuotationLineDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    quotation_id: int
    rfq_line_id: int
    material_id: int
    quote_unit_id: int
    quote_unit_code_snapshot: str
    unit_conversion_factor: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    normalized_unit_price: Decimal
    normalized_excl_tax_price: Decimal
    moq: Decimal | None = None
    lead_time_days: int
    remark: str | None = None


class SupplierQuotationDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    quote_no: str
    rfq_id: int
    supplier_id: int
    version_no: int
    supplier_code_snapshot: str
    supplier_name_snapshot: str
    currency: str
    exchange_rate: Decimal
    valid_from: datetime | None = None
    valid_until: datetime
    payment_terms: str | None = None
    status: SupplierQuotationStatus
    submitted_at: datetime | None = None
    remark: str | None = None
    lines: list[SupplierQuotationLineDetail] = Field(default_factory=list)


class RfqPoConversionDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    award_id: int
    purchase_order_id: int
    purchase_order_no: str
    purchase_order_line_id: int
    converted_quantity: Decimal
    unit_price_snapshot: Decimal
    currency_snapshot: str
    converted_by: int | None = None
    converted_at: datetime | None = None


class RfqAwardDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    award_no: str
    rfq_id: int
    rfq_line_id: int
    quotation_id: int
    quotation_line_id: int
    supplier_id: int
    supplier_code_snapshot: str
    supplier_name_snapshot: str
    material_id: int
    awarded_quantity: Decimal
    converted_quantity: Decimal
    currency_snapshot: str
    exchange_rate_snapshot: Decimal
    unit_conversion_factor_snapshot: Decimal
    unit_price_snapshot: Decimal
    tax_rate_snapshot: Decimal
    normalized_unit_price_snapshot: Decimal
    lead_time_days_snapshot: int
    sqm_score_snapshot: Decimal | None = None
    otif_rate_snapshot: Decimal | None = None
    avl_status_snapshot: str
    selection_reason: str
    status: RfqAwardStatus
    awarded_by: int | None = None
    awarded_at: datetime | None = None
    last_po_id: int | None = None
    last_po_no: str | None = None
    conversions: list[RfqPoConversionDetail] = Field(default_factory=list)


class RfqDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rfq_no: str
    title: str
    base_currency: str
    status: RfqStatus
    source_type: RfqSourceType
    source_ref_no: str | None = None
    deadline_at: datetime | None = None
    remark: str | None = None
    created_time: datetime
    updated_time: datetime | None = None
    lines: list[RfqLineDetail] = Field(default_factory=list)
    quotations: list[SupplierQuotationDetail] = Field(default_factory=list)
    awards: list[RfqAwardDetail] = Field(default_factory=list)


class RfqComparisonOfferRow(SchemaBase):
    quotation_id: int
    quotation_line_id: int
    quote_no: str
    version_no: int
    supplier_id: int
    supplier_code: str
    supplier_name: str
    currency: str
    exchange_rate: Decimal
    quote_unit_code: str
    unit_conversion_factor: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    normalized_unit_price: Decimal
    normalized_excl_tax_price: Decimal
    moq: Decimal | None = None
    lead_time_days: int
    valid_until: datetime
    is_expired: bool
    sqm_score: Decimal | None = None
    sqm_grade: str | None = None
    otif_rate: Decimal | None = None
    avl_status: str
    purchasable: bool
    eligible_for_award: bool
    ineligible_reasons: list[str] = Field(default_factory=list)
    rank: int | None = None


class RfqLineComparisonRow(SchemaBase):
    rfq_line_id: int
    line_no: int
    material_id: int
    material_code: str
    material_name: str
    unit_code: str
    requested_quantity: Decimal
    awarded_quantity: Decimal
    converted_quantity: Decimal
    offers: list[RfqComparisonOfferRow] = Field(default_factory=list)


class RfqComparisonMatrix(SchemaBase):
    rfq_id: int
    rfq_no: str
    title: str
    base_currency: str
    status: RfqStatus
    lines: list[RfqLineComparisonRow] = Field(default_factory=list)
