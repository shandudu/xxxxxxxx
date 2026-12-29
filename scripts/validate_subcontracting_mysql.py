"""Validate full subcontracting closed loop + erp_kernel same-transaction sync on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from backend.database.db import async_db_session
from backend.plugin.erp_kernel.model import KernelUniversalJournal
from backend.plugin.erp_kernel.schema.erp_kernel import BootstrapDiscreteDemoRequest, PostMovementRequest
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as ksvc
from backend.plugin.inventory.model.inventory import InventoryBalance
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.purchasing.enums import SubcontractOrderStatus
from backend.plugin.purchasing.schema.subcontract import (
    CreateSubcontractOrder,
    SubcontractConsumptionInput,
    SubcontractIssueInput,
    SubcontractReceiveInput,
    SubcontractReqInput,
    SubcontractReturnInput,
    SubcontractScrapInput,
)
from backend.plugin.purchasing.service.subcontract_service import subcontract_service
from backend.plugin.supplier.enums import CompanyType, SupplierType
from backend.plugin.supplier.model.supplier import Supplier, SupplierCategory
from backend.plugin.warehouse.enums import LocationType, WarehouseType
from backend.plugin.warehouse.model.area import Area
from backend.plugin.warehouse.model.location import Location
from backend.plugin.warehouse.model.warehouse import Warehouse


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    today = date.today()
    async with async_db_session() as db:
        try:
            async with db.begin():
                boot = await ksvc.bootstrap_discrete_demo(
                    db,
                    BootstrapDiscreteDemoRequest(
                        company_code=f'SC-{suf}', plant_code=f'SP-{suf}', seed_initial_stock=False
                    ),
                )
                org_id = boot.org.id
                period_id = boot.period.id

                wh_raw = Warehouse(warehouse_code=f'SR-{suf}', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
                wh_fg = Warehouse(warehouse_code=f'SF-{suf}', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
                unit = UnitOfMeasure(unit_code=f'S{suf}', unit_name='件')
                mcat = MaterialCategory(category_code=f'SM{suf}', category_name='分类')
                scat = SupplierCategory(category_code=f'SS{suf}', category_name='外协')
                db.add_all([wh_raw, wh_fg, unit, mcat, scat])
                await db.flush()

                a_raw = Area(area_code='A1', area_name='A1', warehouse_id=wh_raw.id)
                a_fg = Area(area_code='A1', area_name='A1', warehouse_id=wh_fg.id)
                db.add_all([a_raw, a_fg])
                await db.flush()

                loc_raw = Location(
                    location_code=f'SLR-{suf}', location_name='LR', warehouse_id=wh_raw.id,
                    area_id=a_raw.id, location_type=LocationType.BIN, storage_enabled=True,
                )
                loc_fg = Location(
                    location_code=f'SLF-{suf}', location_name='LF', warehouse_id=wh_fg.id,
                    area_id=a_fg.id, location_type=LocationType.BIN, storage_enabled=True,
                )
                rm = Material(
                    material_code=f'SRM-{suf}', material_name='毛坯', material_type='RAW_MATERIAL',
                    category_id=mcat.id, base_unit_id=unit.id, purchasable=True,
                )
                fg = Material(
                    material_code=f'SFG-{suf}', material_name='氧化成品', material_type='FINISHED_GOOD',
                    category_id=mcat.id, base_unit_id=unit.id, producible=True,
                )
                sup = Supplier(
                    supplier_code=f'SSUP-{suf}', supplier_name='外协厂', category_id=scat.id,
                    supplier_type=SupplierType.MATERIAL, company_type=CompanyType.COMPANY,
                )
                db.add_all([loc_raw, loc_fg, rm, fg, sup])
                await db.flush()

                db.add(
                    InventoryBalance(
                        balance_key=f'{rm.id}:0:{wh_raw.id}:{loc_raw.id}',
                        material_id=rm.id, lot_id=None, warehouse_id=wh_raw.id,
                        location_id=loc_raw.id, quantity=Decimal('120'),
                    )
                )
                await db.flush()
                sup_loc = next(l for l in await ksvc.list_locations(db, org_id) if l.code == 'VIRT-SUPPLIER')
                from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

                raw_kloc = await kernel_auto_sync._resolve_warehouse_loc(db, org_id, wh_raw.id)
                await ksvc.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=org_id, business_date=today, movement_type_code='101',
                        material_code=rm.material_code, material_name=rm.material_name, valuation_class='RAW',
                        from_location_id=sup_loc.id, to_location_id=raw_kloc.id,
                        quantity=Decimal('120'), unit_cost=Decimal('22.00'), idempotency_key=f'SC-SEED-{suf}',
                    ),
                )

                order = await subcontract_service.create_order(
                    db,
                    CreateSubcontractOrder(
                        supplier_id=sup.id,
                        product_material_id=fg.id,
                        process_name='阳极氧化',
                        planned_quantity=Decimal('100'),
                        processing_unit_fee=Decimal('5.00'),
                        materials=[SubcontractReqInput(material_id=rm.id, required_quantity=Decimal('100'))],
                    ),
                )
                order = await subcontract_service.confirm_order(db, order.id)
                req_id = order.requirements[0].id
                await subcontract_service.issue_material(
                    db, order.id,
                    SubcontractIssueInput(req_id=req_id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('105')),
                )
                await subcontract_service.receive_goods(
                    db, order.id,
                    SubcontractReceiveInput(
                        warehouse_id=wh_fg.id, location_id=loc_fg.id, good_quantity=Decimal('100'),
                        consumptions=[SubcontractConsumptionInput(req_id=req_id, consumed_quantity=Decimal('100'))],
                    ),
                )
                await subcontract_service.return_material(
                    db, order.id,
                    SubcontractReturnInput(req_id=req_id, warehouse_id=wh_raw.id, location_id=loc_raw.id, quantity=Decimal('3')),
                )
                await subcontract_service.record_scrap(
                    db, order.id,
                    SubcontractScrapInput(req_id=req_id, quantity=Decimal('2'), reason='外协挂具正常损耗'),
                )
                closed = await subcontract_service.close_order(db, order.id)
                assert closed.status == SubcontractOrderStatus.COMPLETED.value

                dr_5001, cr_5001 = (
                    await db.execute(
                        select(
                            func.coalesce(func.sum(KernelUniversalJournal.debit_amount), 0),
                            func.coalesce(func.sum(KernelUniversalJournal.credit_amount), 0),
                        ).where(
                            KernelUniversalJournal.org_id == org_id,
                            KernelUniversalJournal.account_code == '5001',
                        )
                    )
                ).one()
                assert Decimal(str(dr_5001)) - Decimal(str(cr_5001)) == Decimal('0.000000')
                fg_bal = next(
                    b
                    for b in await ksvc.list_balances(db, org_id)
                    if b.material_code == fg.material_code and b.location_kind == 'STORAGE'
                )
                assert fg_bal.unit_cost == Decimal('27.000000')
                tb = await ksvc.trial_balance(db, org_id, period_id)
                bs = await ksvc.balance_sheet(db, org_id, period_id)
                assert tb.balanced and bs.balanced
                print(
                    f'SUBCONTRACT_MYSQL_OK order={closed.order_no} fg_cost={fg_bal.unit_cost} '
                    f'tb_balanced={tb.balanced} bs_balanced={bs.balanced}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('SUBCONTRACT_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
