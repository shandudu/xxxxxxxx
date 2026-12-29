from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase


class GroupPallet(SchemaBase):
    hu_codes: list[str] = Field(min_length=1, max_length=100)
    pallet_code: str | None = Field(default=None, min_length=1, max_length=120)
    idempotency_key: str = Field(min_length=8, max_length=180)


class UngroupPallet(SchemaBase):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=180)


class PalletMember(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    hu_code: str
    quantity: Decimal
    status: str
    version: int


class PalletOperation(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    operation: str
    reason: str | None
    operated_by: int | None
    created_time: datetime
    members: list[dict]


class PalletHeader(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    hu_code: str
    task_id: int
    quantity: Decimal
    status: str
    version: int
    created_time: datetime


class PalletDetail(PalletHeader):
    members: list[PalletMember] = Field(default_factory=list)
    history: list[PalletOperation] = Field(default_factory=list)


class PalletPage(SchemaBase):
    items: list[PalletHeader]
    total: int
    page: int
    size: int
