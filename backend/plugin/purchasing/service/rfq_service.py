"""Internal RFQ -> multi-version supplier quotations -> normalized comparison -> award -> PO conversion."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.material.enums import MaterialStatus, UnitStatus
from backend.plugin.material.model import Material, UnitOfMeasure
from backend.plugin.purchasing.enums import (
    PurchaseDeliveryPerformanceStatus,
    RfqAwardStatus,
    RfqStatus,
    SupplierQuotationStatus,
)
from backend.plugin.purchasing.model import (
    PurchaseOrderDeliveryPerformance,
    PurchaseRfq,
    PurchaseRfqLine,
    RfqAward,
    RfqPoConversion,
    SupplierQuotation,
    SupplierQuotationLine,
)
from backend.plugin.purchasing.schema.purchasing import CreatePurchaseOrder, CreatePurchaseOrderLine
from backend.plugin.purchasing.schema.rfq import (
    ConvertAwardToPoInput,
    CreateQuotationInput,
    CreateRfqAwardInput,
    CreateRfqInput,
    RfqAwardDetail,
    RfqComparisonMatrix,
    RfqComparisonOfferRow,
    RfqDetail,
    RfqLineComparisonRow,
    RfqLineDetail,
    RfqPoConversionDetail,
    SupplierQuotationDetail,
    SupplierQuotationLineDetail,
)
from backend.plugin.purchasing.service.purchasing_service import purchasing_service
from backend.plugin.quality.model.sqm import SupplierQualityAssessment
from backend.plugin.supplier.enums import (
    CooperationStatus,
    SupplierAvlStatus,
    SupplierPpapStatus,
    SupplierQualificationStatus,
    SupplierStatus,
)
from backend.plugin.supplier.model import (
    Supplier,
    SupplierApprovedMaterial,
    SupplierPpapSubmission,
    SupplierQualificationApplication,
)
from backend.plugin.supplier.service.lifecycle_service import supplier_lifecycle_service
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')
Q2 = Decimal('0.01')


def _q6(val: Decimal | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _q2(val: Decimal | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q2, rounding=ROUND_HALF_UP)


def _enum_val(v) -> str:
    return v.value if hasattr(v, 'value') else str(v)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.now().tzinfo)
    return dt


class RfqService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            uid = ctx.user_id
            return int(uid) if uid is not None else None
        except (AttributeError, ContextDoesNotExistError, LookupError, TypeError, ValueError):
            return None

    @staticmethod
    def _doc_no(prefix: str) -> str:
        return f'{prefix}-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6].upper()}'

    @staticmethod
    async def _require_rfq(db: AsyncSession, rfq_id: int, *, lock: bool = False) -> PurchaseRfq:
        stmt = select(PurchaseRfq).where(PurchaseRfq.id == rfq_id, PurchaseRfq.deleted == 0)
        if lock:
            stmt = stmt.with_for_update()
        rfq = await db.scalar(stmt)
        if not rfq:
            raise errors.NotFoundError(msg='RFQ_NOT_FOUND')
        return rfq

    @staticmethod
    async def _supplier_metrics(
        db: AsyncSession, supplier_id: int, material_id: int, now: datetime
    ) -> tuple[Decimal | None, str | None, Decimal | None, str]:
        """Return (sqm_score, sqm_grade, otif_rate_pct, avl_status)."""
        assessment = await db.scalar(
            select(SupplierQualityAssessment)
            .where(
                SupplierQualityAssessment.supplier_id == supplier_id,
                SupplierQualityAssessment.deleted == 0,
            )
            .order_by(SupplierQualityAssessment.assessed_at.desc(), SupplierQualityAssessment.id.desc())
            .limit(1)
        )
        sqm_score = _q2(assessment.overall_score) if assessment else None
        sqm_grade = _enum_val(assessment.grade) if assessment else None

        perf_rows = list(
            (
                await db.scalars(
                    select(PurchaseOrderDeliveryPerformance.otif_status).where(
                        PurchaseOrderDeliveryPerformance.supplier_id == supplier_id,
                        PurchaseOrderDeliveryPerformance.deleted == 0,
                        PurchaseOrderDeliveryPerformance.otif_status != PurchaseDeliveryPerformanceStatus.OPEN.value,
                    )
                )
            ).all()
        )
        otif_rate: Decimal | None = None
        if perf_rows:
            otif_count = sum(1 for st in perf_rows if _enum_val(st) == PurchaseDeliveryPerformanceStatus.OTIF.value)
            otif_rate = _q2(Decimal(otif_count) / Decimal(len(perf_rows)) * Decimal('100'))

        lifecycle_exists = await db.scalar(
            select(SupplierQualificationApplication.id)
            .where(
                SupplierQualificationApplication.supplier_id == supplier_id,
                SupplierQualificationApplication.deleted == 0,
            )
            .limit(1)
        )
        if not lifecycle_exists:
            avl_status = 'NOT_ENROLLED'
        else:
            approved_app = await db.scalar(
                select(SupplierQualificationApplication.id)
                .where(
                    SupplierQualificationApplication.supplier_id == supplier_id,
                    SupplierQualificationApplication.status == SupplierQualificationStatus.APPROVED,
                    SupplierQualificationApplication.deleted == 0,
                )
                .limit(1)
            )
            if not approved_app:
                avl_status = 'NOT_QUALIFIED'
            else:
                avl = await db.scalar(
                    select(SupplierApprovedMaterial).where(
                        SupplierApprovedMaterial.supplier_id == supplier_id,
                        SupplierApprovedMaterial.material_id == material_id,
                        SupplierApprovedMaterial.status.in_(
                            (SupplierAvlStatus.APPROVED, SupplierAvlStatus.CONDITIONAL)
                        ),
                        SupplierApprovedMaterial.deleted == 0,
                        or_(SupplierApprovedMaterial.valid_from.is_(None), SupplierApprovedMaterial.valid_from <= now),
                        or_(SupplierApprovedMaterial.valid_until.is_(None), SupplierApprovedMaterial.valid_until >= now),
                    )
                )
                if not avl:
                    avl_status = 'NOT_IN_AVL'
                else:
                    ppap = await db.scalar(
                        select(SupplierPpapSubmission).where(
                            SupplierPpapSubmission.id == avl.ppap_id,
                            SupplierPpapSubmission.status == SupplierPpapStatus.APPROVED,
                            SupplierPpapSubmission.deleted == 0,
                            or_(
                                SupplierPpapSubmission.expires_at.is_(None),
                                SupplierPpapSubmission.expires_at >= now,
                            ),
                        )
                    )
                    avl_status = _enum_val(avl.status) if ppap else 'PPAP_EXPIRED'

        return sqm_score, sqm_grade, otif_rate, avl_status

    @staticmethod
    async def _build_detail(db: AsyncSession, rfq: PurchaseRfq) -> RfqDetail:
        lines = list(
            (
                await db.scalars(
                    select(PurchaseRfqLine)
                    .where(PurchaseRfqLine.rfq_id == rfq.id, PurchaseRfqLine.deleted == 0)
                    .order_by(PurchaseRfqLine.line_no)
                )
            ).all()
        )
        quotes = list(
            (
                await db.scalars(
                    select(SupplierQuotation)
                    .where(SupplierQuotation.rfq_id == rfq.id, SupplierQuotation.deleted == 0)
                    .order_by(SupplierQuotation.supplier_id, SupplierQuotation.version_no.desc())
                )
            ).all()
        )
        quote_ids = [q.id for q in quotes]
        q_lines_by_q: dict[int, list[SupplierQuotationLine]] = {}
        if quote_ids:
            q_lines = (
                await db.scalars(
                    select(SupplierQuotationLine)
                    .where(
                        SupplierQuotationLine.quotation_id.in_(quote_ids),
                        SupplierQuotationLine.deleted == 0,
                    )
                    .order_by(SupplierQuotationLine.id)
                )
            ).all()
            for ql in q_lines:
                q_lines_by_q.setdefault(ql.quotation_id, []).append(ql)

        awards = list(
            (
                await db.scalars(
                    select(RfqAward)
                    .where(RfqAward.rfq_id == rfq.id, RfqAward.deleted == 0)
                    .order_by(RfqAward.id.desc())
                )
            ).all()
        )
        award_ids = [a.id for a in awards]
        conv_by_award: dict[int, list[RfqPoConversion]] = {}
        if award_ids:
            convs = (
                await db.scalars(
                    select(RfqPoConversion)
                    .where(RfqPoConversion.award_id.in_(award_ids), RfqPoConversion.deleted == 0)
                    .order_by(RfqPoConversion.id)
                )
            ).all()
            for c in convs:
                conv_by_award.setdefault(c.award_id, []).append(c)

        detail = RfqDetail.model_validate(rfq)
        detail.lines = [RfqLineDetail.model_validate(line) for line in lines]
        quote_details: list[SupplierQuotationDetail] = []
        for q in quotes:
            qd = SupplierQuotationDetail.model_validate(q)
            qd.lines = [SupplierQuotationLineDetail.model_validate(ql) for ql in q_lines_by_q.get(q.id, [])]
            quote_details.append(qd)
        detail.quotations = quote_details

        award_details: list[RfqAwardDetail] = []
        for a in awards:
            ad = RfqAwardDetail.model_validate(a)
            ad.conversions = [RfqPoConversionDetail.model_validate(c) for c in conv_by_award.get(a.id, [])]
            award_details.append(ad)
        detail.awards = award_details
        return detail

    @staticmethod
    async def list_rfqs(db: AsyncSession, status: str | None = None) -> list[RfqDetail]:
        stmt = select(PurchaseRfq).where(PurchaseRfq.deleted == 0)
        if status:
            stmt = stmt.where(PurchaseRfq.status == status)
        rows = (await db.scalars(stmt.order_by(PurchaseRfq.id.desc()))).all()
        return [await RfqService._build_detail(db, row) for row in rows]

    @staticmethod
    async def get_rfq(db: AsyncSession, rfq_id: int) -> RfqDetail:
        rfq = await RfqService._require_rfq(db, rfq_id)
        return await RfqService._build_detail(db, rfq)

    @staticmethod
    async def create_rfq(db: AsyncSession, obj: CreateRfqInput) -> RfqDetail:
        rfq_no = (obj.rfq_no or RfqService._doc_no('RFQ')).upper()
        exists = await db.scalar(
            select(PurchaseRfq.id).where(PurchaseRfq.rfq_no == rfq_no, PurchaseRfq.deleted == 0)
        )
        if exists:
            raise errors.ConflictError(msg='RFQ_NO_EXISTS')
        rfq = PurchaseRfq(
            rfq_no=rfq_no,
            title=obj.title.strip(),
            base_currency=obj.base_currency.upper(),
            status=RfqStatus.DRAFT,
            source_type=obj.source_type,
            source_ref_no=obj.source_ref_no,
            deadline_at=obj.deadline_at,
            remark=obj.remark,
        )
        rfq.created_by = RfqService._operator_id()
        db.add(rfq)
        await db.flush()
        for line_no, item in enumerate(obj.lines, start=1):
            material = await db.scalar(
                select(Material).where(Material.id == item.material_id, Material.deleted == 0)
            )
            if not material:
                raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
            if _enum_val(material.status) != MaterialStatus.ACTIVE.value or not material.purchasable:
                raise errors.ConflictError(msg='MATERIAL_NOT_PURCHASABLE')
            unit = await db.scalar(
                select(UnitOfMeasure).where(UnitOfMeasure.id == material.base_unit_id, UnitOfMeasure.deleted == 0)
            )
            if not unit or _enum_val(unit.status) != UnitStatus.ACTIVE.value:
                raise errors.ConflictError(msg='MATERIAL_UNIT_UNAVAILABLE')
            db.add(
                PurchaseRfqLine(
                    rfq_id=rfq.id,
                    line_no=line_no,
                    material_id=material.id,
                    unit_id=unit.id,
                    requested_quantity=_q6(item.requested_quantity),
                    material_code_snapshot=material.material_code,
                    material_name_snapshot=material.material_name,
                    unit_code_snapshot=unit.unit_code,
                    unit_name_snapshot=unit.unit_name,
                    target_delivery_at=item.target_delivery_at,
                    remark=item.remark,
                )
            )
        await db.flush()
        return await RfqService._build_detail(db, rfq)

    @staticmethod
    async def publish_rfq(db: AsyncSession, rfq_id: int) -> RfqDetail:
        rfq = await RfqService._require_rfq(db, rfq_id, lock=True)
        if _enum_val(rfq.status) == RfqStatus.OPEN.value:
            return await RfqService._build_detail(db, rfq)
        if _enum_val(rfq.status) != RfqStatus.DRAFT.value:
            raise errors.ConflictError(msg='RFQ_NOT_DRAFT')
        rfq.status = RfqStatus.OPEN
        rfq.updated_by = RfqService._operator_id()
        await db.flush()
        return await RfqService._build_detail(db, rfq)

    @staticmethod
    async def close_rfq(db: AsyncSession, rfq_id: int) -> RfqDetail:
        rfq = await RfqService._require_rfq(db, rfq_id, lock=True)
        if _enum_val(rfq.status) == RfqStatus.CLOSED.value:
            return await RfqService._build_detail(db, rfq)
        if _enum_val(rfq.status) not in (
            RfqStatus.OPEN.value,
            RfqStatus.EVALUATING.value,
            RfqStatus.AWARDED.value,
            RfqStatus.CONVERTED.value,
        ):
            raise errors.ConflictError(msg='RFQ_CANNOT_BE_CLOSED')
        rfq.status = RfqStatus.CLOSED
        rfq.updated_by = RfqService._operator_id()
        await db.flush()
        return await RfqService._build_detail(db, rfq)

    @staticmethod
    async def cancel_rfq(db: AsyncSession, rfq_id: int) -> RfqDetail:
        rfq = await RfqService._require_rfq(db, rfq_id, lock=True)
        if _enum_val(rfq.status) == RfqStatus.CANCELLED.value:
            return await RfqService._build_detail(db, rfq)
        converted = await db.scalar(
            select(func.coalesce(func.sum(PurchaseRfqLine.converted_quantity), 0)).where(
                PurchaseRfqLine.rfq_id == rfq.id, PurchaseRfqLine.deleted == 0
            )
        )
        if Decimal(str(converted or 0)) > Decimal('0'):
            raise errors.ConflictError(msg='RFQ_ALREADY_CONVERTED_TO_PO')
        active_awards = list(
            (
                await db.scalars(
                    select(RfqAward).where(
                        RfqAward.rfq_id == rfq.id,
                        RfqAward.status != RfqAwardStatus.CANCELLED,
                        RfqAward.deleted == 0,
                    )
                )
            ).all()
        )
        for aw in active_awards:
            aw.status = RfqAwardStatus.CANCELLED
        rfq.status = RfqStatus.CANCELLED
        rfq.updated_by = RfqService._operator_id()
        await db.flush()
        return await RfqService._build_detail(db, rfq)

    @staticmethod
    async def submit_quotation(db: AsyncSession, rfq_id: int, obj: CreateQuotationInput) -> SupplierQuotationDetail:
        rfq = await RfqService._require_rfq(db, rfq_id, lock=True)
        if _enum_val(rfq.status) not in (RfqStatus.OPEN.value, RfqStatus.EVALUATING.value):
            raise errors.ConflictError(msg='RFQ_NOT_OPEN_FOR_QUOTATION')
        deadline = _as_aware(rfq.deadline_at) if rfq.deadline_at else None
        if deadline is not None and deadline < timezone.now():
            raise errors.ConflictError(msg='RFQ_DEADLINE_PASSED')
        if obj.currency.upper() == rfq.base_currency.upper() and _q6(obj.exchange_rate) != Decimal('1.000000'):
            raise errors.RequestError(msg='RFQ_BASE_CURRENCY_RATE_INVALID')
        supplier = await db.scalar(
            select(Supplier).where(Supplier.id == obj.supplier_id, Supplier.deleted == 0)
        )
        if not supplier:
            raise errors.NotFoundError(msg='SUPPLIER_NOT_FOUND')

        rfq_line_ids = [item.rfq_line_id for item in obj.lines]
        if len(rfq_line_ids) != len(set(rfq_line_ids)):
            raise errors.RequestError(msg='DUPLICATE_RFQ_LINE_IN_QUOTATION')

        rfq_lines = {
            line.id: line
            for line in (
                await db.scalars(
                    select(PurchaseRfqLine).where(
                        PurchaseRfqLine.rfq_id == rfq.id,
                        PurchaseRfqLine.id.in_(rfq_line_ids),
                        PurchaseRfqLine.deleted == 0,
                    )
                )
            ).all()
        }
        if len(rfq_lines) != len(rfq_line_ids):
            raise errors.NotFoundError(msg='RFQ_LINE_NOT_FOUND')

        prior_quotes = list(
            (
                await db.scalars(
                    select(SupplierQuotation)
                    .where(
                        SupplierQuotation.rfq_id == rfq.id,
                        SupplierQuotation.supplier_id == supplier.id,
                        SupplierQuotation.deleted == 0,
                    )
                    .with_for_update()
                )
            ).all()
        )
        next_version = max((q.version_no for q in prior_quotes), default=0) + 1
        for pq in prior_quotes:
            if _enum_val(pq.status) == SupplierQuotationStatus.SUBMITTED.value:
                pq.status = SupplierQuotationStatus.SUPERSEDED

        now = timezone.now()
        quote = SupplierQuotation(
            quote_no=RfqService._doc_no('SQ'),
            rfq_id=rfq.id,
            supplier_id=supplier.id,
            version_no=next_version,
            supplier_code_snapshot=supplier.supplier_code,
            supplier_name_snapshot=supplier.supplier_name,
            currency=obj.currency.upper(),
            exchange_rate=_q6(obj.exchange_rate),
            valid_from=obj.valid_from or now,
            valid_until=obj.valid_until,
            payment_terms=obj.payment_terms,
            status=SupplierQuotationStatus.SUBMITTED,
            submitted_at=now,
            remark=obj.remark,
        )
        quote.created_by = RfqService._operator_id()
        db.add(quote)
        await db.flush()

        q_line_details: list[SupplierQuotationLineDetail] = []
        for item in obj.lines:
            rline = rfq_lines[item.rfq_line_id]
            quote_unit_id = item.quote_unit_id or rline.unit_id
            if quote_unit_id == rline.unit_id and _q6(item.unit_conversion_factor) != Decimal('1.000000'):
                raise errors.RequestError(msg='RFQ_SAME_UNIT_FACTOR_INVALID')
            unit = await db.scalar(
                select(UnitOfMeasure).where(UnitOfMeasure.id == quote_unit_id, UnitOfMeasure.deleted == 0)
            )
            if not unit:
                raise errors.NotFoundError(msg='QUOTE_UNIT_NOT_FOUND')
            unit_price = _q6(item.unit_price)
            fx = _q6(obj.exchange_rate)
            factor = _q6(item.unit_conversion_factor)
            tax_rate = _q6(item.tax_rate)
            norm_price = _q6(unit_price * fx / factor)
            norm_excl = _q6(norm_price / (Decimal('1') + tax_rate))
            qline = SupplierQuotationLine(
                quotation_id=quote.id,
                rfq_line_id=rline.id,
                material_id=rline.material_id,
                quote_unit_id=unit.id,
                quote_unit_code_snapshot=unit.unit_code,
                unit_conversion_factor=factor,
                unit_price=unit_price,
                tax_rate=tax_rate,
                normalized_unit_price=norm_price,
                normalized_excl_tax_price=norm_excl,
                moq=_q6(item.moq) if item.moq is not None else None,
                lead_time_days=item.lead_time_days,
                remark=item.remark,
            )
            db.add(qline)
            await db.flush()
            q_line_details.append(SupplierQuotationLineDetail.model_validate(qline))

        if _enum_val(rfq.status) == RfqStatus.OPEN.value:
            rfq.status = RfqStatus.EVALUATING
        await db.flush()

        detail = SupplierQuotationDetail.model_validate(quote)
        detail.lines = q_line_details
        return detail

    @staticmethod
    async def compare_rfq(db: AsyncSession, rfq_id: int) -> RfqComparisonMatrix:
        rfq = await RfqService._require_rfq(db, rfq_id)
        now = timezone.now()
        rfq_lines = list(
            (
                await db.scalars(
                    select(PurchaseRfqLine)
                    .where(PurchaseRfqLine.rfq_id == rfq.id, PurchaseRfqLine.deleted == 0)
                    .order_by(PurchaseRfqLine.line_no)
                )
            ).all()
        )
        active_quotes = list(
            (
                await db.scalars(
                    select(SupplierQuotation).where(
                        SupplierQuotation.rfq_id == rfq.id,
                        SupplierQuotation.status == SupplierQuotationStatus.SUBMITTED,
                        SupplierQuotation.deleted == 0,
                    )
                )
            ).all()
        )
        quote_map = {q.id: q for q in active_quotes}
        q_lines_by_rfq_line: dict[int, list[SupplierQuotationLine]] = {}
        if quote_map:
            q_lines = (
                await db.scalars(
                    select(SupplierQuotationLine).where(
                        SupplierQuotationLine.quotation_id.in_(list(quote_map.keys())),
                        SupplierQuotationLine.deleted == 0,
                    )
                )
            ).all()
            for ql in q_lines:
                q_lines_by_rfq_line.setdefault(ql.rfq_line_id, []).append(ql)

        supplier_ids = list({q.supplier_id for q in active_quotes})
        suppliers: dict[int, Supplier] = {}
        if supplier_ids:
            suppliers = {
                s.id: s
                for s in (
                    await db.scalars(
                        select(Supplier).where(Supplier.id.in_(supplier_ids), Supplier.deleted == 0)
                    )
                ).all()
            }

        comparison_lines: list[RfqLineComparisonRow] = []
        for rline in rfq_lines:
            offers: list[RfqComparisonOfferRow] = []
            for ql in q_lines_by_rfq_line.get(rline.id, []):
                quote = quote_map[ql.quotation_id]
                sup = suppliers.get(quote.supplier_id)
                valid_until = _as_aware(quote.valid_until)
                is_expired = valid_until is not None and valid_until < now
                reasons: list[str] = []
                if is_expired:
                    reasons.append('RFQ_QUOTATION_EXPIRED')

                purchasable = False
                if not sup or (
                    _enum_val(sup.status) != SupplierStatus.ACTIVE.value
                    or _enum_val(sup.cooperation_status) != CooperationStatus.NORMAL.value
                    or not sup.purchasing_enabled
                ):
                    reasons.append('SUPPLIER_NOT_PURCHASABLE')
                else:
                    try:
                        await purchasing_service._require_supplier(db, sup.id)
                        purchasable = True
                    except errors.BaseExceptionError as exc:
                        reasons.append(str(exc.msg))

                sqm_score, sqm_grade, otif_rate, avl_status = await RfqService._supplier_metrics(
                    db, quote.supplier_id, rline.material_id, now
                )
                if avl_status not in ('NOT_ENROLLED', 'APPROVED', 'CONDITIONAL'):
                    reasons.append(f'AVL_{avl_status}')

                if ql.moq is not None and Decimal(str(ql.moq)) > Decimal(str(rline.requested_quantity)):
                    reasons.append('RFQ_MOQ_EXCEEDS_REQUESTED')

                eligible = len(reasons) == 0
                offers.append(
                    RfqComparisonOfferRow(
                        quotation_id=quote.id,
                        quotation_line_id=ql.id,
                        quote_no=quote.quote_no,
                        version_no=quote.version_no,
                        supplier_id=quote.supplier_id,
                        supplier_code=quote.supplier_code_snapshot,
                        supplier_name=quote.supplier_name_snapshot,
                        currency=quote.currency,
                        exchange_rate=quote.exchange_rate,
                        quote_unit_code=ql.quote_unit_code_snapshot,
                        unit_conversion_factor=ql.unit_conversion_factor,
                        unit_price=ql.unit_price,
                        tax_rate=ql.tax_rate,
                        normalized_unit_price=ql.normalized_unit_price,
                        normalized_excl_tax_price=ql.normalized_excl_tax_price,
                        moq=ql.moq,
                        lead_time_days=ql.lead_time_days,
                        valid_until=quote.valid_until,
                        is_expired=is_expired,
                        sqm_score=sqm_score,
                        sqm_grade=sqm_grade,
                        otif_rate=otif_rate,
                        avl_status=avl_status,
                        purchasable=purchasable,
                        eligible_for_award=eligible,
                        ineligible_reasons=reasons,
                    )
                )

            offers.sort(key=lambda o: (not o.eligible_for_award, o.normalized_unit_price, o.lead_time_days))
            for idx, offer in enumerate(offers, start=1):
                offer.rank = idx

            comparison_lines.append(
                RfqLineComparisonRow(
                    rfq_line_id=rline.id,
                    line_no=rline.line_no,
                    material_id=rline.material_id,
                    material_code=rline.material_code_snapshot,
                    material_name=rline.material_name_snapshot,
                    unit_code=rline.unit_code_snapshot,
                    requested_quantity=rline.requested_quantity,
                    awarded_quantity=rline.awarded_quantity,
                    converted_quantity=rline.converted_quantity,
                    offers=offers,
                )
            )

        return RfqComparisonMatrix(
            rfq_id=rfq.id,
            rfq_no=rfq.rfq_no,
            title=rfq.title,
            base_currency=rfq.base_currency,
            status=rfq.status,
            lines=comparison_lines,
        )

    @staticmethod
    async def award_quote(db: AsyncSession, rfq_id: int, obj: CreateRfqAwardInput) -> RfqAwardDetail:
        rfq = await RfqService._require_rfq(db, rfq_id, lock=True)
        if _enum_val(rfq.status) not in (
            RfqStatus.OPEN.value,
            RfqStatus.EVALUATING.value,
            RfqStatus.AWARDED.value,
        ):
            raise errors.ConflictError(msg='RFQ_NOT_AWARDABLE')
        reason = obj.selection_reason.strip()
        if not reason:
            raise errors.RequestError(msg='RFQ_SELECTION_REASON_REQUIRED')

        rline = await db.scalar(
            select(PurchaseRfqLine)
            .where(
                PurchaseRfqLine.id == obj.rfq_line_id,
                PurchaseRfqLine.rfq_id == rfq.id,
                PurchaseRfqLine.deleted == 0,
            )
            .with_for_update()
        )
        if not rline:
            raise errors.NotFoundError(msg='RFQ_LINE_NOT_FOUND')

        qline = await db.scalar(
            select(SupplierQuotationLine).where(
                SupplierQuotationLine.id == obj.quotation_line_id,
                SupplierQuotationLine.rfq_line_id == rline.id,
                SupplierQuotationLine.deleted == 0,
            )
        )
        if not qline:
            raise errors.NotFoundError(msg='RFQ_QUOTATION_LINE_NOT_FOUND')

        quote = await db.scalar(
            select(SupplierQuotation).where(
                SupplierQuotation.id == qline.quotation_id,
                SupplierQuotation.rfq_id == rfq.id,
                SupplierQuotation.deleted == 0,
            )
        )
        if not quote or _enum_val(quote.status) != SupplierQuotationStatus.SUBMITTED.value:
            raise errors.ConflictError(msg='RFQ_QUOTATION_NOT_ACTIVE')

        now = timezone.now()
        valid_until = _as_aware(quote.valid_until)
        if valid_until is not None and valid_until < now:
            raise errors.ConflictError(msg='RFQ_QUOTATION_EXPIRED')

        await purchasing_service._require_supplier(db, quote.supplier_id)
        await supplier_lifecycle_service.ensure_supplier_material_approved(db, quote.supplier_id, rline.material_id)

        awarded_qty = _q6(obj.awarded_quantity)
        if qline.moq is not None and awarded_qty < Decimal(str(qline.moq)):
            raise errors.ConflictError(msg='RFQ_AWARD_BELOW_MOQ')

        remaining = _q6(Decimal(str(rline.requested_quantity)) - Decimal(str(rline.awarded_quantity)))
        if awarded_qty > remaining:
            raise errors.ConflictError(msg='RFQ_AWARD_EXCEEDS_REQUESTED')

        sqm_score, _sqm_grade, otif_rate, avl_status = await RfqService._supplier_metrics(
            db, quote.supplier_id, rline.material_id, now
        )
        award = RfqAward(
            award_no=RfqService._doc_no('AWD'),
            rfq_id=rfq.id,
            rfq_line_id=rline.id,
            quotation_id=quote.id,
            quotation_line_id=qline.id,
            supplier_id=quote.supplier_id,
            supplier_code_snapshot=quote.supplier_code_snapshot,
            supplier_name_snapshot=quote.supplier_name_snapshot,
            material_id=rline.material_id,
            awarded_quantity=awarded_qty,
            currency_snapshot=quote.currency,
            exchange_rate_snapshot=quote.exchange_rate,
            unit_conversion_factor_snapshot=qline.unit_conversion_factor,
            unit_price_snapshot=qline.unit_price,
            tax_rate_snapshot=qline.tax_rate,
            normalized_unit_price_snapshot=qline.normalized_unit_price,
            lead_time_days_snapshot=qline.lead_time_days,
            selection_reason=reason,
            sqm_score_snapshot=sqm_score,
            otif_rate_snapshot=otif_rate,
            avl_status_snapshot=avl_status,
            status=RfqAwardStatus.AWARDED,
            awarded_by=RfqService._operator_id(),
            awarded_at=now,
        )
        db.add(award)
        rline.awarded_quantity = _q6(Decimal(str(rline.awarded_quantity)) + awarded_qty)
        await db.flush()

        all_lines = (
            await db.scalars(
                select(PurchaseRfqLine).where(PurchaseRfqLine.rfq_id == rfq.id, PurchaseRfqLine.deleted == 0)
            )
        ).all()
        if all(Decimal(str(ln.awarded_quantity)) >= Decimal(str(ln.requested_quantity)) for ln in all_lines):
            rfq.status = RfqStatus.AWARDED
        await db.flush()
        return RfqAwardDetail.model_validate(award)

    @staticmethod
    async def convert_award_to_po(db: AsyncSession, award_id: int, obj: ConvertAwardToPoInput) -> RfqAwardDetail:
        award = await db.scalar(
            select(RfqAward).where(RfqAward.id == award_id, RfqAward.deleted == 0).with_for_update()
        )
        if not award:
            raise errors.NotFoundError(msg='RFQ_AWARD_NOT_FOUND')
        if _enum_val(award.status) == RfqAwardStatus.CANCELLED.value:
            raise errors.ConflictError(msg='RFQ_AWARD_CANCELLED')

        rfq = await RfqService._require_rfq(db, award.rfq_id, lock=True)
        if _enum_val(rfq.status) in (RfqStatus.CANCELLED.value, RfqStatus.CLOSED.value):
            raise errors.ConflictError(msg='RFQ_NOT_CONVERTIBLE')
        rline = await db.scalar(
            select(PurchaseRfqLine)
            .where(PurchaseRfqLine.id == award.rfq_line_id, PurchaseRfqLine.deleted == 0)
            .with_for_update()
        )
        if not rline:
            raise errors.NotFoundError(msg='RFQ_LINE_NOT_FOUND')

        remaining = _q6(Decimal(str(award.awarded_quantity)) - Decimal(str(award.converted_quantity)))
        convert_qty = _q6(obj.convert_quantity) if obj.convert_quantity is not None else remaining
        if convert_qty <= Decimal('0') or convert_qty > remaining:
            raise errors.ConflictError(msg='RFQ_CONVERT_EXCEEDS_AWARDED')

        quote = await db.scalar(
            select(SupplierQuotation).where(
                SupplierQuotation.id == award.quotation_id, SupplierQuotation.deleted == 0
            )
        )
        now = timezone.now()
        valid_until = _as_aware(quote.valid_until) if quote else None
        if not quote or (valid_until is not None and valid_until < now):
            raise errors.ConflictError(msg='RFQ_QUOTATION_EXPIRED')

        await purchasing_service._require_supplier(db, award.supplier_id)
        await supplier_lifecycle_service.ensure_supplier_material_approved(db, award.supplier_id, award.material_id)

        po_unit_price = _q6(
            Decimal(str(award.unit_price_snapshot)) / Decimal(str(award.unit_conversion_factor_snapshot))
        )
        po_remark = f'RFQ:{rfq.rfq_no} AWARD:{award.award_no}'
        if obj.remark:
            po_remark = f'{po_remark} | {obj.remark}'
        po = await purchasing_service.create_order(
            db,
            CreatePurchaseOrder(
                supplier_id=award.supplier_id,
                currency=award.currency_snapshot,
                remark=po_remark,
                lines=[
                    CreatePurchaseOrderLine(
                        material_id=award.material_id,
                        ordered_quantity=convert_qty,
                        unit_price=po_unit_price,
                        requested_delivery_at=obj.requested_delivery_at or rline.target_delivery_at,
                        remark=award.selection_reason,
                    )
                ],
            ),
        )
        po_line = po.lines[0]
        db.add(
            RfqPoConversion(
                award_id=award.id,
                purchase_order_id=po.id,
                purchase_order_no=po.purchase_order_no,
                purchase_order_line_id=po_line.id,
                converted_quantity=convert_qty,
                unit_price_snapshot=po_unit_price,
                currency_snapshot=award.currency_snapshot,
                converted_by=RfqService._operator_id(),
                converted_at=now,
            )
        )
        award.converted_quantity = _q6(Decimal(str(award.converted_quantity)) + convert_qty)
        award.last_po_id = po.id
        award.last_po_no = po.purchase_order_no
        award.status = (
            RfqAwardStatus.CONVERTED
            if Decimal(str(award.converted_quantity)) >= Decimal(str(award.awarded_quantity))
            else RfqAwardStatus.PARTIALLY_CONVERTED
        )
        rline.converted_quantity = _q6(Decimal(str(rline.converted_quantity)) + convert_qty)
        await db.flush()

        all_lines = (
            await db.scalars(
                select(PurchaseRfqLine).where(PurchaseRfqLine.rfq_id == rfq.id, PurchaseRfqLine.deleted == 0)
            )
        ).all()
        if all(Decimal(str(ln.converted_quantity)) >= Decimal(str(ln.requested_quantity)) for ln in all_lines):
            rfq.status = RfqStatus.CONVERTED
        await db.flush()

        convs = (
            await db.scalars(
                select(RfqPoConversion)
                .where(RfqPoConversion.award_id == award.id, RfqPoConversion.deleted == 0)
                .order_by(RfqPoConversion.id)
            )
        ).all()
        detail = RfqAwardDetail.model_validate(award)
        detail.conversions = [RfqPoConversionDetail.model_validate(c) for c in convs]
        return detail


rfq_service = RfqService()
