"""Customer-side versioned manufacturing quotations, quantity price tiers, SO conversion, and margin lookback."""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key


class ManufacturingQuotation(Base):
    """Versioned customer manufacturing quotation with immutable BOM/routing cost breakdown snapshot."""

    __tablename__ = 'erp_manufacturing_quotation'
    __table_args__ = (
        sa.ForeignKeyConstraint(['customer_id'], ['erp_customer.id'], name='fk_mfg_quote_customer'),
        sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_mfg_quote_product'),
        sa.ForeignKeyConstraint(['bom_id'], ['mes_bom.id'], name='fk_mfg_quote_bom'),
        sa.ForeignKeyConstraint(['routing_id'], ['mes_routing.id'], name='fk_mfg_quote_routing'),
        sa.ForeignKeyConstraint(['sales_order_id'], ['erp_sales_order.id'], name='fk_mfg_quote_sales_order'),
        sa.UniqueConstraint('quote_no', 'deleted', name='uk_erp_mfg_quote_no'),
        sa.UniqueConstraint('quote_group_code', 'version_no', 'deleted', name='uk_erp_mfg_quote_group_ver'),
        sa.Index('idx_erp_mfg_quote_customer_status', 'customer_id', 'status'),
        sa.Index('idx_erp_mfg_quote_product', 'product_material_id'),
        {'comment': 'ERP customer-side manufacturing quotations with cost snapshots'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    quote_no: Mapped[str] = mapped_column(sa.String(100))
    quote_group_code: Mapped[str] = mapped_column(sa.String(100))
    version_no: Mapped[int] = mapped_column(sa.Integer)
    customer_id: Mapped[int] = mapped_column(sa.BigInteger)
    customer_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    customer_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    product_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    product_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    product_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    valid_until: Mapped[datetime] = mapped_column(TimeZone)
    currency: Mapped[str] = mapped_column(sa.String(10), default='CNY', server_default='CNY')
    bom_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    bom_version_snapshot: Mapped[str | None] = mapped_column(sa.String(40), default=None)
    routing_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    routing_version_snapshot: Mapped[str | None] = mapped_column(sa.String(40), default=None)
    material_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    labor_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    overhead_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    subcontract_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    tooling_amortized_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    estimated_total_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    target_margin_rate: Mapped[Decimal] = mapped_column(sa.Numeric(8, 6), default=Decimal('0.25'), server_default='0.25')
    bom_routing_snapshot: Mapped[dict | None] = mapped_column(sa.JSON(), default=None)
    status: Mapped[str] = mapped_column(sa.String(20), default='DRAFT', server_default='DRAFT')
    submitted_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    submitted_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    approved_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    approved_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    approval_notes: Mapped[str | None] = mapped_column(UniversalText, default=None)
    sales_order_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    sales_order_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    converted_quantity: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    converted_unit_price: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    converted_estimated_unit_cost: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    created_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)


class ManufacturingQuotationTier(Base):
    """Quantity-break pricing tier for one manufacturing quotation."""

    __tablename__ = 'erp_manufacturing_quotation_tier'
    __table_args__ = (
        sa.ForeignKeyConstraint(['quotation_id'], ['erp_manufacturing_quotation.id'], name='fk_mfg_quote_tier_header'),
        sa.UniqueConstraint('quotation_id', 'tier_no', 'deleted', name='uk_erp_mfg_quote_tier_no'),
        {'comment': 'ERP manufacturing quotation quantity pricing tiers'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    quotation_id: Mapped[int] = mapped_column(sa.BigInteger)
    tier_no: Mapped[int] = mapped_column(sa.Integer)
    min_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    quoted_unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    estimated_unit_cost: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    estimated_margin_rate: Mapped[Decimal] = mapped_column(sa.Numeric(8, 6))
    max_quantity: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    discount_rate: Mapped[Decimal] = mapped_column(sa.Numeric(8, 6), default=Decimal('0'), server_default='0')
    lead_time_days: int = mapped_column(sa.Integer, default=14, server_default='14')
