"""Validate full purchasing RFQ -> multi-version quotes -> normalized comparison -> award -> split PO on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from backend.common.exception import errors
from backend.database.db import async_db_session
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.purchasing.enums import RfqAwardStatus, RfqStatus
from backend.plugin.purchasing.schema.rfq import (
    ConvertAwardToPoInput,
    CreateQuotationInput,
    CreateQuotationLineInput,
    CreateRfqAwardInput,
    CreateRfqInput,
    CreateRfqLineInput,
)
from backend.plugin.purchasing.service.rfq_service import rfq_service
from backend.plugin.supplier.enums import CompanyType, SupplierType
from backend.plugin.supplier.model.supplier import Supplier, SupplierCategory
from backend.utils.timezone import timezone


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    now = timezone.now()
    async with async_db_session() as db:
        try:
            async with db.begin():
                unit_pcs = UnitOfMeasure(unit_code=f'P{suf}', unit_name='件')
                unit_box = UnitOfMeasure(unit_code=f'B{suf}', unit_name='箱')
                cat = MaterialCategory(category_code=f'RM{suf}', category_name='原料')
                scat = SupplierCategory(category_code=f'SP{suf}', category_name='供应商')
                db.add_all([unit_pcs, unit_box, cat, scat])
                await db.flush()

                mat = Material(
                    material_code=f'MAT-RFQ-{suf}',
                    material_name='铁芯冲压件',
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
                    supplier_code=f'RA-{suf}',
                    supplier_name='甲供应商',
                    category_id=scat.id,
                    supplier_type=SupplierType.MATERIAL,
                    company_type=CompanyType.COMPANY,
                )
                sup_b = Supplier(
                    supplier_code=f'RB-{suf}',
                    supplier_name='乙供应商',
                    category_id=scat.id,
                    supplier_type=SupplierType.MATERIAL,
                    company_type=CompanyType.COMPANY,
                )
                db.add_all([mat, sup_a, sup_b])
                await db.flush()

                rfq = await rfq_service.create_rfq(
                    db,
                    CreateRfqInput(
                        title=f'MySQL RFQ 验收 {suf}',
                        base_currency='CNY',
                        lines=[CreateRfqLineInput(material_id=mat.id, requested_quantity=Decimal('100'))],
                    ),
                )
                rfq = await rfq_service.publish_rfq(db, rfq.id)
                line_id = rfq.lines[0].id

                # Supplier A: 10.00 CNY/PCS
                await rfq_service.submit_quotation(
                    db,
                    rfq.id,
                    CreateQuotationInput(
                        supplier_id=sup_a.id,
                        currency='CNY',
                        exchange_rate=Decimal('1'),
                        valid_until=now + timedelta(days=30),
                        lines=[
                            CreateQuotationLineInput(
                                rfq_line_id=line_id,
                                quote_unit_id=unit_pcs.id,
                                unit_price=Decimal('10.00'),
                            )
                        ],
                    ),
                )
                # Supplier B: 12.50 USD/BOX (1 BOX=10 PCS, FX=7.2 => 9.00 CNY/PCS)
                await rfq_service.submit_quotation(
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
                                lead_time_days=5,
                            )
                        ],
                    ),
                )

                matrix = await rfq_service.compare_rfq(db, rfq.id)
                top = matrix.lines[0].offers[0]
                assert top.supplier_id == sup_b.id
                assert top.normalized_unit_price == Decimal('9.000000')
                assert matrix.lines[0].offers[1].normalized_unit_price == Decimal('10.000000')

                award = await rfq_service.award_quote(
                    db,
                    rfq.id,
                    CreateRfqAwardInput(
                        rfq_line_id=line_id,
                        quotation_line_id=top.quotation_line_id,
                        awarded_quantity=Decimal('100'),
                        selection_reason='跨币种单位折算最低价',
                    ),
                )
                po1 = await rfq_service.convert_award_to_po(
                    db, award.id, ConvertAwardToPoInput(convert_quantity=Decimal('60'))
                )
                po2 = await rfq_service.convert_award_to_po(
                    db, award.id, ConvertAwardToPoInput(convert_quantity=Decimal('40'))
                )
                assert po1.status == RfqAwardStatus.PARTIALLY_CONVERTED.value
                assert po2.status == RfqAwardStatus.CONVERTED.value
                try:
                    await rfq_service.convert_award_to_po(
                        db, award.id, ConvertAwardToPoInput(convert_quantity=Decimal('1'))
                    )
                    raise AssertionError('Expected over-conversion to be rejected')
                except errors.ConflictError as exc:
                    assert 'RFQ_CONVERT_EXCEEDS_AWARDED' in str(exc.msg)

                final_rfq = await rfq_service.get_rfq(db, rfq.id)
                assert final_rfq.status == RfqStatus.CONVERTED.value
                print(
                    f'RFQ_MYSQL_OK rfq={final_rfq.rfq_no} po1={po1.last_po_no} '
                    f'po2={po2.last_po_no} norm_price={top.normalized_unit_price}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('RFQ_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
