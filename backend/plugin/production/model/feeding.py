from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key
from backend.plugin.production.enums import (
    FeederSlotStatus,
    FeedingShortagePolicy,
    FeedingSourceMode,
    FeedingTxType,
    StationFeedingStatus,
)


class WorkstationFeederSlot(Base):
    """Physical feeder slot definition bound to a shop-floor workstation."""

    __tablename__ = 'mes_workstation_feeder_slot'
    __table_args__ = (
        sa.UniqueConstraint('workstation_id', 'slot_code', 'deleted', name='uk_mes_feeder_slot_code'),
        sa.Index('idx_mes_feeder_slot_workstation', 'workstation_id', 'status'),
        sa.Index('idx_mes_feeder_slot_equipment', 'equipment_id'),
        {'comment': 'MES workstation feeder slot configuration'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    workstation_id: Mapped[int] = mapped_column(sa.BigInteger)
    slot_code: Mapped[str] = mapped_column(sa.String(80))
    slot_name: Mapped[str] = mapped_column(sa.String(150))
    equipment_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    allowed_material_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    allow_multiple_lots: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.text('1'))
    shortage_policy: Mapped[FeedingShortagePolicy] = mapped_column(
        sa.String(20), default=FeedingShortagePolicy.STRICT, server_default=FeedingShortagePolicy.STRICT.value
    )
    low_stock_threshold: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    status: Mapped[FeederSlotStatus] = mapped_column(
        sa.String(20), default=FeederSlotStatus.ACTIVE, server_default=FeederSlotStatus.ACTIVE.value
    )
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class StationMaterialFeeding(Base):
    """Mounted coil/bin/lot pool currently loaded on a workstation feeder slot."""

    __tablename__ = 'mes_station_material_feeding'
    __table_args__ = (
        sa.ForeignKeyConstraint(['feeder_slot_id'], ['mes_workstation_feeder_slot.id'], name='fk_station_feeding_slot'),
        sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_station_feeding_order'),
        sa.ForeignKeyConstraint(
            ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_station_feeding_op'
        ),
        sa.ForeignKeyConstraint(
            ['requirement_id'], ['mes_work_order_material_requirement.id'], name='fk_station_feeding_req'
        ),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_station_feeding_material'),
        sa.ForeignKeyConstraint(['issue_line_id'], ['mes_material_issue_line.id'], name='fk_station_feeding_issue'),
        sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_station_feeding_lot'),
        sa.UniqueConstraint('feeding_no', 'deleted', name='uk_mes_feeding_no'),
        sa.Index('idx_mes_feeding_ws_op_status', 'workstation_id', 'work_order_operation_id', 'status'),
        sa.Index('idx_mes_feeding_slot_fifo', 'feeder_slot_id', 'requirement_id', 'fifo_seq'),
        sa.Index('idx_mes_feeding_carrier_status', 'carrier_barcode', 'status'),
        sa.Index('idx_mes_feeding_sub_approval', 'substitute_approval_id'),
        sa.Index('idx_mes_feeding_ls_loc', 'line_side_location_id'),
        {'comment': 'MES station mounted material feeding pool'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    feeding_no: Mapped[str] = mapped_column(sa.String(100))
    workstation_id: Mapped[int] = mapped_column(sa.BigInteger)
    feeder_slot_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    requirement_id: Mapped[int] = mapped_column(sa.BigInteger)
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    source_mode: Mapped[FeedingSourceMode] = mapped_column(sa.String(30))
    loaded_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    remaining_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    fifo_seq: Mapped[int] = mapped_column(sa.BigInteger)
    loaded_at: Mapped[datetime] = mapped_column(TimeZone)
    consumed_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    unloaded_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    status: Mapped[StationFeedingStatus] = mapped_column(
        sa.String(20), default=StationFeedingStatus.ACTIVE, server_default=StationFeedingStatus.ACTIVE.value
    )
    issue_line_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    line_side_location_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    substitute_approval_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    carrier_barcode: Mapped[str | None] = mapped_column(sa.String(120), default=None)
    loaded_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    depleted_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    unloaded_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class FeedingTransaction(Base):
    """Immutable audit ledger for feeding loads, auto-consumptions, splices, unloads and transfers."""

    __tablename__ = 'mes_feeding_transaction'
    __table_args__ = (
        sa.ForeignKeyConstraint(['feeding_id'], ['mes_station_material_feeding.id'], name='fk_feeding_tx_feeding'),
        sa.UniqueConstraint('tx_no', 'deleted', name='uk_mes_feeding_tx_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_mes_feeding_tx_idem'),
        sa.Index('idx_mes_feeding_tx_feeding_time', 'feeding_id', 'occurred_at'),
        sa.Index('idx_mes_feeding_tx_exec', 'execution_id'),
        {'comment': 'MES immutable material feeding transactions'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    tx_no: Mapped[str] = mapped_column(sa.String(100))
    feeding_id: Mapped[int] = mapped_column(sa.BigInteger)
    tx_type: Mapped[FeedingTxType] = mapped_column(sa.String(30))
    quantity_delta: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    before_remaining: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    after_remaining: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    occurred_at: Mapped[datetime] = mapped_column(TimeZone)
    execution_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    consumption_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    stock_transaction_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    related_feeding_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    reason_code: Mapped[str | None] = mapped_column(sa.String(60), default=None)
    operator_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
