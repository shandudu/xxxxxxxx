from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, id_key


class HuShippingPolicy(Base):
    __tablename__ = 'erp_hu_shipping_policy'
    __table_args__ = (
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_hu_policy_material'),
        sa.UniqueConstraint('material_id', name='uk_hu_policy_material'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    required: Mapped[bool] = mapped_column(default=False, server_default=sa.false())


class HuPick(Base):
    __tablename__ = 'erp_hu_pick'
    __table_args__ = (
        sa.ForeignKeyConstraint(['sales_order_id'], ['erp_sales_order.id'], name='fk_hu_pick_order'),
        sa.ForeignKeyConstraint(['sales_order_line_id'], ['erp_sales_order_line.id'], name='fk_hu_pick_order_line'),
        sa.ForeignKeyConstraint(['shipment_id'], ['erp_shipment.id'], name='fk_hu_pick_shipment'),
        sa.UniqueConstraint('pick_no', name='uk_hu_pick_no'),
        sa.UniqueConstraint('idempotency_key', name='uk_hu_pick_key'),
        sa.UniqueConstraint('post_key', name='uk_hu_pick_post_key'),
        sa.Index('idx_hu_pick_order_status', 'sales_order_line_id', 'status'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    pick_no: Mapped[str] = mapped_column(sa.String(100))
    sales_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    sales_order_line_id: Mapped[int] = mapped_column(sa.BigInteger)
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    status: Mapped[str] = mapped_column(sa.String(20), default='OPEN', server_default='OPEN')
    shipment_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    post_key: Mapped[str | None] = mapped_column(sa.String(180), default=None)
    cancel_reason: Mapped[str | None] = mapped_column(sa.String(500), default=None)
    created_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    source_codes: Mapped[list[str] | None] = mapped_column(sa.JSON, default=None)


class HuPickLine(Base):
    __tablename__ = 'erp_hu_pick_line'
    __table_args__ = (
        sa.ForeignKeyConstraint(['pick_id'], ['erp_hu_pick.id'], name='fk_hu_pick_line_head'),
        sa.ForeignKeyConstraint(['hu_id'], ['mes_packaging_handling_unit.id'], name='fk_hu_pick_line_hu'),
        sa.ForeignKeyConstraint(['pallet_id'], ['mes_packaging_handling_unit.id'], name='fk_hu_pick_line_pallet'),
        sa.ForeignKeyConstraint(['shipment_line_id'], ['erp_shipment_line.id'], name='fk_hu_pick_line_shipment'),
        sa.UniqueConstraint('hu_id', 'active_slot', name='uk_hu_pick_active'),
        sa.Index('idx_hu_pick_line_pick', 'pick_id'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    pick_id: Mapped[int] = mapped_column(sa.BigInteger)
    hu_id: Mapped[int] = mapped_column(sa.BigInteger)
    hu_code: Mapped[str] = mapped_column(sa.String(120))
    hu_version: Mapped[int] = mapped_column(sa.Integer)
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    warehouse_id: Mapped[int] = mapped_column(sa.BigInteger)
    location_id: Mapped[int] = mapped_column(sa.BigInteger)
    lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    pallet_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    pallet_code: Mapped[str | None] = mapped_column(sa.String(120), default=None)
    pallet_version: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    active_slot: Mapped[int] = mapped_column(sa.BigInteger, default=0, server_default='0')
    verified_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    verified_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    shipment_line_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
