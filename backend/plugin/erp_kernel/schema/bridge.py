from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator

from backend.common.schema import SchemaBase


def _norm_loc_code(value: str) -> str:
    cleaned = (value or '').strip().upper()
    if not cleaned:
        raise ValueError('location code cannot be empty')
    return cleaned


class BridgeReceiptRequest(SchemaBase):
    org_id: int = Field(ge=1)
    receipt_id: int = Field(ge=1)
    business_date: date | None = None
    target_location_code: str = Field(default='WH-RAW', min_length=1, max_length=60)
    default_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)

    @field_validator('target_location_code', mode='before')
    @classmethod
    def norm_target(cls, value: str) -> str:
        return _norm_loc_code(value)


class BridgeShipmentRequest(SchemaBase):
    org_id: int = Field(ge=1)
    shipment_id: int = Field(ge=1)
    business_date: date | None = None
    source_location_code: str = Field(default='WH-FG', min_length=1, max_length=60)
    default_unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)

    @field_validator('source_location_code', mode='before')
    @classmethod
    def norm_source(cls, value: str) -> str:
        return _norm_loc_code(value)


class BridgeProductionReportRequest(SchemaBase):
    org_id: int = Field(ge=1)
    report_id: int = Field(ge=1)
    business_date: date | None = None
    source_location_code: str = Field(default='WH-RAW', min_length=1, max_length=60)
    fg_location_code: str = Field(default='WH-FG', min_length=1, max_length=60)
    include_material_issues: bool = True
    default_raw_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    fg_unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    operation_code: str | None = Field(default=None, max_length=60)
    component_lots: dict[str, str] = Field(default_factory=dict)

    @field_validator('source_location_code', 'fg_location_code', mode='before')
    @classmethod
    def norm_locs(cls, value: str) -> str:
        return _norm_loc_code(value)


class BridgeOpeningBalanceRequest(SchemaBase):
    org_id: int = Field(ge=1)
    default_unit_cost: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)


class BridgeSyncResult(SchemaBase):
    source_type: str
    source_id: int
    source_no: str
    created_count: int
    reused_count: int
    ledger_ids: list[int] = Field(default_factory=list)
    backflush_backlog_count: int = 0
    message: str = ''
