from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import Base, TimeZone, UniversalText, id_key
from backend.plugin.production.enums import EsopContentType, EsopDocumentStatus, FaiStatus


class EsopDocument(Base):
    """Version-controlled electronic Standard Operating Procedure (eSOP)."""

    __tablename__ = 'mes_esop_document'
    __table_args__ = (
        sa.ForeignKeyConstraint(['operation_id'], ['mes_operation.id'], name='fk_esop_doc_operation'),
        sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_esop_doc_material'),
        sa.UniqueConstraint('doc_code', 'version', 'deleted', name='uk_mes_esop_doc_ver'),
        sa.Index('idx_mes_esop_scope_status', 'operation_id', 'material_id', 'status'),
        {'comment': 'MES controlled eSOP document versions'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    doc_code: Mapped[str] = mapped_column(sa.String(80))
    doc_title: Mapped[str] = mapped_column(sa.String(200))
    version: Mapped[str] = mapped_column(sa.String(30))
    operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    material_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    content_type: Mapped[EsopContentType] = mapped_column(
        sa.String(20),
        default=EsopContentType.STEP_GUIDE,
        server_default=EsopContentType.STEP_GUIDE.value,
    )
    attachment_url: Mapped[str | None] = mapped_column(sa.String(500), default=None)
    steps_json: Mapped[str | None] = mapped_column(UniversalText, default=None)
    require_confirmation: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.text('1'))
    require_fai: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.text('1'))
    status: Mapped[EsopDocumentStatus] = mapped_column(
        sa.String(20),
        default=EsopDocumentStatus.DRAFT,
        server_default=EsopDocumentStatus.DRAFT.value,
    )
    published_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    published_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class WorkOrderOperationEsop(Base):
    """Immutable eSOP snapshot frozen for a work-order operation upon release."""

    __tablename__ = 'mes_wo_operation_esop'
    __table_args__ = (
        sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_wo_op_esop_order'),
        sa.ForeignKeyConstraint(
            ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_wo_op_esop_operation'
        ),
        sa.ForeignKeyConstraint(['esop_document_id'], ['mes_esop_document.id'], name='fk_wo_op_esop_doc'),
        sa.UniqueConstraint('work_order_operation_id', 'deleted', name='uk_mes_wo_op_esop'),
        {'comment': 'MES frozen eSOP snapshots per work-order operation'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    esop_document_id: Mapped[int] = mapped_column(sa.BigInteger)
    doc_code_snapshot: Mapped[str] = mapped_column(sa.String(80))
    doc_title_snapshot: Mapped[str] = mapped_column(sa.String(200))
    version_snapshot: Mapped[str] = mapped_column(sa.String(30))
    content_type_snapshot: Mapped[str] = mapped_column(sa.String(20))
    frozen_at: Mapped[datetime] = mapped_column(TimeZone)
    attachment_url_snapshot: Mapped[str | None] = mapped_column(sa.String(500), default=None)
    steps_json_snapshot: Mapped[str | None] = mapped_column(UniversalText, default=None)
    require_confirmation_snapshot: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.text('1'))
    require_fai_snapshot: Mapped[bool] = mapped_column(sa.Boolean, default=True, server_default=sa.text('1'))


class EsopConfirmation(Base):
    """Operator acknowledgement trail against a frozen work-order eSOP snapshot."""

    __tablename__ = 'mes_esop_confirmation'
    __table_args__ = (
        sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_esop_confirm_order'),
        sa.ForeignKeyConstraint(
            ['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_esop_confirm_operation'
        ),
        sa.ForeignKeyConstraint(['wo_operation_esop_id'], ['mes_wo_operation_esop.id'], name='fk_esop_confirm_snapshot'),
        sa.UniqueConstraint(
            'work_order_operation_id', 'operator_id', 'wo_operation_esop_id', 'deleted', name='uk_mes_esop_confirm_op'
        ),
        {'comment': 'MES operator eSOP reading confirmations'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    wo_operation_esop_id: Mapped[int] = mapped_column(sa.BigInteger)
    operator_id: Mapped[int] = mapped_column(sa.BigInteger)
    confirmed_at: Mapped[datetime] = mapped_column(TimeZone)
    step_ack_count: Mapped[int] = mapped_column(sa.Integer, default=0, server_default='0')
    remark: Mapped[str | None] = mapped_column(UniversalText, default=None)


class FirstArticleInspection(Base):
    """Work-order operation scoped First Article Inspection (FAI) approval gate."""

    __tablename__ = 'mes_first_article_inspection'
    __table_args__ = (
        sa.ForeignKeyConstraint(['work_order_id'], ['mes_work_order.id'], name='fk_fai_order'),
        sa.ForeignKeyConstraint(['work_order_operation_id'], ['mes_work_order_operation.id'], name='fk_fai_operation'),
        sa.ForeignKeyConstraint(['wo_operation_esop_id'], ['mes_wo_operation_esop.id'], name='fk_fai_esop_snapshot'),
        sa.UniqueConstraint('fai_no', 'deleted', name='uk_mes_fai_no'),
        sa.Index('idx_mes_fai_wo_op_status', 'work_order_id', 'work_order_operation_id', 'status'),
        {'comment': 'MES first article inspection and release records'},
    )

    id: Mapped[id_key] = mapped_column(init=False)
    fai_no: Mapped[str] = mapped_column(sa.String(100))
    work_order_id: Mapped[int] = mapped_column(sa.BigInteger)
    work_order_operation_id: Mapped[int] = mapped_column(sa.BigInteger)
    sample_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(18, 6))
    submitted_by: Mapped[int] = mapped_column(sa.BigInteger)
    submitted_at: Mapped[datetime] = mapped_column(TimeZone)
    wo_operation_esop_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    attempt_no: Mapped[int] = mapped_column(sa.Integer, default=1, server_default='1')
    status: Mapped[FaiStatus] = mapped_column(
        sa.String(20),
        default=FaiStatus.PENDING,
        server_default=FaiStatus.PENDING.value,
    )
    measurements_json: Mapped[str | None] = mapped_column(UniversalText, default=None)
    result_summary: Mapped[str | None] = mapped_column(UniversalText, default=None)
    decided_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    decided_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    decision_reason: Mapped[str | None] = mapped_column(UniversalText, default=None)
    override_by: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)
    override_at: Mapped[datetime | None] = mapped_column(TimeZone, default=None)
    override_reason: Mapped[str | None] = mapped_column(UniversalText, default=None)
