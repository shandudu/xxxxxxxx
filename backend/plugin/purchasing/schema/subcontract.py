from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field, field_validator

from backend.common.schema import SchemaBase
from backend.plugin.purchasing.enums import SubcontractOrderStatus, SubcontractReturnScrapType


class SubcontractReqInput(SchemaBase):
    material_id: int = Field(ge=1)
    required_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)


class CreateSubcontractOrder(SchemaBase):
    order_no: str | None = Field(default=None, max_length=100)
    supplier_id: int = Field(ge=1)
    product_material_id: int = Field(ge=1)
    process_name: str = Field(min_length=1, max_length=150)
    planned_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    processing_unit_fee: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    currency: str = Field(default='CNY', max_length=10)
    requested_delivery_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=1000)
    materials: list[SubcontractReqInput] = Field(min_length=1, max_length=200)

    @field_validator('process_name')
    @classmethod
    def _strip_proc(cls, value: str) -> str:
        s = value.strip()
        if not s:
            raise ValueError('PROCESS_NAME_REQUIRED')
        return s


class SubcontractIssueInput(SchemaBase):
    req_id: int = Field(ge=1)
    warehouse_id: int = Field(ge=1)
    location_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    lot_id: int | None = Field(default=None, ge=1)
    remark: str | None = Field(default=None, max_length=500)


class SubcontractConsumptionInput(SchemaBase):
    req_id: int = Field(ge=1)
    consumed_quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=6)


class SubcontractReceiveInput(SchemaBase):
    warehouse_id: int = Field(ge=1)
    location_id: int = Field(ge=1)
    good_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    scrap_quantity: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    lot_id: int | None = Field(default=None, ge=1)
    lot_no: str | None = Field(default=None, max_length=100)
    consumptions: list[SubcontractConsumptionInput] = Field(default_factory=list)
    remark: str | None = Field(default=None, max_length=500)


class SubcontractReturnInput(SchemaBase):
    req_id: int = Field(ge=1)
    warehouse_id: int = Field(ge=1)
    location_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    lot_id: int | None = Field(default=None, ge=1)
    reason: str | None = Field(default=None, max_length=500)


class SubcontractScrapInput(SchemaBase):
    req_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    reason: str = Field(min_length=3, max_length=500)
    lot_id: int | None = Field(default=None, ge=1)

    @field_validator('reason')
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        s = value.strip()
        if len(s) < 3:
            raise ValueError('REASON_TOO_SHORT')
        return s


class SubcontractReqDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    subcontract_order_id: int
    line_no: int
    material_id: int
    unit_id: int
    material_code_snapshot: str
    material_name_snapshot: str
    required_quantity: Decimal
    issued_quantity: Decimal
    consumed_quantity: Decimal
    returned_quantity: Decimal
    scrap_quantity: Decimal
    vendor_held_quantity: Decimal = Decimal('0')


class SubcontractIssueDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    issue_no: str
    subcontract_order_id: int
    req_id: int
    material_id: int
    warehouse_id: int
    location_id: int
    quantity: Decimal
    stock_transaction_id: int
    lot_id: int | None
    lot_no_snapshot: str | None
    remark: str | None
    created_time: datetime


class SubcontractReceiptDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    receipt_no: str
    subcontract_order_id: int
    warehouse_id: int
    location_id: int
    good_quantity: Decimal
    scrap_quantity: Decimal
    processing_fee_amount: Decimal
    stock_transaction_id: int
    lot_id: int | None
    lot_no_snapshot: str | None
    remark: str | None
    created_time: datetime


class SubcontractReturnScrapDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doc_no: str
    subcontract_order_id: int
    req_id: int
    action_type: str
    quantity: Decimal
    reason: str | None
    warehouse_id: int | None
    location_id: int | None
    lot_id: int | None
    lot_no_snapshot: str | None
    stock_transaction_id: int | None
    created_time: datetime


class SubcontractOrderDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_no: str
    supplier_id: int
    supplier_code_snapshot: str
    supplier_name_snapshot: str
    product_material_id: int
    product_code_snapshot: str
    product_name_snapshot: str
    unit_id: int
    process_name: str
    planned_quantity: Decimal
    received_quantity: Decimal
    scrap_output_quantity: Decimal
    processing_unit_fee: Decimal
    total_processing_fee: Decimal
    currency: str
    status: str
    requested_delivery_at: datetime | None
    closed_at: datetime | None
    remark: str | None
    created_time: datetime
    requirements: list[SubcontractReqDetail] = Field(default_factory=list)
    issues: list[SubcontractIssueDetail] = Field(default_factory=list)
    receipts: list[SubcontractReceiptDetail] = Field(default_factory=list)
    return_scraps: list[SubcontractReturnScrapDetail] = Field(default_factory=list)


class VendorHeldStockRow(SchemaBase):
    subcontract_order_id: int
    order_no: str
    supplier_id: int
    supplier_code: str
    supplier_name: str
    material_code: str
    material_name: str
    issued_quantity: Decimal
    consumed_quantity: Decimal
    returned_quantity: Decimal
    scrap_quantity: Decimal
    vendor_held_quantity: Decimal


__all__ = [
    'CreateSubcontractOrder',
    'SubcontractConsumptionInput',
    'SubcontractIssueDetail',
    'SubcontractIssueInput',
    'SubcontractOrderDetail',
    'SubcontractOrderStatus',
    'SubcontractReceiptDetail',
    'SubcontractReceiveInput',
    'SubcontractReqDetail',
    'SubcontractReqInput',
    'SubcontractReturnInput',
    'SubcontractReturnScrapDetail',
    'SubcontractReturnScrapType',
    'SubcontractScrapInput',
    'VendorHeldStockRow',
]
