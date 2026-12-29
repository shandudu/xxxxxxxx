"""Pydantic schemas for IoT device/scale ingestion, replay, and device-vs-manual OEE reconciliation."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase


class CreateIotEndpointInput(SchemaBase):
    endpoint_code: str | None = Field(default=None, max_length=100)
    endpoint_name: str = Field(min_length=1, max_length=200)
    equipment_id: int = Field(ge=1)
    device_type: Literal['PLC_COUNTER', 'ELECTRONIC_SCALE', 'LINE_STATUS', 'GENERIC_SENSOR'] = 'PLC_COUNTER'
    protocol: Literal['HTTP_WEBHOOK', 'MQTT_BRIDGE'] = 'HTTP_WEBHOOK'
    counter_mode: Literal['CUMULATIVE', 'DELTA', 'SNAPSHOT'] = 'DELTA'
    scale_factor: Decimal = Field(default=Decimal('1'), gt=0, max_digits=18, decimal_places=6)
    field_mapping: dict[str, Any] | None = None
    remark: str | None = Field(default=None, max_length=1000)


class IngestIotEventInput(SchemaBase):
    endpoint_id: int = Field(ge=1)
    source_event_id: str = Field(min_length=1, max_length=150)
    event_type: Literal['COUNT', 'WEIGHT', 'RUN_START', 'RUN_STOP', 'DOWNTIME', 'COUNTER_RESET', 'HEARTBEAT'] | None = None
    device_time: datetime
    raw_payload: dict[str, Any]
    work_order_id: int | None = Field(default=None, ge=1)


class CreateOeeReconciliationInput(SchemaBase):
    equipment_id: int = Field(ge=1)
    work_order_id: int = Field(ge=1)
    period_start: datetime
    period_end: datetime


class ConfirmOeeReconciliationInput(SchemaBase):
    reconciliation_reason: str | None = Field(default=None, max_length=1000)


class IotEndpointDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    endpoint_code: str
    endpoint_name: str
    equipment_id: int
    device_type: str
    protocol: str
    counter_mode: str
    scale_factor: Decimal
    field_mapping: dict[str, Any] | None = None
    status: str
    remark: str | None = None
    created_time: datetime


class IotRawEventDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    endpoint_id: int
    equipment_id: int
    source_event_id: str
    event_type: str
    device_time: datetime
    received_time: datetime
    raw_payload: dict[str, Any]
    mapped_value: Decimal
    delta_value: Decimal
    unit: str
    work_order_id: int | None = None
    out_of_order: bool
    late_arrival: bool
    counter_reset_detected: bool
    replay_count: int
    status: str
    error_message: str | None = None
    duplicate_ignored: bool = False


class IotOeeReconciliationDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reconcile_no: str
    equipment_id: int
    work_order_id: int
    period_start: datetime
    period_end: datetime
    device_raw_count: Decimal
    device_weight_total: Decimal
    device_downtime_minutes: Decimal
    counter_reset_count: int
    out_of_order_count: int
    late_arrival_count: int
    manual_good_quantity: Decimal
    manual_scrap_quantity: Decimal
    variance_quantity: Decimal
    status: str
    reconciliation_reason: str | None = None
    reconciled_by: int | None = None
    reconciled_at: datetime | None = None
    created_time: datetime
