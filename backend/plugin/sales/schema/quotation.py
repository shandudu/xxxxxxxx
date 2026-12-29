"""Pydantic schemas for customer manufacturing quotations, quantity tiers, SO conversion, and margin lookback."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase


class QuotationTierInput(SchemaBase):
    min_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    max_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    discount_rate: Decimal = Field(default=Decimal('0'), ge=0, lt=1, max_digits=8, decimal_places=6)
    quoted_unit_price: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    lead_time_days: int = Field(default=14, ge=0, le=3650)


class CreateManufacturingQuotationInput(SchemaBase):
    quote_group_code: str | None = Field(default=None, max_length=100)
    customer_id: int = Field(ge=1)
    product_material_id: int = Field(ge=1)
    currency: str = Field(default='CNY', min_length=3, max_length=10)
    valid_until: datetime
    bom_id: int | None = Field(default=None, ge=1)
    routing_id: int | None = Field(default=None, ge=1)
    material_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    labor_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    overhead_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    subcontract_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    tooling_amortized_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    target_margin_rate: Decimal = Field(default=Decimal('0.25'), ge=0, lt=Decimal('0.99'), max_digits=8, decimal_places=6)
    tiers: list[QuotationTierInput] = Field(min_length=1, max_length=20)
    remark: str | None = Field(default=None, max_length=1000)


class ApproveQuotationInput(SchemaBase):
    approved: bool = True
    notes: str | None = Field(default=None, max_length=1000)


class ConvertQuotationToSoInput(SchemaBase):
    order_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    requested_delivery_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=500)


class QuotationTierDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tier_no: int
    min_quantity: Decimal
    max_quantity: Decimal | None = None
    discount_rate: Decimal
    quoted_unit_price: Decimal
    estimated_unit_cost: Decimal
    estimated_margin_rate: Decimal
    lead_time_days: int


class ManufacturingQuotationDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    quote_no: str
    quote_group_code: str
    version_no: int
    customer_id: int
    customer_code_snapshot: str
    customer_name_snapshot: str
    product_material_id: int
    product_code_snapshot: str
    product_name_snapshot: str
    currency: str
    valid_until: datetime
    bom_id: int | None = None
    bom_version_snapshot: str | None = None
    routing_id: int | None = None
    routing_version_snapshot: str | None = None
    material_unit_cost: Decimal
    labor_unit_cost: Decimal
    overhead_unit_cost: Decimal
    subcontract_unit_cost: Decimal
    tooling_amortized_unit_cost: Decimal
    estimated_total_unit_cost: Decimal
    target_margin_rate: Decimal
    bom_routing_snapshot: dict[str, Any] | None = None
    status: str
    submitted_by: int | None = None
    approved_by: int | None = None
    approval_notes: str | None = None
    sales_order_id: int | None = None
    sales_order_no: str | None = None
    converted_quantity: Decimal | None = None
    converted_unit_price: Decimal | None = None
    converted_estimated_unit_cost: Decimal | None = None
    remark: str | None = None
    created_time: datetime
    tiers: list[QuotationTierDetail] = Field(default_factory=list)


class QuotationMarginLookbackReport(SchemaBase):
    quotation_id: int
    quote_no: str
    sales_order_id: int | None = None
    sales_order_no: str | None = None
    quantity: Decimal
    quoted_unit_price: Decimal
    estimated_revenue: Decimal
    estimated_unit_cost: Decimal
    estimated_total_cost: Decimal
    estimated_gross_profit: Decimal
    estimated_margin_rate: Decimal
    actual_cost_source: str
    actual_unit_cost: Decimal | None = None
    actual_total_cost: Decimal | None = None
    actual_gross_profit: Decimal | None = None
    actual_margin_rate: Decimal | None = None
    cost_variance: Decimal | None = None
    margin_rate_variance_pct: Decimal | None = None
