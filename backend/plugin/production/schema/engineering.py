from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from backend.common.schema import SchemaBase
from backend.plugin.bom.schema.bom import CODE_PATTERN as BOM_CODE_PATTERN, normalize_code, normalize_datetime
from backend.plugin.routing.schema.routing import CODE_PATTERN as ROUTING_CODE_PATTERN, VERSION_PATTERN

EcoStatus = Literal['DRAFT', 'SUBMITTED', 'APPROVED', 'APPLIED', 'CANCELLED']


class EcoPolicyInput(SchemaBase):
    required: bool


class EcoPolicy(EcoPolicyInput):
    material_id: int


class CreateEco(SchemaBase):
    source_bom_id: int = Field(ge=1)
    source_routing_id: int = Field(ge=1)
    new_bom_code: str = Field(min_length=1, max_length=80, pattern=BOM_CODE_PATTERN)
    new_bom_version: str = Field(min_length=1, max_length=30, pattern=BOM_CODE_PATTERN)
    new_routing_code: str = Field(min_length=1, max_length=80, pattern=ROUTING_CODE_PATTERN)
    new_routing_version: str = Field(min_length=1, max_length=30, pattern=VERSION_PATTERN)
    effective_at: datetime
    reason: str = Field(min_length=3, max_length=1000)
    idempotency_key: str = Field(min_length=8, max_length=180)

    @field_validator('new_bom_code', 'new_bom_version', 'new_routing_code', 'new_routing_version', mode='before')
    @classmethod
    def codes(cls, value):
        return normalize_code(value)

    @field_validator('effective_at')
    @classmethod
    def dates(cls, value):
        return normalize_datetime(value)

    @field_validator('reason')
    @classmethod
    def trim_reason(cls, value):
        if len(value.strip()) < 3:
            raise ValueError('Reason needs at least 3 non-whitespace characters')
        return value.strip()


class EcoActionInput(SchemaBase):
    expected_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=180)
    reason: str = Field(min_length=3, max_length=1000)

    @field_validator('reason')
    @classmethod
    def trim_reason(cls, value):
        return CreateEco.trim_reason(value)


class ConfirmEcoImpact(SchemaBase):
    decision: Literal['KEEP_OLD', 'REPLAN_ACK']
    idempotency_key: str = Field(min_length=8, max_length=180)
    reason: str = Field(min_length=3, max_length=1000)

    @field_validator('reason')
    @classmethod
    def trim_reason(cls, value):
        return CreateEco.trim_reason(value)


class EcoHeader(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    change_no: str
    product_material_id: int
    source_bom_id: int
    source_routing_id: int
    target_bom_id: int
    target_routing_id: int
    reason: str
    effective_at: datetime
    status: EcoStatus
    version: int
    created_by: int
    submitted_by: int | None
    approved_by: int | None
    applied_at: datetime | None
    created_time: datetime


class EcoActionDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    action: str
    operated_by: int
    created_time: datetime
    payload: dict


class EcoDetail(EcoHeader):
    snapshot: dict | None
    snapshot_hash: str | None
    differences: list[dict] = Field(default_factory=list)
    actions: list[EcoActionDetail] = Field(default_factory=list)


class EcoPage(SchemaBase):
    items: list[EcoHeader]
    total: int
    page: int
    size: int


class EcoImpactDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    change_id: int
    entity_type: str
    entity_id: int
    snapshot: dict
    decision: str
    reason: str | None
    confirmed_by: int | None
    confirmed_at: datetime | None


class EcoImpactPage(SchemaBase):
    items: list[EcoImpactDetail]
    total: int
    pending: int
    page: int
    size: int


class EcoPreviewPage(SchemaBase):
    items: list[dict]
    total: int
    page: int
    size: int
