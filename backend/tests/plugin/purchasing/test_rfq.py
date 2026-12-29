from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

@compiles(BigInteger, 'sqlite')
def _render_bigint_sqlite(type_, compiler, **kw):
    return 'INTEGER'


@compiles(LONGTEXT, 'sqlite')
def _render_longtext_sqlite(type_, compiler, **kw):
    return 'TEXT'


from backend.common.enums import PluginLevelType
from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.plugin.core import load_plugin_config
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.purchasing.api.v1.erp.rfq import router as rfq_router
from backend.plugin.purchasing.enums import (
    PurchaseDeliveryPerformanceStatus,
    RfqAwardStatus,
    RfqStatus,
    SupplierQuotationStatus,
)
from backend.plugin.purchasing.model import (
    PurchaseOrder,
    PurchaseOrderDeliveryPerformance,
    PurchaseOrderLine,
    PurchaseRfq,
    PurchaseRfqLine,
    RfqAward,
    RfqPoConversion,
    SupplierQuotation,
    SupplierQuotationLine,
    SupplierReceipt,
    SupplierReceiptLine,
)
from backend.plugin.purchasing.schema.rfq import (
    ConvertAwardToPoInput,
    CreateQuotationInput,
    CreateQuotationLineInput,
    CreateRfqAwardInput,
    CreateRfqInput,
    CreateRfqLineInput,
)
from backend.plugin.purchasing.service.rfq_service import rfq_service
from backend.plugin.quality.enums import (
    SupplierProcurementDecision,
    SupplierQualityGrade,
)
from backend.plugin.quality.model.sqm import (
    SupplierCorrectiveAction,
    SupplierQualityAssessment,
    SupplierQualityPolicy,
)
from backend.plugin.supplier.enums import CompanyType, SupplierQualificationStatus, SupplierType
from backend.plugin.supplier.model.lifecycle import (
    SupplierApprovedMaterial,
    SupplierPpapSubmission,
    SupplierQualificationApplication,
)
from backend.plugin.supplier.model.supplier import Supplier, SupplierCategory, SupplierMaterial
from backend.plugin.validator import validate_plugin_config
from backend.utils.timezone import timezone


class _SyncAsAsyncSession:
    def __init__(self, session: Session) -> None:
        self._s = session

    async def scalar(self, stmt):
        return self._s.scalar(stmt)

    async def scalars(self, stmt):
        return self._s.scalars(stmt)

    async def execute(self, stmt):
        return self._s.execute(stmt)

    async def get(self, model, pk):
        return self._s.get(model, pk)

    def add(self, obj) -> None:
        self._s.add(obj)

    def add_all(self, objs) -> None:
        self._s.add_all(objs)

    async def flush(self) -> None:
        self._s.flush()

    async def refresh(self, obj) -> None:
        self._s.refresh(obj)


@pytest.fixture()
def session() -> Session:
    engine = create_engine('sqlite:///:memory:', future=True)

    @event.listens_for(engine, 'connect')
    def _fk(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA foreign_keys=OFF')
        cursor.close()

    tables = [
        UnitOfMeasure.__table__,
        MaterialCategory.__table__,
        Material.__table__,
        SupplierCategory.__table__,
        Supplier.__table__,
        SupplierMaterial.__table__,
        SupplierQualificationApplication.__table__,
        SupplierPpapSubmission.__table__,
        SupplierApprovedMaterial.__table__,
        SupplierQualityPolicy.__table__,
        SupplierQualityAssessment.__table__,
        SupplierCorrectiveAction.__table__,
        PurchaseOrder.__table__,
        PurchaseOrderLine.__table__,
        SupplierReceipt.__table__,
        SupplierReceiptLine.__table__,
        PurchaseOrderDeliveryPerformance.__table__,
        PurchaseRfq.__table__,
        PurchaseRfqLine.__table__,
        SupplierQuotation.__table__,
        SupplierQuotationLine.__table__,
        RfqAward.__table__,
        RfqPoConversion.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with factory() as sess:
        yield sess
    engine.dispose()


def _seed_base(session: Session):
    now = timezone.now()
    unit_pcs = UnitOfMeasure(unit_code='PCS', unit_name='件')
    unit_box = UnitOfMeasure(unit_code='BOX', unit_name='箱')
    cat = MaterialCategory(category_code='RM', category_name='原料')
    scat = SupplierCategory(category_code='SUP', category_name='供应商')
    session.add_all([unit_pcs, unit_box, cat, scat])
    session.flush()

    mat = Material(
        material_code='CAP-001',
        material_name='壳体毛坯',
        material_type='RAW_MATERIAL',
        category_id=cat.id,
        base_unit_id=unit_pcs.id,
        purchasable=True,
        producible=False,
        sellable=False,
        batch_control=False,
        quality_inspection_required=False,
    )
    sup_a = Supplier(
        supplier_code='SUP-A',
        supplier_name='甲供应商',
        category_id=scat.id,
        supplier_type=SupplierType.MATERIAL,
        company_type=CompanyType.COMPANY,
    )
    sup_b = Supplier(
        supplier_code='SUP-B',
        supplier_name='乙供应商',
        category_id=scat.id,
        supplier_type=SupplierType.MATERIAL,
        company_type=CompanyType.COMPANY,
    )
    session.add_all([mat, sup_a, sup_b])
    session.flush()

    # Seed SQM assessments
    pol_b = SupplierQualityPolicy(supplier_id=sup_b.id)
    session.add(pol_b)
    session.flush()
    session.add(
        SupplierQualityAssessment(
            assessment_no='SQM-B-001',
            supplier_id=sup_b.id,
            policy_id=pol_b.id,
            period_start=now - timedelta(days=90),
            period_end=now,
            assessed_at=now,
            grade=SupplierQualityGrade.A,
            procurement_decision=SupplierProcurementDecision.APPROVED,
            overall_score=Decimal('96.50'),
        )
    )
    # Seed PO + OTIF delivery performance for supplier B (100% OTIF)
    po_hist = PurchaseOrder(
        purchase_order_no='PO-HIST-001',
        supplier_id=sup_b.id,
        supplier_code_snapshot=sup_b.supplier_code,
        supplier_name_snapshot=sup_b.supplier_name,
    )
    session.add(po_hist)
    session.flush()
    pol_line = PurchaseOrderLine(
        purchase_order_id=po_hist.id,
        line_no=1,
        material_id=mat.id,
        unit_id=unit_pcs.id,
        ordered_quantity=Decimal('10'),
        material_code_snapshot=mat.material_code,
        material_name_snapshot=mat.material_name,
        unit_code_snapshot=unit_pcs.unit_code,
        unit_name_snapshot=unit_pcs.unit_name,
    )
    session.add(pol_line)
    session.flush()
    session.add(
        PurchaseOrderDeliveryPerformance(
            supplier_id=sup_b.id,
            purchase_order_id=po_hist.id,
            purchase_order_line_id=pol_line.id,
            material_id=mat.id,
            requested_delivery_at=now - timedelta(days=5),
            effective_delivery_at=now - timedelta(days=5),
            assessed_at=now,
            ordered_quantity=Decimal('10'),
            received_quantity=Decimal('10'),
            on_time=True,
            in_full=True,
            otif_status=PurchaseDeliveryPerformanceStatus.OTIF.value,
        )
    )
    session.flush()
    return unit_pcs, unit_box, mat, sup_a, sup_b


def test_purchasing_rfq_plugin_config_and_routes() -> None:
    cfg = load_plugin_config('purchasing')
    assert validate_plugin_config('purchasing', cfg) == PluginLevelType.extend
    assert cfg['api']['rfq']['prefix'] == '/rfq'
    paths = {route.path for route in rfq_router.routes}
    assert '/{rfq_id}/comparison' in paths
    assert '/{rfq_id}/quotations' in paths
    assert '/{rfq_id}/awards' in paths
    assert '/awards/{award_id}/convert-po' in paths


def test_rfq_normalized_comparison_versions_award_and_split_po_conversion(session: Session) -> None:
    unit_pcs, unit_box, mat, sup_a, sup_b = _seed_base(session)
    db = _SyncAsAsyncSession(session)
    now = timezone.now()

    async def run() -> None:
        with patch.object(rfq_service, '_operator_id', return_value=1):
            rfq = await rfq_service.create_rfq(
                db,
                CreateRfqInput(
                    title='2027 Q1 壳体毛坯寻源',
                    base_currency='CNY',
                    lines=[CreateRfqLineInput(material_id=mat.id, requested_quantity=Decimal('100'))],
                ),
            )
            assert rfq.status == RfqStatus.DRAFT.value
            rfq = await rfq_service.publish_rfq(db, rfq.id)
            assert rfq.status == RfqStatus.OPEN.value
            line_id = rfq.lines[0].id

            # Supplier A: v1 @ 10.00 CNY/PCS -> v2 @ 9.50 CNY/PCS (v1 auto-superseded)
            q_a1 = await rfq_service.submit_quotation(
                db,
                rfq.id,
                CreateQuotationInput(
                    supplier_id=sup_a.id,
                    currency='CNY',
                    exchange_rate=Decimal('1'),
                    valid_until=now + timedelta(days=30),
                    lines=[CreateQuotationLineInput(rfq_line_id=line_id, quote_unit_id=unit_pcs.id, unit_price=Decimal('10.00'))],
                ),
            )
            q_a2 = await rfq_service.submit_quotation(
                db,
                rfq.id,
                CreateQuotationInput(
                    supplier_id=sup_a.id,
                    currency='CNY',
                    exchange_rate=Decimal('1'),
                    valid_until=now + timedelta(days=30),
                    lines=[CreateQuotationLineInput(rfq_line_id=line_id, quote_unit_id=unit_pcs.id, unit_price=Decimal('9.50'))],
                ),
            )
            assert q_a2.version_no == 2
            refreshed_a1 = session.get(SupplierQuotation, q_a1.id)
            assert refreshed_a1.status == SupplierQuotationStatus.SUPERSEDED.value

            # Supplier B: 12.50 USD / BOX (1 BOX = 10 PCS, FX = 7.2) => 9.000000 CNY/PCS
            q_b = await rfq_service.submit_quotation(
                db,
                rfq.id,
                CreateQuotationInput(
                    supplier_id=sup_b.id,
                    currency='USD',
                    exchange_rate=Decimal('7.2'),
                    valid_until=now + timedelta(days=30),
                    lines=[
                        CreateQuotationLineInput(
                            rfq_line_id=line_id,
                            quote_unit_id=unit_box.id,
                            unit_conversion_factor=Decimal('10'),
                            unit_price=Decimal('12.50'),
                            tax_rate=Decimal('0.13'),
                            moq=Decimal('50'),
                            lead_time_days=5,
                        )
                    ],
                ),
            )
            assert q_b.lines[0].normalized_unit_price == Decimal('9.000000')

            matrix = await rfq_service.compare_rfq(db, rfq.id)
            offers = matrix.lines[0].offers
            assert len(offers) == 2  # superseded v1 excluded
            assert offers[0].supplier_id == sup_b.id
            assert offers[0].rank == 1
            assert offers[0].normalized_unit_price == Decimal('9.000000')
            assert offers[0].sqm_score == Decimal('96.50')
            assert offers[0].otif_rate == Decimal('100.00')
            assert offers[1].supplier_id == sup_a.id
            assert offers[1].normalized_unit_price == Decimal('9.500000')

            # Award 100 PCS to Supplier B with immutable snapshot
            award = await rfq_service.award_quote(
                db,
                rfq.id,
                CreateRfqAwardInput(
                    rfq_line_id=line_id,
                    quotation_line_id=offers[0].quotation_line_id,
                    awarded_quantity=Decimal('100'),
                    selection_reason='综合折算最低价且 SQM 96.5 / OTIF 100%',
                ),
            )
            assert award.normalized_unit_price_snapshot == Decimal('9.000000')
            assert award.sqm_score_snapshot == Decimal('96.50')
            assert award.otif_rate_snapshot == Decimal('100.00')

            # Split PO conversion: 60 + 40
            po1_res = await rfq_service.convert_award_to_po(db, award.id, ConvertAwardToPoInput(convert_quantity=Decimal('60')))
            assert po1_res.status == RfqAwardStatus.PARTIALLY_CONVERTED.value
            po1 = session.get(PurchaseOrder, po1_res.last_po_id)
            assert po1.currency == 'USD'
            po1_line = session.scalar(
                __import__('sqlalchemy').select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id == po1.id)
            )
            assert po1_line.ordered_quantity == Decimal('60.000000')
            assert po1_line.unit_price == Decimal('1.250000')

            po2_res = await rfq_service.convert_award_to_po(db, award.id, ConvertAwardToPoInput(convert_quantity=Decimal('40')))
            assert po2_res.status == RfqAwardStatus.CONVERTED.value
            assert len(po2_res.conversions) == 2

            # Over-convert blocked
            with pytest.raises(errors.ConflictError) as exc:
                await rfq_service.convert_award_to_po(db, award.id, ConvertAwardToPoInput(convert_quantity=Decimal('1')))
            assert 'RFQ_CONVERT_EXCEEDS_AWARDED' in str(exc.value.msg)

            rfq_final = await rfq_service.get_rfq(db, rfq.id)
            assert rfq_final.status == RfqStatus.CONVERTED.value

    asyncio.run(run())


def test_rfq_gates_expired_unapproved_moq_and_over_award(session: Session) -> None:
    unit_pcs, _unit_box, mat, sup_a, sup_b = _seed_base(session)
    db = _SyncAsAsyncSession(session)
    now = timezone.now()

    # Enroll Supplier A in lifecycle as DRAFT (unapproved -> must be blocked!)
    session.add(
        SupplierQualificationApplication(
            application_no='QUAL-A-001',
            supplier_id=sup_a.id,
            requested_scope='raw material',
            status=SupplierQualificationStatus.DRAFT,
        )
    )
    session.flush()

    async def run() -> None:
        rfq = await rfq_service.create_rfq(
            db,
            CreateRfqInput(
                title='门禁测试询价单',
                lines=[CreateRfqLineInput(material_id=mat.id, requested_quantity=Decimal('100'))],
            ),
        )
        rfq = await rfq_service.publish_rfq(db, rfq.id)
        line_id = rfq.lines[0].id

        # Unapproved Supplier A quote
        q_a = await rfq_service.submit_quotation(
            db,
            rfq.id,
            CreateQuotationInput(
                supplier_id=sup_a.id,
                valid_until=now + timedelta(days=10),
                lines=[CreateQuotationLineInput(rfq_line_id=line_id, quote_unit_id=unit_pcs.id, unit_price=Decimal('5'))],
            ),
        )
        # Expired Supplier B quote v1
        q_b_exp = await rfq_service.submit_quotation(
            db,
            rfq.id,
            CreateQuotationInput(
                supplier_id=sup_b.id,
                valid_until=now - timedelta(days=1),
                lines=[CreateQuotationLineInput(rfq_line_id=line_id, quote_unit_id=unit_pcs.id, unit_price=Decimal('8'))],
            ),
        )
        with pytest.raises(errors.ConflictError) as exc_exp:
            await rfq_service.award_quote(
                db,
                rfq.id,
                CreateRfqAwardInput(
                    rfq_line_id=line_id,
                    quotation_line_id=q_b_exp.lines[0].id,
                    awarded_quantity=Decimal('50'),
                    selection_reason='尝试定过期报价',
                ),
            )
        assert 'RFQ_QUOTATION_EXPIRED' in str(exc_exp.value.msg)

        # Unapproved supplier flagged ineligible in comparison and blocked from award
        matrix = await rfq_service.compare_rfq(db, rfq.id)
        row_a = next(o for o in matrix.lines[0].offers if o.supplier_id == sup_a.id)
        assert row_a.eligible_for_award is False
        assert 'AVL_NOT_QUALIFIED' in row_a.ineligible_reasons
        with pytest.raises(errors.ConflictError) as exc_avl:
            await rfq_service.award_quote(
                db,
                rfq.id,
                CreateRfqAwardInput(
                    rfq_line_id=line_id,
                    quotation_line_id=q_a.lines[0].id,
                    awarded_quantity=Decimal('50'),
                    selection_reason='尝试定未准入供应商',
                ),
            )
        assert 'SUPPLIER_QUALIFICATION_NOT_APPROVED' in str(exc_avl.value.msg)

        # Valid Supplier B quote v2 with MOQ 60
        q_b_ok = await rfq_service.submit_quotation(
            db,
            rfq.id,
            CreateQuotationInput(
                supplier_id=sup_b.id,
                valid_until=now + timedelta(days=15),
                lines=[
                    CreateQuotationLineInput(
                        rfq_line_id=line_id,
                        quote_unit_id=unit_pcs.id,
                        unit_price=Decimal('8'),
                        moq=Decimal('60'),
                    )
                ],
            ),
        )
        # Below MOQ blocked
        with pytest.raises(errors.ConflictError) as exc_moq:
            await rfq_service.award_quote(
                db,
                rfq.id,
                CreateRfqAwardInput(
                    rfq_line_id=line_id,
                    quotation_line_id=q_b_ok.lines[0].id,
                    awarded_quantity=Decimal('20'),
                    selection_reason='低于MOQ测试',
                ),
            )
        assert 'RFQ_AWARD_BELOW_MOQ' in str(exc_moq.value.msg)

        # Over-award blocked
        with pytest.raises(errors.ConflictError) as exc_over:
            await rfq_service.award_quote(
                db,
                rfq.id,
                CreateRfqAwardInput(
                    rfq_line_id=line_id,
                    quotation_line_id=q_b_ok.lines[0].id,
                    awarded_quantity=Decimal('101'),
                    selection_reason='超需求定点测试',
                ),
            )
        assert 'RFQ_AWARD_EXCEEDS_REQUESTED' in str(exc_over.value.msg)

        # Award validly, then expire the quote before PO conversion -> blocked!
        award = await rfq_service.award_quote(
            db,
            rfq.id,
            CreateRfqAwardInput(
                rfq_line_id=line_id,
                quotation_line_id=q_b_ok.lines[0].id,
                awarded_quantity=Decimal('60'),
                selection_reason='合法定点',
            ),
        )
        q_row = session.get(SupplierQuotation, q_b_ok.id)
        q_row.valid_until = now - timedelta(hours=1)
        session.flush()
        with pytest.raises(errors.ConflictError) as exc_conv_exp:
            await rfq_service.convert_award_to_po(db, award.id, ConvertAwardToPoInput())
        assert 'RFQ_QUOTATION_EXPIRED' in str(exc_conv_exp.value.msg)

    asyncio.run(run())
