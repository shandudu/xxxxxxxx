"""Pydantic schemas for directional substitute material rules, MRP shortage relief, work-order freeze, and traceability."""

from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase
from backend.plugin.bom.enums import (
    CustomerRestrictionMode,
    SubstituteRuleStatus,
    WorkOrderSubstituteStatus,
)


class CreateSubstituteRuleInput(SchemaBase):
    rule_code: str | None = Field(default=None, max_length=100)
    original_material_id: int = Field(ge=1)
    substitute_material_id: int = Field(ge=1)
    conversion_ratio: Decimal = Field(default=Decimal('1'), gt=0, max_digits=18, decimal_places=6)
    priority: int = Field(default=10, ge=1, le=9999)
    product_material_id: int | None = Field(default=None, ge=1)
    operation_id: int | None = Field(default=None, ge=1)
    customer_id: int | None = Field(default=None, ge=1)
    customer_restriction_mode: CustomerRestrictionMode = CustomerRestrictionMode.ANY
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    remark: str | None = Field(default=None, max_length=1000)


class ApproveSubstituteRuleInput(SchemaBase):
    approved: bool = True
    notes: str | None = Field(default=None, max_length=1000)


class SubstituteRuleDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_code: str
    original_material_id: int
    substitute_material_id: int
    original_code_snapshot: str
    original_name_snapshot: str
    original_unit_id: int
    original_unit_code_snapshot: str
    substitute_code_snapshot: str
    substitute_name_snapshot: str
    substitute_unit_id: int
    substitute_unit_code_snapshot: str
    conversion_ratio: Decimal
    priority: int
    product_material_id: int | None = None
    operation_id: int | None = None
    customer_id: int | None = None
    customer_restriction_mode: CustomerRestrictionMode
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    status: SubstituteRuleStatus
    submitted_by: int | None = None
    submitted_at: datetime | None = None
    approved_by: int | None = None
    approved_at: datetime | None = None
    approval_notes: str | None = None
    remark: str | None = None
    created_time: datetime


class SimulateMrpReliefInput(SchemaBase):
    customer_id: int | None = Field(default=None, ge=1)


class MrpReliefLineDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mrp_run_id: int
    mrp_requirement_id: int
    rule_id: int
    original_material_id: int
    substitute_material_id: int
    original_code_snapshot: str
    substitute_code_snapshot: str
    conversion_ratio_snapshot: Decimal
    shortage_original_quantity: Decimal
    relieved_original_quantity: Decimal
    allocated_substitute_quantity: Decimal
    remaining_shortage_quantity: Decimal


class MrpReliefSummary(SchemaBase):
    mrp_run_id: int
    total_shortage_original: Decimal
    total_relieved_original: Decimal
    total_remaining_shortage: Decimal
    lines: list[MrpReliefLineDetail] = Field(default_factory=list)
    remaining_substitute_pool: dict[str, Decimal] = Field(default_factory=dict)


class FreezeWorkOrderSubstituteInput(SchemaBase):
    requirement_id: int = Field(ge=1)
    rule_id: int = Field(ge=1)
    approved_original_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    customer_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=2, max_length=500)


class WorkOrderSubstituteApprovalDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    approval_no: str
    work_order_id: int
    requirement_id: int
    rule_id: int
    original_material_id: int
    substitute_material_id: int
    original_code_snapshot: str
    original_name_snapshot: str
    substitute_code_snapshot: str
    substitute_name_snapshot: str
    substitute_unit_code_snapshot: str
    conversion_ratio_snapshot: Decimal
    approved_original_quantity: Decimal
    approved_substitute_quantity: Decimal
    issued_substitute_quantity: Decimal
    returned_substitute_quantity: Decimal
    consumed_substitute_quantity: Decimal
    customer_id: int | None = None
    status: WorkOrderSubstituteStatus
    reason: str
    approved_by: int | None = None
    approved_at: datetime | None = None


class SubstituteTraceLotItem(SchemaBase):
    material_id: int
    material_code: str
    lot_id: int | None = None
    lot_no: str | None = None
    issued_quantity: Decimal
    returned_quantity: Decimal
    consumed_quantity: Decimal
    is_substitute: bool
    approval_no: str | None = None
    conversion_ratio: Decimal | None = None


class WorkOrderSubstituteTraceRow(SchemaBase):
    requirement_id: int
    line_no: int
    theoretical_material_id: int
    theoretical_material_code: str
    theoretical_material_name: str
    theoretical_required_quantity: Decimal
    total_issued_equivalent_quantity: Decimal
    total_returned_equivalent_quantity: Decimal
    frozen_approvals: list[WorkOrderSubstituteApprovalDetail] = Field(default_factory=list)
    actual_materials: list[SubstituteTraceLotItem] = Field(default_factory=list)


class WorkOrderOutputLotSummary(SchemaBase):
    report_no: str
    lot_id: int | None = None
    lot_no: str | None = None
    good_quantity: Decimal
    scrap_quantity: Decimal


class WorkOrderSubstituteTraceReport(SchemaBase):
    work_order_id: int
    work_order_no: str
    product_material_id: int
    product_code: str
    product_name: str
    bom_code: str
    bom_version: str
    requirements: list[WorkOrderSubstituteTraceRow] = Field(default_factory=list)
    output_lots: list[WorkOrderOutputLotSummary] = Field(default_factory=list)
