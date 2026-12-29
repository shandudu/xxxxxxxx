from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, id_key


class EngineeringPolicy(Base):
    __tablename__ = 'mes_engineering_policy'
    __table_args__ = (
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_engineering_policy_material'),
        sa.UniqueConstraint('material_id', name='uk_engineering_policy_material'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    required: Mapped[bool] = mapped_column(default=False, server_default=sa.false())


class EngineeringChange(Base):
    __tablename__ = 'mes_engineering_change'
    __table_args__ = (
        sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_eco_material'),
        sa.ForeignKeyConstraint(['source_bom_id'], ['mes_bom.id'], name='fk_eco_source_bom'),
        sa.ForeignKeyConstraint(['target_bom_id'], ['mes_bom.id'], name='fk_eco_target_bom'),
        sa.ForeignKeyConstraint(['source_routing_id'], ['mes_routing.id'], name='fk_eco_source_routing'),
        sa.ForeignKeyConstraint(['target_routing_id'], ['mes_routing.id'], name='fk_eco_target_routing'),
        sa.UniqueConstraint('change_no', name='uk_eco_number'),
        sa.UniqueConstraint('target_bom_id', name='uk_eco_target_bom'),
        sa.UniqueConstraint('target_routing_id', name='uk_eco_target_routing'),
        sa.Index('idx_eco_product_status', 'product_material_id', 'status'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    change_no: Mapped[str] = mapped_column(sa.String(100))
    product_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    source_bom_id: Mapped[int] = mapped_column(sa.BigInteger)
    source_routing_id: Mapped[int] = mapped_column(sa.BigInteger)
    target_bom_id: Mapped[int] = mapped_column(sa.BigInteger)
    target_routing_id: Mapped[int] = mapped_column(sa.BigInteger)
    reason: Mapped[str] = mapped_column(sa.String(1000))
    effective_at: Mapped[datetime] = mapped_column(TimeZone)
    created_by: Mapped[int] = mapped_column(sa.BigInteger)
    status: Mapped[str] = mapped_column(sa.String(20), default='DRAFT', server_default='DRAFT')
    version: Mapped[int] = mapped_column(default=1, server_default='1')
    snapshot: Mapped[dict | None] = mapped_column(sa.JSON, default=None)
    snapshot_hash: Mapped[str | None] = mapped_column(sa.String(64), default=None)
    submitted_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    approved_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    submitted_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    approved_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    applied_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)


class EngineeringAction(Base):
    __tablename__ = 'mes_engineering_action'
    __table_args__ = (
        sa.ForeignKeyConstraint(['change_id'], ['mes_engineering_change.id'], name='fk_eco_action_change'),
        sa.UniqueConstraint('idempotency_key', name='uk_eco_action_key'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    change_id: Mapped[int] = mapped_column(sa.BigInteger)
    action: Mapped[str] = mapped_column(sa.String(30))
    idempotency_key: Mapped[str] = mapped_column(sa.String(180))
    fingerprint: Mapped[str] = mapped_column(sa.String(64))
    operated_by: Mapped[int] = mapped_column(sa.BigInteger)
    payload: Mapped[dict] = mapped_column(sa.JSON)


class EngineeringImpact(Base):
    __tablename__ = 'mes_engineering_impact'
    __table_args__ = (
        sa.ForeignKeyConstraint(['change_id'], ['mes_engineering_change.id'], name='fk_eco_impact_change'),
        sa.UniqueConstraint('change_id', 'entity_type', 'entity_id', name='uk_eco_impact_entity'),
        sa.Index('idx_eco_impact_entity', 'entity_type', 'entity_id'),
    )
    id: Mapped[id_key] = mapped_column(init=False)
    change_id: Mapped[int] = mapped_column(sa.BigInteger)
    entity_type: Mapped[str] = mapped_column(sa.String(30))
    entity_id: Mapped[int] = mapped_column(sa.BigInteger)
    snapshot: Mapped[dict] = mapped_column(sa.JSON)
    decision: Mapped[str] = mapped_column(sa.String(30), default='PENDING', server_default='PENDING')
    reason: Mapped[str | None] = mapped_column(sa.String(1000), default=None)
    confirmed_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    confirmed_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
