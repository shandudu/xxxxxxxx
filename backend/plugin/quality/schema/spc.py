"""Pydantic schemas for IPQC control plans, subgroup sampling, SPC charts/capability, and alerts."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase


class CreateSpcControlPlanInput(SchemaBase):
    plan_code: str | None = Field(default=None, max_length=100)
    plan_name: str = Field(min_length=1, max_length=200)
    material_id: int = Field(ge=1)
    characteristic_name: str = Field(min_length=1, max_length=150)
    unit: str = Field(default='mm', max_length=30)
    chart_type: Literal['XBAR_R', 'I_MR'] = 'XBAR_R'
    subgroup_size: int = Field(default=5, ge=1, le=10)
    sampling_interval_minutes: int = Field(default=60, ge=1, le=10080)
    min_subgroups_for_capability: int = Field(default=25, ge=3, le=500)
    operation_id: int | None = Field(default=None, ge=1)
    equipment_id: int | None = Field(default=None, ge=1)
    usl: Decimal | None = None
    lsl: Decimal | None = None
    target_value: Decimal | None = None
    auto_trigger_andon: bool = True
    remark: str | None = Field(default=None, max_length=1000)


class RecordSpcSubgroupInput(SchemaBase):
    readings: list[Decimal] = Field(min_length=1, max_length=10)
    sampled_at: datetime | None = None
    work_order_id: int | None = Field(default=None, ge=1)
    equipment_id: int | None = Field(default=None, ge=1)
    remark: str | None = Field(default=None, max_length=500)


class ResolveSpcAlertInput(SchemaBase):
    disposition_notes: str = Field(min_length=2, max_length=1000)
    ncr_id: int | None = Field(default=None, ge=1)


class SpcControlPlanDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_code: str
    plan_name: str
    material_id: int
    characteristic_name: str
    unit: str
    chart_type: str
    subgroup_size: int
    sampling_interval_minutes: int
    min_subgroups_for_capability: int
    operation_id: int | None = None
    equipment_id: int | None = None
    usl: Decimal | None = None
    lsl: Decimal | None = None
    target_value: Decimal | None = None
    ucl_x: Decimal | None = None
    cl_x: Decimal | None = None
    lcl_x: Decimal | None = None
    ucl_r: Decimal | None = None
    cl_r: Decimal | None = None
    lcl_r: Decimal | None = None
    sigma_within: Decimal | None = None
    sigma_overall: Decimal | None = None
    limits_locked: bool
    auto_trigger_andon: bool
    status: str
    remark: str | None = None
    created_time: datetime


class SpcSampleReadingDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sample_index: int
    measured_value: Decimal
    out_of_spec: bool


class SpcSubgroupDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    control_plan_id: int
    subgroup_no: int
    sampled_at: datetime
    sample_size: int
    x_bar: Decimal
    r_value: Decimal
    std_dev: Decimal
    work_order_id: int | None = None
    equipment_id: int | None = None
    spec_violation: bool
    ooc_status: str
    violated_rules: str | None = None
    inspector_id: int | None = None
    remark: str | None = None
    readings: list[SpcSampleReadingDetail] = Field(default_factory=list)


class SpcAlertDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    alert_no: str
    control_plan_id: int
    subgroup_id: int
    rule_code: str
    severity: str
    status: str
    andon_event_id: int | None = None
    ncr_id: int | None = None
    disposition_notes: str | None = None
    resolved_by: int | None = None
    resolved_at: datetime | None = None
    created_time: datetime


class SpcAnalysisReport(SchemaBase):
    plan: SpcControlPlanDetail
    subgroup_count: int
    total_sample_count: int
    capability_status: Literal['INSUFFICIENT_SAMPLES', 'NO_SPEC_LIMITS', 'ZERO_VARIATION', 'SUFFICIENT']
    message: str
    x_double_bar: Decimal | None = None
    r_bar: Decimal | None = None
    ucl_x: Decimal | None = None
    cl_x: Decimal | None = None
    lcl_x: Decimal | None = None
    ucl_r: Decimal | None = None
    cl_r: Decimal | None = None
    lcl_r: Decimal | None = None
    sigma_within: Decimal | None = None
    sigma_overall: Decimal | None = None
    cp: Decimal | None = None
    cpk: Decimal | None = None
    pp: Decimal | None = None
    ppk: Decimal | None = None
    out_of_control_count: int = 0
    spec_violation_count: int = 0
    subgroups: list[SpcSubgroupDetail] = Field(default_factory=list)
    alerts: list[SpcAlertDetail] = Field(default_factory=list)
