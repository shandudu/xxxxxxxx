"""IoT device/scale endpoint mappings, immutable raw event log, and device-vs-manual OEE reconciliation."""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key


class IotDeviceEndpoint(Base):
    """Configured hardware/scale ingestion point and payload field mapping."""

    __tablename__ = 'mes_iot_device_endpoint'
    __table_args__ = (
        sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_iot_endpoint_equipment'),
        sa.UniqueConstraint('endpoint_code', 'deleted', name='uk_mes_iot_endpoint_code'),
        sa.Index('idx_mes_iot_endpoint_equipment', 'equipment_id'),
        {'comment': 'MES IoT device and scale endpoint mappings'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    endpoint_code: Mapped[str] = mapped_column(sa.String(100))
    endpoint_name: Mapped[str] = mapped_column(sa.String(200))
    equipment_id: Mapped[int] = mapped_column(sa.BigInteger)
    device_type: Mapped[str] = mapped_column(sa.String(30), default='PLC_COUNTER', server_default='PLC_COUNTER')
    protocol: Mapped[str] = mapped_column(sa.String(30), default='HTTP_WEBHOOK', server_default='HTTP_WEBHOOK')
    counter_mode: Mapped[str] = mapped_column(sa.String(20), default='DELTA', server_default='DELTA')
    scale_factor: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('1'), server_default='1')
    field_mapping: Mapped[dict | None] = mapped_column(sa.JSON(), default=None)
    status: Mapped[str] = mapped_column(sa.String(20), default='ACTIVE', server_default='ACTIVE')
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class IotRawEvent(Base):
    """Immutable device event storing device_time, received_time, source_event_id, and raw payload."""

    __tablename__ = 'mes_iot_raw_event'
    __table_args__ = (
        sa.ForeignKeyConstraint(['endpoint_id'], ['mes_iot_device_endpoint.id'], name='fk_iot_event_endpoint'),
        sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_iot_event_equipment'),
        sa.UniqueConstraint('endpoint_id', 'source_event_id', 'deleted', name='uk_mes_iot_event_source'),
        sa.Index('idx_mes_iot_event_ep_time', 'endpoint_id', 'device_time'),
        sa.Index('idx_mes_iot_event_wo', 'work_order_id'),
        {'comment': 'MES IoT raw device events with idempotency and replay tracking'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    endpoint_id: Mapped[int] = mapped_column(sa.BigInteger)
    equipment_id: Mapped[int] = mapped_column(sa.BigInteger)
    source_event_id: Mapped[str] = mapped_column(sa.String(150))
    event_type: Mapped[str] = mapped_column(sa.String(30))
    device_time: Mapped[datetime] = mapped_column(TimeZone)
    received_time: Mapped[datetime] = mapped_column(TimeZone)
    raw_payload: Mapped[dict] = mapped_column(sa.JSON())
    mapped_value: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    delta_value: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    unit: Mapped[str] = mapped_column(sa.String(30), default='PCS', server_default='PCS')
    work_order_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    out_of_order: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    late_arrival: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    counter_reset_detected: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    replay_count: Mapped[int] = mapped_column(sa.Integer, default=0, server_default='0')
    status: Mapped[str] = mapped_column(sa.String(30), default='PROCESSED', server_default='PROCESSED')
    error_message: Mapped[str | None] = mapped_column(UniversalText, default=None)


class IotOeeReconciliation(Base):
    """Explicit reconciliation between raw device counters and manual work-order completion reports."""

    __tablename__ = 'mes_iot_oee_reconciliation'
    __table_args__ = (
        sa.ForeignKeyConstraint(['equipment_id'], ['mes_equipment.id'], name='fk_iot_rec_equipment'),
        sa.UniqueConstraint('reconcile_no', 'deleted', name='uk_mes_iot_reconcile_no'),
        sa.Index('idx_mes_iot_rec_eq_wo', 'equipment_id', 'work_order_id'),
        {'comment': 'MES device telemetry vs manual production OEE reconciliation'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    reconcile_no: Mapped[str] = mapped_column(sa.String(100))
    equipment_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    period_start: Mapped[datetime] = mapped_column(TimeZone)
    period_end: Mapped[datetime] = mapped_column(TimeZone)
    device_raw_count: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    device_weight_total: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    device_downtime_minutes: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    counter_reset_count: Mapped[int] = mapped_column(sa.Integer, default=0, server_default='0')
    out_of_order_count: Mapped[int] = mapped_column(sa.Integer, default=0, server_default='0')
    late_arrival_count: Mapped[int] = mapped_column(sa.Integer, default=0, server_default='0')
    manual_good_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    manual_scrap_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    variance_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    status: Mapped[str] = mapped_column(sa.String(30), default='PENDING_REVIEW', server_default='PENDING_REVIEW')
    reconciliation_reason: Mapped[str | None] = mapped_column(UniversalText, default=None)
    reconciled_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    reconciled_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
