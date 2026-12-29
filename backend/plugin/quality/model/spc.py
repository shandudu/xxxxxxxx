"""IPQC control plans, time-series subgroup sampling, individual readings, and SPC out-of-control alerts."""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key


class SpcControlPlan(Base):
    """Process patrol control plan keeping specification limits separate from statistical control limits."""

    __tablename__ = 'mes_spc_control_plan'
    __table_args__ = (
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_spc_plan_material'),
        sa.ForeignKeyConstraint(['operation_id'], ['mes_operation.id'], name='fk_spc_plan_operation'),
        sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_spc_plan_equipment'),
        sa.UniqueConstraint('plan_code', 'deleted', name='uk_mes_spc_plan_code_deleted'),
        sa.Index('idx_mes_spc_plan_material_status', 'material_id', 'status'),
        {'comment': 'MES IPQC SPC control plans'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    plan_code: Mapped[str] = mapped_column(sa.String(100))
    plan_name: Mapped[str] = mapped_column(sa.String(200))
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    characteristic_name: Mapped[str] = mapped_column(sa.String(150))
    unit: Mapped[str] = mapped_column(sa.String(30), default='mm', server_default='mm')
    chart_type: Mapped[str] = mapped_column(sa.String(20), default='XBAR_R', server_default='XBAR_R')
    subgroup_size: Mapped[int] = mapped_column(sa.Integer, default=5, server_default='5')
    sampling_interval_minutes: Mapped[int] = mapped_column(sa.Integer, default=60, server_default='60')
    min_subgroups_for_capability: Mapped[int] = mapped_column(sa.Integer, default=25, server_default='25')
    operation_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    equipment_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    # Engineering specification limits (separate from statistical control limits)
    usl: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    lsl: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    target_value: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    # Statistical control limits (computed or locked)
    ucl_x: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    cl_x: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    lcl_x: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    ucl_r: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    cl_r: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    lcl_r: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    sigma_within: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    sigma_overall: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    limits_locked: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    auto_trigger_andon: Mapped[bool] = mapped_column(default=True, server_default=sa.true())
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    created_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)


class SpcSubgroup(Base):
    """One timed patrol subgroup sample in a control-plan time series."""

    __tablename__ = 'mes_spc_subgroup'
    __table_args__ = (
        sa.ForeignKeyConstraint(['control_plan_id'], ['mes_spc_control_plan.id'], name='fk_spc_subgroup_plan'),
        sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_spc_subgroup_wo'),
        sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_spc_subgroup_equipment'),
        sa.UniqueConstraint('control_plan_id', 'subgroup_no', 'deleted', name='uk_mes_spc_subgroup_no'),
        sa.Index('idx_mes_spc_subgroup_plan_time', 'control_plan_id', 'sampled_at'),
        {'comment': 'MES SPC patrol subgroups'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    control_plan_id: Mapped[int] = mapped_column(sa.BigInteger)
    subgroup_no: Mapped[int] = mapped_column(sa.Integer)
    sampled_at: Mapped[datetime] = mapped_column(TimeZone)
    sample_size: Mapped[int] = mapped_column(sa.Integer)
    x_bar: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    r_value: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    std_dev: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    work_order_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    equipment_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    spec_violation: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    ooc_status: Mapped[str] = mapped_column(sa.String(30), default='INSUFFICIENT_DATA', server_default='INSUFFICIENT_DATA')
    violated_rules: Mapped[str | None] = mapped_column(sa.String(500), default=None)
    inspector_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class SpcSampleReading(Base):
    """Individual measurement value inside one SPC subgroup."""

    __tablename__ = 'mes_spc_sample_reading'
    __table_args__ = (
        sa.ForeignKeyConstraint(['subgroup_id'], ['mes_spc_subgroup.id'], name='fk_spc_reading_subgroup'),
        sa.UniqueConstraint('subgroup_id', 'sample_index', 'deleted', name='uk_mes_spc_reading_idx'),
        {'comment': 'MES SPC individual sample readings'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    subgroup_id: Mapped[int] = mapped_column(sa.BigInteger)
    sample_index: Mapped[int] = mapped_column(sa.Integer)
    measured_value: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    out_of_spec: Mapped[bool] = mapped_column(default=False, server_default=sa.false())


class SpcAlert(Base):
    """SPC out-of-control / out-of-spec alert linked to Andon and optional NCR disposition."""

    __tablename__ = 'mes_spc_alert'
    __table_args__ = (
        sa.ForeignKeyConstraint(['control_plan_id'], ['mes_spc_control_plan.id'], name='fk_spc_alert_plan'),
        sa.ForeignKeyConstraint(['subgroup_id'], ['mes_spc_subgroup.id'], name='fk_spc_alert_subgroup'),
        sa.ForeignKeyConstraint(['andon_event_id'], ['mes_production_andon_event.id'], name='fk_spc_alert_andon'),
        sa.ForeignKeyConstraint(['ncr_id'], ['mes_nonconformance_report.id'], name='fk_spc_alert_ncr'),
        sa.UniqueConstraint('alert_no', 'deleted', name='uk_mes_spc_alert_no'),
        sa.Index('idx_mes_spc_alert_plan_status', 'control_plan_id', 'status'),
        {'comment': 'MES SPC anomaly alerts and disposition'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    alert_no: Mapped[str] = mapped_column(sa.String(100))
    control_plan_id: Mapped[int] = mapped_column(sa.BigInteger)
    subgroup_id: Mapped[int] = mapped_column(sa.BigInteger)
    rule_code: Mapped[str] = mapped_column(sa.String(120))
    severity: Mapped[str] = mapped_column(sa.String(20), default='HIGH', server_default='HIGH')
    status: Mapped[str] = mapped_column(sa.String(20), default='OPEN', server_default='OPEN')
    andon_event_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    ncr_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    disposition_notes: Mapped[str | None] = mapped_column(UniversalText, default=None)
    resolved_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    resolved_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
