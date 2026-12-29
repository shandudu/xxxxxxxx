"""ERP purchasing RFQ, multi-version supplier quotations, award decisions, and PO conversions."""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key
from backend.plugin.purchasing.enums import (
    RfqAwardStatus,
    RfqSourceType,
    RfqStatus,
    SupplierQuotationStatus,
)


class PurchaseRfq(Base):
    """Internal Request for Quotation header."""

    __tablename__ = 'erp_rfq'
    __table_args__ = (
        sa.UniqueConstraint('rfq_no', 'deleted', name='uk_erp_rfq_no_deleted'),
        sa.Index('idx_erp_rfq_status', 'status'),
        sa.Index('idx_erp_rfq_source', 'source_type', 'source_ref_no'),
        {'comment': 'ERP purchasing request for quotation header'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    rfq_no: Mapped[str] = mapped_column(sa.String(100))
    title: Mapped[str] = mapped_column(sa.String(200))
    base_currency: Mapped[str] = mapped_column(sa.String(10), default='CNY', server_default='CNY')
    status: Mapped[RfqStatus] = mapped_column(
        sa.String(30), default=RfqStatus.DRAFT, server_default=RfqStatus.DRAFT.value
    )
    source_type: Mapped[RfqSourceType] = mapped_column(
        sa.String(30), default=RfqSourceType.MANUAL, server_default=RfqSourceType.MANUAL.value
    )
    source_ref_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    deadline_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    created_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)
    updated_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)


class PurchaseRfqLine(Base):
    """RFQ requested material line."""

    __tablename__ = 'erp_rfq_line'
    __table_args__ = (
        sa.ForeignKeyConstraint(['rfq_id'], ['erp_rfq.id'], name='fk_rfq_line_header'),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_rfq_line_material'),
        sa.ForeignKeyConstraint(['unit_id'], ['mes_unit.id'], name='fk_rfq_line_unit'),
        sa.UniqueConstraint('rfq_id', 'line_no', 'deleted', name='uk_erp_rfq_line_no'),
        sa.Index('idx_erp_rfq_line_material', 'material_id'),
        {'comment': 'ERP purchasing RFQ lines'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    rfq_id: Mapped[int] = mapped_column(sa.BigInteger)
    line_no: Mapped[int] = mapped_column()
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    unit_id: Mapped[int] = mapped_column(sa.BigInteger)
    requested_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    material_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    material_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    unit_code_snapshot: Mapped[str] = mapped_column(sa.String(20))
    unit_name_snapshot: Mapped[str] = mapped_column(sa.String(50))
    awarded_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    converted_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    target_delivery_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class SupplierQuotation(Base):
    """Versioned supplier quotation submitted against an RFQ."""

    __tablename__ = 'erp_supplier_quotation'
    __table_args__ = (
        sa.ForeignKeyConstraint(['rfq_id'], ['erp_rfq.id'], name='fk_supplier_quote_rfq'),
        sa.ForeignKeyConstraint(['supplier_id'], ['erp_supplier.id'], name='fk_supplier_quote_supplier'),
        sa.UniqueConstraint('quote_no', 'deleted', name='uk_erp_supplier_quote_no'),
        sa.UniqueConstraint('rfq_id', 'supplier_id', 'version_no', 'deleted', name='uk_erp_supplier_quote_ver'),
        sa.Index('idx_erp_supplier_quote_rfq_status', 'rfq_id', 'status'),
        sa.Index('idx_erp_supplier_quote_supplier', 'supplier_id'),
        {'comment': 'ERP versioned supplier quotations'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    quote_no: Mapped[str] = mapped_column(sa.String(100))
    rfq_id: Mapped[int] = mapped_column(sa.BigInteger)
    supplier_id: Mapped[int] = mapped_column(sa.BigInteger)
    version_no: Mapped[int] = mapped_column(sa.Integer)
    supplier_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    supplier_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    valid_until: Mapped[datetime] = mapped_column(TimeZone)
    currency: Mapped[str] = mapped_column(sa.String(10), default='CNY', server_default='CNY')
    exchange_rate: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('1'), server_default='1')
    valid_from: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    payment_terms: Mapped[str | None] = mapped_column(sa.String(200), default=None)
    status: Mapped[SupplierQuotationStatus] = mapped_column(
        sa.String(20),
        default=SupplierQuotationStatus.SUBMITTED,
        server_default=SupplierQuotationStatus.SUBMITTED.value,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    created_by: Mapped[int | None] = mapped_column(sa.BigInteger, init=False, default=None)


class SupplierQuotationLine(Base):
    """Supplier quotation line with currency/unit normalized prices."""

    __tablename__ = 'erp_supplier_quotation_line'
    __table_args__ = (
        sa.ForeignKeyConstraint(['quotation_id'], ['erp_supplier_quotation.id'], name='fk_quote_line_header'),
        sa.ForeignKeyConstraint(['rfq_line_id'], ['erp_rfq_line.id'], name='fk_quote_line_rfq_line'),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_quote_line_material'),
        sa.ForeignKeyConstraint(['quote_unit_id'], ['mes_unit.id'], name='fk_quote_line_unit'),
        sa.UniqueConstraint('quotation_id', 'rfq_line_id', 'deleted', name='uk_erp_supplier_quote_line'),
        sa.Index('idx_erp_supplier_quote_line_rfq_line', 'rfq_line_id'),
        {'comment': 'ERP supplier quotation lines'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    quotation_id: Mapped[int] = mapped_column(sa.BigInteger)
    rfq_line_id: Mapped[int] = mapped_column(sa.BigInteger)
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    quote_unit_id: Mapped[int] = mapped_column(sa.BigInteger)
    quote_unit_code_snapshot: Mapped[str] = mapped_column(sa.String(20))
    unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    normalized_unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    normalized_excl_tax_price: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unit_conversion_factor: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('1'), server_default='1')
    tax_rate: Mapped[Decimal] = mapped_column(sa.Numeric(8, 6), default=Decimal('0.13'), server_default='0.13')
    moq: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 6), default=None)
    lead_time_days: Mapped[int] = mapped_column(sa.Integer, default=7, server_default='7')
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class RfqAward(Base):
    """Immutable award decision snapshot linking an RFQ line to a chosen quotation line."""

    __tablename__ = 'erp_rfq_award'
    __table_args__ = (
        sa.ForeignKeyConstraint(['rfq_id'], ['erp_rfq.id'], name='fk_rfq_award_rfq'),
        sa.ForeignKeyConstraint(['rfq_line_id'], ['erp_rfq_line.id'], name='fk_rfq_award_rfq_line'),
        sa.ForeignKeyConstraint(['quotation_id'], ['erp_supplier_quotation.id'], name='fk_rfq_award_quote'),
        sa.ForeignKeyConstraint(['quotation_line_id'], ['erp_supplier_quotation_line.id'], name='fk_rfq_award_quote_line'),
        sa.ForeignKeyConstraint(['supplier_id'], ['erp_supplier.id'], name='fk_rfq_award_supplier'),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_rfq_award_material'),
        sa.UniqueConstraint('award_no', 'deleted', name='uk_erp_rfq_award_no'),
        sa.Index('idx_erp_rfq_award_rfq_line', 'rfq_id', 'rfq_line_id'),
        sa.Index('idx_erp_rfq_award_supplier', 'supplier_id'),
        {'comment': 'ERP RFQ award decisions and immutable snapshots'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    award_no: Mapped[str] = mapped_column(sa.String(100))
    rfq_id: Mapped[int] = mapped_column(sa.BigInteger)
    rfq_line_id: Mapped[int] = mapped_column(sa.BigInteger)
    quotation_id: Mapped[int] = mapped_column(sa.BigInteger)
    quotation_line_id: Mapped[int] = mapped_column(sa.BigInteger)
    supplier_id: Mapped[int] = mapped_column(sa.BigInteger)
    supplier_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    supplier_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    awarded_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    currency_snapshot: Mapped[str] = mapped_column(sa.String(10))
    exchange_rate_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unit_conversion_factor_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unit_price_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    tax_rate_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(8, 6))
    normalized_unit_price_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    lead_time_days_snapshot: Mapped[int] = mapped_column(sa.Integer)
    selection_reason: Mapped[str] = mapped_column(UniversalText)
    converted_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    sqm_score_snapshot: Mapped[Decimal | None] = mapped_column(sa.Numeric(7, 2), default=None)
    otif_rate_snapshot: Mapped[Decimal | None] = mapped_column(sa.Numeric(7, 2), default=None)
    avl_status_snapshot: Mapped[str] = mapped_column(
        sa.String(30), default='NOT_ENROLLED', server_default='NOT_ENROLLED'
    )
    status: Mapped[RfqAwardStatus] = mapped_column(
        sa.String(30), default=RfqAwardStatus.AWARDED, server_default=RfqAwardStatus.AWARDED.value
    )
    awarded_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    awarded_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    last_po_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    last_po_no: Mapped[str | None] = mapped_column(sa.String(100), default=None)


class RfqPoConversion(Base):
    """Audit link from an RFQ award to a generated purchase order line."""

    __tablename__ = 'erp_rfq_po_conversion'
    __table_args__ = (
        sa.ForeignKeyConstraint(['award_id'], ['erp_rfq_award.id'], name='fk_rfq_conv_award'),
        sa.ForeignKeyConstraint(['purchase_order_id'], ['erp_purchase_order.id'], name='fk_rfq_conv_po'),
        sa.ForeignKeyConstraint(['purchase_order_line_id'], ['erp_purchase_order_line.id'], name='fk_rfq_conv_po_line'),
        sa.Index('idx_erp_rfq_conv_award', 'award_id'),
        sa.Index('idx_erp_rfq_conv_po', 'purchase_order_id'),
        {'comment': 'ERP RFQ award to purchase order conversion links'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    award_id: Mapped[int] = mapped_column(sa.BigInteger)
    purchase_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    purchase_order_no: Mapped[str] = mapped_column(sa.String(100))
    purchase_order_line_id: Mapped[int] = mapped_column(sa.BigInteger)
    converted_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    unit_price_snapshot: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    currency_snapshot: Mapped[str] = mapped_column(sa.String(10))
    converted_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    converted_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
