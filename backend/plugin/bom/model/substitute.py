"""Directional substitute material rules, frozen work-order substitute approvals, and MRP relief snapshots."""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key
from backend.plugin.bom.enums import (
    CustomerRestrictionMode,
    SubstituteRuleStatus,
    WorkOrderSubstituteStatus,
)


class MaterialSubstituteRule(Base):
    """Directional approved substitute relationship: original_material -> substitute_material."""

    __tablename__ = 'mes_material_substitute_rule'
    __table_args__ = (
        sa.ForeignKeyConstraint(['original_material_id'], ['mes_material.id'], name='fk_sub_rule_orig_material'),
        sa.ForeignKeyConstraint(['substitute_material_id'], ['mes_material.id'], name='fk_sub_rule_sub_material'),
        sa.ForeignKeyConstraint(['original_unit_id'], ['mes_unit.id'], name='fk_sub_rule_orig_unit'),
        sa.ForeignKeyConstraint(['substitute_unit_id'], ['mes_unit.id'], name='fk_sub_rule_sub_unit'),
        sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_sub_rule_product'),
        sa.ForeignKeyConstraint(['operation_id'], ['mes_operation.id'], name='fk_sub_rule_operation'),
        sa.ForeignKeyConstraint(['customer_id'], ['erp_customer.id'], name='fk_sub_rule_customer'),
        sa.UniqueConstraint('rule_code', 'deleted', name='uk_mes_sub_rule_code_deleted'),
        sa.Index('idx_mes_sub_rule_orig_status', 'original_material_id', 'status'),
        sa.Index('idx_mes_sub_rule_sub_material', 'substitute_material_id'),
        {'comment': 'MES directional substitute material rules and approvals'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    rule_code: Mapped[str] = mapped_column(sa.String(100))
    original_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    substitute_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    original_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    original_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    original_unit_id: Mapped[int] = mapped_column(sa.BigInteger)
    original_unit_code_snapshot: Mapped[str] = mapped_column(sa.String(20))
    substitute_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    substitute_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    substitute_unit_id: Mapped[int] = mapped_column(sa.BigInteger)
    substitute_unit_code_snapshot: Mapped[str] = mapped_column(sa.String(20))
    conversion_ratio: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    priority: Mapped[int] = mapped_column(sa.Integer, default=10, server_default='10')
    product_material_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    operation_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    customer_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    customer_restriction_mode: Mapped[CustomerRestrictionMode] = mapped_column(
        sa.String(20),
        default=CustomerRestrictionMode.ANY,
        server_default=CustomerRestrictionMode.ANY.value,
    )
    effective_from: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    effective_to: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    status: Mapped[SubstituteRuleStatus] = mapped_column(
        sa.String(30),
        default=SubstituteRuleStatus.DRAFT,
        server_default=SubstituteRuleStatus.DRAFT.value,
    )
    submitted_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    submitted_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    approved_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    approved_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    approval_notes: Mapped[str | None] = mapped_column(UniversalText, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    created_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)
    updated_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)


class WorkOrderSubstituteApproval(Base):
    """Frozen substitute plan approved for a specific work order material requirement."""

    __tablename__ = 'mes_work_order_substitute_approval'
    __table_args__ = (
        sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_wo_sub_approval_wo'),
        sa.ForeignKeyConstraint(['requirement_id'], ['mes_work_order_material_requirement.id'], name='fk_wo_sub_approval_req'),
        sa.ForeignKeyConstraint(['rule_id'], ['mes_material_substitute_rule.id'], name='fk_wo_sub_approval_rule'),
        sa.ForeignKeyConstraint(['original_material_id'], ['mes_material.id'], name='fk_wo_sub_approval_orig'),
        sa.ForeignKeyConstraint(['substitute_material_id'], ['mes_material.id'], name='fk_wo_sub_approval_sub'),
        sa.ForeignKeyConstraint(['customer_id'], ['erp_customer.id'], name='fk_wo_sub_approval_customer'),
        sa.UniqueConstraint('approval_no', 'deleted', name='uk_mes_wo_sub_approval_no'),
        sa.Index('idx_mes_wo_sub_approval_wo_req', 'work_order_id', 'requirement_id'),
        {'comment': 'MES frozen work-order substitute material approvals'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    approval_no: Mapped[str] = mapped_column(sa.String(100))
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    requirement_id: Mapped[int] = mapped_column(sa.BigInteger)
    rule_id: Mapped[int] = mapped_column(sa.BigInteger)
    original_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    substitute_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    original_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    original_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    substitute_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    substitute_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    substitute_unit_code_snapshot: Mapped[str] = mapped_column(sa.String(20))
    conversion_ratio_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    approved_original_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    approved_substitute_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    reason: Mapped[str] = mapped_column(UniversalText)
    customer_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    issued_substitute_quantity: Mapped[Decimal] = mapped_column(
        sa.Numeric(18, 6), default=Decimal('0'), server_default='0'
    )
    returned_substitute_quantity: Mapped[Decimal] = mapped_column(
        sa.Numeric(18, 6), default=Decimal('0'), server_default='0'
    )
    consumed_substitute_quantity: Mapped[Decimal] = mapped_column(
        sa.Numeric(18, 6), default=Decimal('0'), server_default='0'
    )
    status: Mapped[WorkOrderSubstituteStatus] = mapped_column(
        sa.String(20),
        default=WorkOrderSubstituteStatus.ACTIVE,
        server_default=WorkOrderSubstituteStatus.ACTIVE.value,
    )
    approved_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    approved_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)


class MrpSubstituteRelief(Base):
    """Non-double-counted MRP shortage relief allocation using approved substitute stock."""

    __tablename__ = 'mes_mrp_substitute_relief'
    __table_args__ = (
        sa.ForeignKeyConstraint(['mrp_run_id'], ['mes_mrp_run.id'], name='fk_mrp_sub_relief_run'),
        sa.ForeignKeyConstraint(['mrp_requirement_id'], ['mes_mrp_requirement.id'], name='fk_mrp_sub_relief_req'),
        sa.ForeignKeyConstraint(['rule_id'], ['mes_material_substitute_rule.id'], name='fk_mrp_sub_relief_rule'),
        sa.ForeignKeyConstraint(['original_material_id'], ['mes_material.id'], name='fk_mrp_sub_relief_orig'),
        sa.ForeignKeyConstraint(['substitute_material_id'], ['mes_material.id'], name='fk_mrp_sub_relief_sub'),
        sa.Index('idx_mes_mrp_sub_relief_run', 'mrp_run_id'),
        {'comment': 'MES MRP shortage substitute stock relief allocations'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    mrp_run_id: Mapped[int] = mapped_column(sa.BigInteger)
    mrp_requirement_id: Mapped[int] = mapped_column(sa.BigInteger)
    rule_id: Mapped[int] = mapped_column(sa.BigInteger)
    original_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    substitute_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    original_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    substitute_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    conversion_ratio_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    shortage_original_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    relieved_original_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    allocated_substitute_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    remaining_shortage_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
