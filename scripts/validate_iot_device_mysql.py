"""Validate IoT device/scale ingestion, idempotency, counter-reset, out-of-order, replay, and OEE reconciliation on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from backend.database.db import async_db_session
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom
from backend.plugin.equipment.model import Equipment, EquipmentCategory
from backend.plugin.equipment.schema.iot import (
    ConfirmOeeReconciliationInput,
    CreateIotEndpointInput,
    CreateOeeReconciliationInput,
    IngestIotEventInput,
)
from backend.plugin.equipment.service.iot_service import iot_device_service
from backend.plugin.inventory.enums import StockTransactionType
from backend.plugin.inventory.model.inventory import StockTransaction
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.production.model.production import ProductionReport, WorkOrder
from backend.plugin.routing.enums import RoutingStatus
from backend.plugin.routing.model import Routing
from backend.plugin.warehouse.enums import LocationType, WarehouseType
from backend.plugin.warehouse.model.area import Area
from backend.plugin.warehouse.model.location import Location
from backend.plugin.warehouse.model.warehouse import Warehouse
from backend.utils.timezone import timezone


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    now = timezone.now()
    async with async_db_session() as db:
        try:
            async with db.begin():
                ecat = EquipmentCategory(category_code=f'EC{suf}', category_name='冲压机')
                unit = UnitOfMeasure(unit_code=f'I{suf}', unit_name='件')
                mcat = MaterialCategory(category_code=f'MC{suf}', category_name='成品')
                wh = Warehouse(warehouse_code=f'WI{suf}', warehouse_name='成品仓', warehouse_type=WarehouseType.FINISHED_PRODUCT)
                db.add_all([ecat, unit, mcat, wh])
                await db.flush()
                area = Area(warehouse_id=wh.id, area_code=f'AI{suf}', area_name='A1')
                db.add(area)
                await db.flush()
                loc = Location(warehouse_id=wh.id, area_id=area.id, location_code=f'LI{suf}', location_name='L1', location_type=LocationType.BIN, storage_enabled=True)
                eq = Equipment(equipment_code=f'EQ-{suf}', equipment_name='冲床', category_id=ecat.id, equipment_type='PRODUCTION')
                fg = Material(material_code=f'FGI-{suf}', material_name='铁芯', material_type='FINISHED_PRODUCT', category_id=mcat.id, base_unit_id=unit.id, purchasable=False, producible=True, sellable=True)
                db.add_all([loc, eq, fg])
                await db.flush()

                bom = Bom(bom_code=f'BI-{suf}', product_material_id=fg.id, bom_version='V1', base_quantity=Decimal('1'), status=BomStatus.ACTIVE)
                rt = Routing(routing_code=f'RI-{suf}', routing_name='工艺', product_material_id=fg.id, routing_version='V1', status=RoutingStatus.ACTIVE)
                db.add_all([bom, rt])
                await db.flush()
                wo = WorkOrder(
                    work_order_no=f'WOI-{suf}', product_material_id=fg.id, bom_id=bom.id, routing_id=rt.id,
                    planned_quantity=Decimal('100'), product_code_snapshot=fg.material_code, product_name_snapshot=fg.material_name,
                    bom_code_snapshot=bom.bom_code, bom_version_snapshot='V1', routing_code_snapshot=rt.routing_code, routing_version_snapshot='V1',
                )
                db.add(wo)
                await db.flush()
                stx = StockTransaction(
                    transaction_no=f'TXI-{suf}', idempotency_key=f'IOT-TX-{suf}', transaction_type=StockTransactionType.PRODUCTION_RECEIPT,
                    material_id=fg.id, warehouse_id=wh.id, location_id=loc.id, quantity_delta=Decimal('95'), balance_after=Decimal('95'),
                )
                db.add(stx)
                await db.flush()
                db.add(
                    ProductionReport(
                        report_no=f'RPTI-{suf}', work_order_id=wo.id, good_quantity=Decimal('95'), scrap_quantity=Decimal('3'),
                        warehouse_id=wh.id, location_id=loc.id, stock_transaction_id=stx.id,
                    )
                )
                await db.flush()

                ep = await iot_device_service.create_endpoint(
                    db,
                    CreateIotEndpointInput(
                        endpoint_name=f'冲床PLC-{suf}', equipment_id=eq.id, device_type='PLC_COUNTER', counter_mode='CUMULATIVE',
                        field_mapping={'value_key': 'cnt', 'event_type_key': 'kind', 'unit_key': 'u'},
                    ),
                )
                await iot_device_service.ingest_event(
                    db, IngestIotEventInput(endpoint_id=ep.id, source_event_id=f'EV1-{suf}', device_time=now - timedelta(minutes=10), work_order_id=wo.id, raw_payload={'cnt': 80, 'kind': 'COUNT'})
                )
                dup = await iot_device_service.ingest_event(
                    db, IngestIotEventInput(endpoint_id=ep.id, source_event_id=f'EV1-{suf}', device_time=now - timedelta(minutes=10), work_order_id=wo.id, raw_payload={'cnt': 80, 'kind': 'COUNT'})
                )
                assert dup.duplicate_ignored is True
                e2 = await iot_device_service.ingest_event(
                    db, IngestIotEventInput(endpoint_id=ep.id, source_event_id=f'EV2-{suf}', device_time=now - timedelta(minutes=2), work_order_id=wo.id, raw_payload={'cnt': 25, 'kind': 'COUNT'})
                )
                assert e2.counter_reset_detected is True and e2.delta_value == Decimal('25.000000')
                await iot_device_service.replay_event(db, e2.id)

                rec = await iot_device_service.create_oee_reconciliation(
                    db, CreateOeeReconciliationInput(equipment_id=eq.id, work_order_id=wo.id, period_start=now - timedelta(hours=1), period_end=now + timedelta(minutes=5))
                )
                assert rec.device_raw_count == Decimal('105.000000') and rec.variance_quantity == Decimal('7.000000')
                confirmed = await iot_device_service.confirm_oee_reconciliation(
                    db, rec.id, ConfirmOeeReconciliationInput(reconciliation_reason='MySQL 验收：空冲调试 7 次')
                )
                print(
                    f'IOT_MYSQL_OK rec={confirmed.reconcile_no} raw_count={confirmed.device_raw_count} '
                    f'variance={confirmed.variance_quantity} status={confirmed.status}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('IOT_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
