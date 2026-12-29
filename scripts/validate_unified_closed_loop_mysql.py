"""Validate true same-transaction closed loop across real legacy services + erp_kernel on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from backend.database.db import async_db_session
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.customer.enums import CustomerType
from backend.plugin.customer.model.customer import Customer
from backend.plugin.erp_kernel.model import KernelUniversalJournal
from backend.plugin.erp_kernel.schema.erp_kernel import BootstrapDiscreteDemoRequest
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as ksvc
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.schema.production import (
    CreateMaterialIssue,
    CreateMaterialReturn,
    CreateProductionReport,
    CreateWorkOrder,
    MaterialIssueLineConfig,
    MaterialReturnLineConfig,
)
from backend.plugin.production.service.production_service import production_service
from backend.plugin.purchasing.enums import PurchaseOrderStatus
from backend.plugin.purchasing.model.purchasing import PurchaseOrder, PurchaseOrderLine
from backend.plugin.purchasing.schema.purchasing import CreateSupplierReceipt, CreateSupplierReceiptLine
from backend.plugin.purchasing.service.purchasing_service import purchasing_service
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.sales.enums import SalesOrderStatus
from backend.plugin.sales.model.sales import SalesOrder, SalesOrderLine
from backend.plugin.sales.schema.sales import CreateShipment, CreateShipmentLine
from backend.plugin.sales.service.sales_service import sales_service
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
    async with async_db_session() as db:
        try:
            async with db.begin():
                boot = await ksvc.bootstrap_discrete_demo(
                    db,
                    BootstrapDiscreteDemoRequest(
                        company_code=f'CL-{suf}',
                        plant_code=f'PL-{suf}',
                        seed_initial_stock=False,
                    ),
                )
                org_id = boot.org.id
                period_id = boot.period.id

                # Master data
                wh_raw = Warehouse(warehouse_code=f'RAW-{suf}', warehouse_name='原料仓', warehouse_type=WarehouseType.RAW_MATERIAL)
                wh_fg = Warehouse(warehouse_code=f'FG-{suf}', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
                unit = UnitOfMeasure(unit_code=f'K{suf}', unit_name='件')
                mcat = MaterialCategory(category_code=f'MC{suf}', category_name='分类')
                scat = SupplierCategory(category_code=f'SC{suf}', category_name='供应商')
                db.add_all([wh_raw, wh_fg, unit, mcat, scat])
                await db.flush()

                a_raw = Area(area_code='A1', area_name='A1', warehouse_id=wh_raw.id)
                a_fg = Area(area_code='A1', area_name='A1', warehouse_id=wh_fg.id)
                db.add_all([a_raw, a_fg])
                await db.flush()

                loc_raw = Location(
                    location_code=f'LR-{suf}', location_name='LR', warehouse_id=wh_raw.id,
                    area_id=a_raw.id, location_type=LocationType.BIN, storage_enabled=True,
                )
                loc_fg = Location(
                    location_code=f'LF-{suf}', location_name='LF', warehouse_id=wh_fg.id,
                    area_id=a_fg.id, location_type=LocationType.BIN, storage_enabled=True,
                )
                rm = Material(
                    material_code=f'RM-{suf}', material_name='铝卷', material_type='RAW_MATERIAL',
                    category_id=mcat.id, base_unit_id=unit.id, purchasable=True,
                )
                fg = Material(
                    material_code=f'FG-{suf}', material_name='顶盖', material_type='FINISHED_GOOD',
                    category_id=mcat.id, base_unit_id=unit.id, producible=True, sellable=True,
                )
                sup = Supplier(
                    supplier_code=f'SUP-{suf}', supplier_name='测试供应商', category_id=scat.id,
                    supplier_type=SupplierType.MATERIAL, company_type=CompanyType.COMPANY,
                )
                cus = Customer(
                    customer_code=f'CUS-{suf}', customer_name='测试客户', customer_type=CustomerType.ENTERPRISE,
                )
                wc = WorkCenter(work_center_code=f'WC-{suf}', work_center_name='冲压')
                op = Operation(operation_code=f'OP-{suf}', operation_name='冲压')
                db.add_all([loc_raw, loc_fg, rm, fg, sup, cus, wc, op])
                await db.flush()

                bom = Bom(
                    bom_code=f'BOM-{suf}', bom_version='V1', product_material_id=fg.id,
                    base_quantity=Decimal('1'), status='ACTIVE', is_default=True,
                )
                routing = Routing(
                    routing_code=f'RT-{suf}', routing_name='工艺', routing_version='V1',
                    product_material_id=fg.id, base_quantity=Decimal('1'), status='ACTIVE', is_default=True,
                )
                db.add_all([bom, routing])
                await db.flush()
                db.add(BomItem(bom_id=bom.id, line_no=1, component_material_id=rm.id, unit_id=unit.id, quantity=Decimal('1')))
                db.add(RoutingOperation(routing_id=routing.id, sequence_no=10, operation_id=op.id, work_center_id=wc.id))
                await db.flush()

                # 1. REAL PurchasingService.create_receipt -> auto-posts 101 to erp_kernel!
                po = PurchaseOrder(
                    purchase_order_no=f'PO-{suf}', supplier_id=sup.id,
                    supplier_code_snapshot=sup.supplier_code, supplier_name_snapshot=sup.supplier_name,
                    status=PurchaseOrderStatus.CONFIRMED,
                )
                db.add(po)
                await db.flush()
                po_line = PurchaseOrderLine(
                    purchase_order_id=po.id, line_no=1, material_id=rm.id, unit_id=unit.id,
                    ordered_quantity=Decimal('100'), material_code_snapshot=rm.material_code,
                    material_name_snapshot=rm.material_name, unit_code_snapshot=unit.unit_code,
                    unit_name_snapshot=unit.unit_name, unit_price=Decimal('20.00'),
                )
                db.add(po_line)
                await db.flush()
                await purchasing_service.create_receipt(
                    db,
                    CreateSupplierReceipt(
                        purchase_order_id=po.id,
                        lines=[
                            CreateSupplierReceiptLine(
                                purchase_order_line_id=po_line.id,
                                warehouse_id=wh_raw.id,
                                location_id=loc_raw.id,
                                quantity=Decimal('100'),
                            )
                        ],
                    ),
                )

                # 2. REAL ProductionService: create -> release -> issue -> start -> report -> return!
                wo = await production_service.create_order(
                    db,
                    CreateWorkOrder(
                        product_material_id=fg.id,
                        bom_id=bom.id,
                        routing_id=routing.id,
                        planned_quantity=Decimal('50'),
                    ),
                )
                await production_service.release_order(db, wo.id)
                issue = await production_service.issue_material(
                    db,
                    CreateMaterialIssue(
                        work_order_id=wo.id,
                        lines=[
                            MaterialIssueLineConfig(
                                requirement_id=wo.requirements[0].id,
                                warehouse_id=wh_raw.id,
                                location_id=loc_raw.id,
                                quantity=Decimal('50'),
                            )
                        ],
                    ),
                )
                await production_service.start_order(db, wo.id)
                await production_service.report_completion(
                    db,
                    CreateProductionReport(
                        work_order_id=wo.id,
                        good_quantity=Decimal('40'),
                        scrap_quantity=Decimal('0'),
                        warehouse_id=wh_fg.id,
                        location_id=loc_fg.id,
                    ),
                )
                # After 40/50 reported, WIP MUST be exactly 10 units (= 200.00) in 5001!
                wip_mid = next(r for r in await ksvc.list_wip_summary(db, org_id) if r.work_order_no == wo.work_order_no)
                assert wip_mid.total_qty == Decimal('10.000000'), f'Expected 10 WIP, got {wip_mid.total_qty}'
                # Return the remaining 10 -> WIP MUST drop to 0 and 5001 MUST drop to 0!
                await production_service.return_material(
                    db,
                    CreateMaterialReturn(
                        work_order_id=wo.id,
                        lines=[
                            MaterialReturnLineConfig(
                                issue_line_id=issue.lines[0].id,
                                quantity=Decimal('10'),
                            )
                        ],
                    ),
                )
                wip_end = next(r for r in await ksvc.list_wip_summary(db, org_id) if r.work_order_no == wo.work_order_no)
                assert wip_end.total_qty == Decimal('0.000000'), f'Expected 0 WIP, got {wip_end.total_qty}'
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

                # 3. REAL SalesService.create_shipment -> auto-posts 601 COGS!
                so = SalesOrder(
                    sales_order_no=f'SO-{suf}', customer_id=cus.id,
                    customer_code_snapshot=cus.customer_code, customer_name_snapshot=cus.customer_name,
                    status=SalesOrderStatus.CONFIRMED,
                )
                db.add(so)
                await db.flush()
                so_line = SalesOrderLine(
                    sales_order_id=so.id, line_no=1, material_id=fg.id, unit_id=unit.id,
                    ordered_quantity=Decimal('25'), material_code_snapshot=fg.material_code,
                    material_name_snapshot=fg.material_name, unit_code_snapshot=unit.unit_code,
                    unit_price=Decimal('35.00'),
                )
                db.add(so_line)
                await db.flush()
                await sales_service.create_shipment(
                    db,
                    CreateShipment(
                        sales_order_id=so.id,
                        lines=[
                            CreateShipmentLine(
                                sales_order_line_id=so_line.id,
                                warehouse_id=wh_fg.id,
                                location_id=loc_fg.id,
                                quantity=Decimal('25'),
                            )
                        ],
                    ),
                )

                tb = await ksvc.trial_balance(db, org_id, period_id)
                bs = await ksvc.balance_sheet(db, org_id, period_id)
                inc = await ksvc.income_statement(db, org_id, period_id)
                assert tb.balanced and tb.difference == Decimal('0')
                assert bs.balanced and bs.difference == Decimal('0')
                assert inc.cost_of_goods_sold == Decimal('500.000000')
                print(
                    f'UNIFIED_CLOSED_LOOP_MYSQL_OK wo={wo.work_order_no} '
                    f'wip_mid={wip_mid.total_qty} wip_end={wip_end.total_qty} '
                    f'cogs={inc.cost_of_goods_sold} tb_balanced={tb.balanced} bs_balanced={bs.balanced}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('UNIFIED_CLOSED_LOOP_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
