from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key
from backend.plugin.production.enums import KeypartBindingStatus, WipPassAction, WipSerialStatus


class WipSerialUnit(Base):
    """Piece-level serialized work-in-process routing state."""

    __tablename__ = 'mes_wip_serial_unit'
    __table_args__ = (
        sa.UniqueConstraint('serial_no', 'deleted', name='uk_mes_wip_serial_no'),
        sa.Index('idx_mes_wip_serial_wo_status', 'work_order_id', 'wip_status'),
        sa.Index('idx_mes_wip_serial_next_op', 'next_operation_id'),
        sa.Index('idx_mes_wip_serial_ref', 'serial_id'),
        {'comment': 'MES piece-level serial WIP routing state'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    serial_id: Mapped[int] = mapped_column(sa.BigInteger)
    serial_no: Mapped[str] = mapped_column(sa.String(120))
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    product_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    wip_status: Mapped[WipSerialStatus] = mapped_column(
        sa.String(30), default=WipSerialStatus.REGISTERED, server_default=WipSerialStatus.REGISTERED.value
    )
    rework_count: Mapped[int] = mapped_column(sa.Integer, default=0, server_default='0')
    lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    current_operation_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    current_sequence_no: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    next_operation_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    last_passed_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class WipSerialPassLog(Base):
    """Immutable serial pass-station, process-parameter, NG, and rework ledger."""

    __tablename__ = 'mes_wip_serial_pass_log'
    __table_args__ = (
        sa.ForeignKeyConstraint(['wip_serial_id'], ['mes_wip_serial_unit.id'], name='fk_wip_pass_log_unit'),
        sa.UniqueConstraint('pass_no', 'deleted', name='uk_mes_wip_pass_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_mes_wip_pass_idem'),
        sa.Index('idx_mes_wip_pass_unit_time', 'wip_serial_id', 'occurred_at'),
        sa.Index('idx_mes_wip_pass_wo_op', 'work_order_id', 'work_order_operation_id'),
        {'comment': 'MES immutable serial WIP pass-station and process-parameter logs'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    pass_no: Mapped[str] = mapped_column(sa.String(100))
    wip_serial_id: Mapped[int] = mapped_column(sa.BigInteger)
    serial_no: Mapped[str] = mapped_column(sa.String(120))
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    sequence_no: Mapped[int] = mapped_column(sa.Integer)
    action: Mapped[WipPassAction] = mapped_column(sa.String(30))
    result: Mapped[str] = mapped_column(sa.String(10))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    occurred_at: Mapped[datetime] = mapped_column(TimeZone)
    workstation_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    equipment_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    process_params_json: Mapped[dict | None] = mapped_column(sa.JSON(), default=None)
    defect_code: Mapped[str | None] = mapped_column(sa.String(60), default=None)
    operator_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class WipKeypartBinding(Base):
    """Piece-level 1:1 keypart or lot binding genealogy for assembly stations."""

    __tablename__ = 'mes_wip_keypart_binding'
    __table_args__ = (
        sa.ForeignKeyConstraint(['wip_serial_id'], ['mes_wip_serial_unit.id'], name='fk_wip_kp_binding_unit'),
        sa.UniqueConstraint('binding_no', 'deleted', name='uk_mes_wip_kp_no'),
        sa.Index('idx_mes_wip_kp_parent_status', 'wip_serial_id', 'status'),
        sa.Index('idx_mes_wip_kp_comp_sn_status', 'component_serial_no', 'status'),
        sa.Index('idx_mes_wip_kp_comp_lot', 'component_lot_no'),
        {'comment': 'MES piece-level keypart 1:1 and lot binding genealogy'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    binding_no: Mapped[str] = mapped_column(sa.String(100))
    wip_serial_id: Mapped[int] = mapped_column(sa.BigInteger)
    parent_serial_no: Mapped[str] = mapped_column(sa.String(120))
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    requirement_id: Mapped[int] = mapped_column(sa.BigInteger)
    component_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    bound_at: Mapped[datetime] = mapped_column(TimeZone)
    status: Mapped[KeypartBindingStatus] = mapped_column(
        sa.String(30), default=KeypartBindingStatus.BOUND, server_default=KeypartBindingStatus.BOUND.value
    )
    component_serial_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    component_serial_no: Mapped[str | None] = mapped_column(sa.String(120), default=None)
    component_lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    component_lot_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    feeding_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    substitute_approval_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    trace_relation_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    bound_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    unbound_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    unbound_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    unbound_reason: Mapped[str | None] = mapped_column(UniversalText, default=None)
