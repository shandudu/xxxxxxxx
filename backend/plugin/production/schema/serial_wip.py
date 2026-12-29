from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase
from backend.plugin.production.enums import (
    KeypartBindingStatus,
    KeypartUnbindDisposition,
    WipPassAction,
    WipSerialStatus,
)


class RegisterWipSerialsInput(SchemaBase):
    work_order_id: int = Field(ge=1)
    serial_nos: list[str] = Field(min_length=1, max_length=500)
    lot_id: int | None = Field(default=None, ge=1)
    remark: str | None = Field(default=None, max_length=2000)


class PassWipStationInput(SchemaBase):
    serial_no: str = Field(min_length=1, max_length=120)
    work_order_operation_id: int = Field(ge=1)
    result: Literal['OK', 'NG'] = 'OK'
    workstation_id: int | None = Field(default=None, ge=1)
    equipment_id: int | None = Field(default=None, ge=1)
    process_params: dict | None = None
    defect_code: str | None = Field(default=None, max_length=60)
    enforce_keypart_check: bool = True
    enforce_esop_gate: bool = True
    idempotency_key: str | None = Field(default=None, max_length=180)
    remark: str | None = Field(default=None, max_length=2000)


class BindKeypartInput(SchemaBase):
    parent_serial_no: str = Field(min_length=1, max_length=120)
    work_order_operation_id: int = Field(ge=1)
    requirement_id: int = Field(ge=1)
    component_material_id: int = Field(ge=1)
    quantity: Decimal = Field(default=Decimal('1'), gt=0, max_digits=18, decimal_places=6)
    component_serial_no: str | None = Field(default=None, max_length=120)
    component_lot_id: int | None = Field(default=None, ge=1)
    component_lot_no: str | None = Field(default=None, max_length=100)
    feeding_id: int | None = Field(default=None, ge=1)
    substitute_approval_id: int | None = Field(default=None, ge=1)


class UnbindKeypartInput(SchemaBase):
    reason: str = Field(min_length=3, max_length=500)
    disposition: KeypartUnbindDisposition = KeypartUnbindDisposition.RELEASE_ACTIVE


class ReworkReturnInput(SchemaBase):
    serial_no: str = Field(min_length=1, max_length=120)
    target_operation_id: int = Field(ge=1)
    defect_code: str | None = Field(default=None, max_length=60)
    remark: str | None = Field(default=None, max_length=2000)


class WipSerialUnitDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    serial_id: int
    serial_no: str
    work_order_id: int
    product_material_id: int
    lot_id: int | None
    current_operation_id: int | None
    current_sequence_no: int | None
    next_operation_id: int | None
    wip_status: WipSerialStatus
    rework_count: int
    last_passed_at: datetime | None
    completed_at: datetime | None
    remark: str | None
    work_order_no: str = ''
    product_code: str = ''
    current_operation_code: str | None = None
    next_operation_code: str | None = None


class WipSerialPassLogDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    pass_no: str
    wip_serial_id: int
    serial_no: str
    work_order_id: int
    work_order_operation_id: int
    sequence_no: int
    workstation_id: int | None
    equipment_id: int | None
    action: WipPassAction
    result: str
    process_params_json: dict | None
    defect_code: str | None
    idempotency_key: str
    operator_id: int | None
    occurred_at: datetime
    remark: str | None
    operation_code: str = ''


class WipKeypartBindingDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    binding_no: str
    wip_serial_id: int
    parent_serial_no: str
    work_order_id: int
    work_order_operation_id: int
    requirement_id: int
    component_material_id: int
    component_serial_id: int | None
    component_serial_no: str | None
    component_lot_id: int | None
    component_lot_no: str | None
    feeding_id: int | None
    substitute_approval_id: int | None
    quantity: Decimal
    status: KeypartBindingStatus
    trace_relation_id: int | None
    bound_by: int | None
    bound_at: datetime
    unbound_by: int | None
    unbound_at: datetime | None
    unbound_reason: str | None
    component_material_code: str = ''
    component_material_name: str = ''


class SerialGenealogyDetail(SchemaBase):
    unit: WipSerialUnitDetail
    pass_logs: list[WipSerialPassLogDetail] = Field(default_factory=list)
    active_keyparts: list[WipKeypartBindingDetail] = Field(default_factory=list)
    replaced_keyparts: list[WipKeypartBindingDetail] = Field(default_factory=list)
    packed_hu_codes: list[str] = Field(default_factory=list)
