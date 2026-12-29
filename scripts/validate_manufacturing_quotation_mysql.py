"""Validate customer manufacturing quotation, versioning, SoD approval, tier SO conversion, and margin lookback on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from backend.database.db import async_db_session
from backend.plugin.inventory.service import inventory_service  # noqa: F401
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom
from backend.plugin.costing.model.costing import CostPeriod, WorkOrderCost
from backend.plugin.customer.enums import CustomerType
from backend.plugin.customer.model import Customer, CustomerCategory
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.model.production import WorkOrder
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Routing
from backend.plugin.sales.schema.quotation import (
    ApproveQuotationInput,
    ConvertQuotationToSoInput,
    CreateManufacturingQuotationInput,
    QuotationTierInput,
)
from backend.plugin.sales.service.quotation_service import (
    ManufacturingQuotationService,
    manufacturing_quotation_service,
)
from backend.utils.timezone import timezone


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    now = timezone.now()
    async with async_db_session() as db:
        try:
            async with db.begin():
                unit = UnitOfMeasure(unit_code=f'M{suf}', unit_name='件')
                mcat = MaterialCategory(category_code=f'QMC{suf}', category_name='成品')
                ccat = CustomerCategory(category_code=f'QCC{suf}', category_name='大客户')
                db.add_all([unit, mcat, ccat])
                await db.flush()
                fg = Material(material_code=f'FGQ-{suf}', material_name='壳体', material_type='FINISHED_PRODUCT', category_id=mcat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True)
                cust = Customer(customer_code=f'CQ-{suf}', customer_name='新能源客户', customer_type=CustomerType.ENTERPRISE, category_id=ccat.id)
                db.add_all([fg, cust])
                await db.flush()

                bom = Bom(bom_code=f'BQ-{suf}', product_material_id=fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE)
                rt = Routing(routing_code=f'RQ-{suf}', routing_name='工艺', product_material_id=fg.id, routing_version='V1', status=RoutingStatus.ACTIVE)
                db.add_all([bom, rt])
                await db.flush()
                wo = WorkOrder(
                    work_order_no=f'WOQ-{suf}', product_material_id=fg.id, bom_id=bom.id, routing_id=rt.id,
                    planned_quantity=Decimal('500'), product_code_snapshot=fg.material_code, product_name_snapshot=fg.material_name,
                    bom_code_snapshot=bom.bom_code, bom_version_snapshot='V1', routing_code_snapshot=rt.routing_code, routing_version_snapshot='V1',
                )
                cp = CostPeriod(period_code=f'CP-{suf}', start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))
                db.add_all([wo, cp])
                await db.flush()
                db.add(
                    WorkOrderCost(
                        period_id=cp.id, work_order_id=wo.id, work_order_no_snapshot=wo.work_order_no,
                        product_material_id=fg.id, product_code_snapshot=fg.material_code, product_name_snapshot=fg.material_name,
                        good_quantity=Decimal('500'), total_cost=Decimal('17500'), unit_cost=Decimal('35.000000'),
                    )
                )
                await db.flush()

                with patch.object(ManufacturingQuotationService, '_operator_id', return_value=1):
                    q = await manufacturing_quotation_service.create_quotation(
                        db,
                        CreateManufacturingQuotationInput(
                            quote_group_code=f'MQ-{suf}',
                            customer_id=cust.id,
                            product_material_id=fg.id,
                            valid_until=now + timedelta(days=30),
                            bom_id=bom.id,
                            routing_id=rt.id,
                            material_unit_cost=Decimal('18'),
                            labor_unit_cost=Decimal('5'),
                            overhead_unit_cost=Decimal('4'),
                            subcontract_unit_cost=Decimal('2'),
                            tooling_amortized_unit_cost=Decimal('1'),
                            tiers=[
                                QuotationTierInput(min_quantity=Decimal('100'), max_quantity=Decimal('499'), quoted_unit_price=Decimal('42')),
                                QuotationTierInput(min_quantity=Decimal('500'), quoted_unit_price=Decimal('40')),
                            ],
                        ),
                    )
                    q = await manufacturing_quotation_service.submit_quotation(db, q.id)
                with patch.object(ManufacturingQuotationService, '_operator_id', return_value=2):
                    q = await manufacturing_quotation_service.approve_quotation(db, q.id, ApproveQuotationInput(approved=True))

                conv = await manufacturing_quotation_service.convert_to_sales_order(
                    db, q.id, ConvertQuotationToSoInput(order_quantity=Decimal('500'))
                )
                lb = await manufacturing_quotation_service.margin_lookback(db, conv.id, actual_work_order_id=wo.id)
                assert conv.sales_order_no is not None
                assert lb.cost_variance == Decimal('2500.000000')
                assert lb.margin_rate_variance_pct == Decimal('-12.50')
                print(
                    f'QUOTATION_MYSQL_OK quote={conv.quote_no} so={conv.sales_order_no} '
                    f'est_margin={lb.estimated_margin_rate} act_margin={lb.actual_margin_rate} var_pp={lb.margin_rate_variance_pct}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('QUOTATION_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
