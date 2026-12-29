from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field
from backend.common.schema import SchemaBase


class HuPolicyInput(SchemaBase):
    required: bool


class HuPolicyDetail(HuPolicyInput):
    material_id: int


class CreateHuPick(SchemaBase):
    sales_order_id: int = Field(ge=1)
    sales_order_line_id: int = Field(ge=1)
    hu_codes: list[str] = Field(min_length=1, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=180)


class ScanHuPick(SchemaBase):
    hu_code: str = Field(min_length=1, max_length=120)


class PostHuPick(SchemaBase):
    idempotency_key: str = Field(min_length=8, max_length=180)


class CancelHuPick(SchemaBase):
    reason: str = Field(min_length=3, max_length=500)


class HuPickLineDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    hu_id: int
    hu_code: str
    quantity: Decimal
    warehouse_id: int
    location_id: int
    lot_id: int | None
    verified_at: datetime | None
    shipment_line_id: int | None
    pallet_id: int | None = None
    pallet_code: str | None = None


class HuPickDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    pick_no: str
    sales_order_id: int
    sales_order_line_id: int
    status: str
    shipment_id: int | None
    cancel_reason: str | None
    created_time: datetime
    source_codes: list[str] | None = None
    lines: list[HuPickLineDetail] = Field(default_factory=list)


class HuPickPage(SchemaBase):
    items: list[HuPickDetail]
    total: int
    page: int
    size: int


class HuDeliveryTrace(SchemaBase):
    hu_code: str
    hu_status: str
    items: list[dict]
