from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key
from backend.plugin.purchasing.enums import SubcontractOrderStatus, SubcontractReturnScrapType


class SubcontractOrder(Base):
    """ERP subcontracting order header tracking external processing and fees."""

    __tablename__ = 'erp_subcontract_order'
    __table_args__ = (
        sa.ForeignKeyConstraint(['supplier_id'], ['erp_supplier.id'], name='fk_subcontract_supplier'),
        sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_subcontract_product'),
        sa.ForeignKeyConstraint(['unit_id'], ['mes_unit.id'], name='fk_subcontract_unit'),
        sa.UniqueConstraint('order_no', 'deleted', name='uk_erp_subcontract_order_no'),
        sa.Index('idx_erp_subcontract_supplier_status', 'supplier_id', 'status'),
        {'comment': 'ERP subcontracting orders'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    order_no: Mapped[str] = mapped_column(sa.String(100))
    supplier_id: Mapped[int] = mapped_column(sa.BigInteger)
    supplier_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    supplier_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    product_material_id: Mapped[int] = mapped_column(sa.BigInteger)
    product_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    product_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    unit_id: Mapped[int] = mapped_column(sa.BigInteger)
    process_name: Mapped[str] = mapped_column(sa.String(150))
    planned_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    received_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    scrap_output_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    processing_unit_fee: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    total_processing_fee: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    currency: Mapped[str] = mapped_column(sa.String(10), default='CNY', server_default='CNY')
    status: Mapped[SubcontractOrderStatus] = mapped_column(
        sa.String(30),
        default=SubcontractOrderStatus.DRAFT,
        server_default=SubcontractOrderStatus.DRAFT.value,
    )
    requested_delivery_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    closed_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class SubcontractMaterialReq(Base):
    """Company-owned material requirement & vendor-held conservation ledger per subcontract order."""

    __tablename__ = 'erp_subcontract_material_req'
    __table_args__ = (
        sa.ForeignKeyConstraint(['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_req_order'),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_subcontract_req_material'),
        sa.ForeignKeyConstraint(['unit_id'], ['mes_unit.id'], name='fk_subcontract_req_unit'),
        sa.UniqueConstraint('subcontract_order_id', 'line_no', 'deleted', name='uk_erp_subcontract_req_line'),
        {'comment': 'ERP subcontracting material requirements and vendor balances'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    subcontract_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    line_no: Mapped[int] = mapped_column(sa.Integer)
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    unit_id: Mapped[int] = mapped_column(sa.BigInteger)
    material_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    material_name_snapshot: Mapped[str] = mapped_column(sa.String(200))
    required_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    issued_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    consumed_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    returned_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    scrap_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')


class SubcontractIssue(Base):
    """Outbound dispatch of company-owned material to a subcontractor."""

    __tablename__ = 'erp_subcontract_issue'
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_issue_order'
        ),
        sa.ForeignKeyConstraint(['req_id'], ['erp_subcontract_material_req.id'], name='fk_subcontract_issue_req'),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_subcontract_issue_material'),
        sa.ForeignKeyConstraint(['warehouse_id'], ['mes_warehouse.id'], name='fk_subcontract_issue_warehouse'),
        sa.ForeignKeyConstraint(['location_id'], ['mes_location.id'], name='fk_subcontract_issue_location'),
        sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_subcontract_issue_lot'),
        sa.ForeignKeyConstraint(
            ['stock_transaction_id'], ['mes_stock_transaction.id'], name='fk_subcontract_issue_tx'
        ),
        sa.UniqueConstraint('issue_no', 'deleted', name='uk_erp_subcontract_issue_no'),
        {'comment': 'ERP subcontracting material issues'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    issue_no: Mapped[str] = mapped_column(sa.String(100))
    subcontract_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    req_id: Mapped[int] = mapped_column(sa.BigInteger)
    material_id: Mapped[int] = mapped_column(sa.BigInteger)
    warehouse_id: Mapped[int] = mapped_column(sa.BigInteger)
    location_id: Mapped[int] = mapped_column(sa.BigInteger)
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    stock_transaction_id: Mapped[int] = mapped_column(sa.BigInteger)
    lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    lot_no_snapshot: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    operator_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)


class SubcontractReceipt(Base):
    """Inbound receipt of processed goods from a subcontractor with processing fee accrual."""

    __tablename__ = 'erp_subcontract_receipt'
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_receipt_order'
        ),
        sa.ForeignKeyConstraint(['warehouse_id'], ['mes_warehouse.id'], name='fk_subcontract_receipt_warehouse'),
        sa.ForeignKeyConstraint(['location_id'], ['mes_location.id'], name='fk_subcontract_receipt_location'),
        sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_subcontract_receipt_lot'),
        sa.ForeignKeyConstraint(
            ['stock_transaction_id'], ['mes_stock_transaction.id'], name='fk_subcontract_receipt_tx'
        ),
        sa.UniqueConstraint('receipt_no', 'deleted', name='uk_erp_subcontract_receipt_no'),
        {'comment': 'ERP subcontracting receipts'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    receipt_no: Mapped[str] = mapped_column(sa.String(100))
    subcontract_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    warehouse_id: Mapped[int] = mapped_column(sa.BigInteger)
    location_id: Mapped[int] = mapped_column(sa.BigInteger)
    good_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    stock_transaction_id: Mapped[int] = mapped_column(sa.BigInteger)
    scrap_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    processing_fee_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6), default=Decimal('0'), server_default='0')
    lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    lot_no_snapshot: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)
    operator_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)


class SubcontractReturnScrap(Base):
    """Leftover material return or approved process scrap write-off from subcontractor stock."""

    __tablename__ = 'erp_subcontract_return_scrap'
    __table_args__ = (
        sa.ForeignKeyConstraint(['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_rs_order'),
        sa.ForeignKeyConstraint(['req_id'], ['erp_subcontract_material_req.id'], name='fk_subcontract_rs_req'),
        sa.ForeignKeyConstraint(['warehouse_id'], ['mes_warehouse.id'], name='fk_subcontract_rs_warehouse'),
        sa.ForeignKeyConstraint(['location_id'], ['mes_location.id'], name='fk_subcontract_rs_location'),
        sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_subcontract_rs_lot'),
        sa.ForeignKeyConstraint(['stock_transaction_id'], ['mes_stock_transaction.id'], name='fk_subcontract_rs_tx'),
        sa.UniqueConstraint('doc_no', 'deleted', name='uk_erp_subcontract_ret_scrap_no'),
        {'comment': 'ERP subcontracting returns and scrap write-offs'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    doc_no: Mapped[str] = mapped_column(sa.String(100))
    subcontract_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    req_id: Mapped[int] = mapped_column(sa.BigInteger)
    action_type: Mapped[SubcontractReturnScrapType] = mapped_column(sa.String(20))
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    reason: Mapped[str | None] = mapped_column(UniversalText, default=None)
    warehouse_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    location_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    lot_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    lot_no_snapshot: Mapped[str | None] = mapped_column(sa.String(100), default=None)
    stock_transaction_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    operator_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
