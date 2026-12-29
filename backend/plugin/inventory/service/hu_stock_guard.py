"""Protect physically stored cartons without creating a second inventory ledger."""
from decimal import Decimal

from sqlalchemy import select
from backend.common.exception import errors
from backend.plugin.inventory.model import InventoryBalance, StockTransaction
from backend.plugin.material.model import Material
from backend.plugin.production.model import PackagingHandlingUnit, PackagingTask
from backend.plugin.sales.model.hu_shipping import HuShippingPolicy


class HuStockGuard:
    @staticmethod
    async def lock_materials(db, ids):
        rows = (await db.scalars(select(Material).where(Material.id.in_(sorted(set(ids))), Material.deleted == 0)
                                .order_by(Material.id).with_for_update()
                                .execution_options(populate_existing=True))).all()
        return {row.id: row for row in rows}

    @staticmethod
    async def enabled(db, material_id):
        row = await db.scalar(select(HuShippingPolicy).where(HuShippingPolicy.material_id == material_id)
                              .with_for_update().execution_options(populate_existing=True))
        return bool(row and row.required)

    @staticmethod
    async def positions(db, material_id):
        # Locking reads see the latest committed cartons under MySQL REPEATABLE READ.
        rows = (await db.execute(select(PackagingHandlingUnit.quantity, StockTransaction.lot_id,
                                        StockTransaction.warehouse_id, StockTransaction.location_id)
                                 .join(PackagingTask, PackagingTask.id == PackagingHandlingUnit.task_id)
                                 .join(StockTransaction, StockTransaction.id == PackagingTask.stock_transaction_id)
                                 .where(PackagingTask.material_id == material_id, PackagingTask.deleted == 0,
                                        PackagingHandlingUnit.deleted == 0, PackagingHandlingUnit.status == 'STORED',
                                        PackagingHandlingUnit.hu_type != 'PALLET')
                                 .order_by(PackagingTask.id, PackagingHandlingUnit.id).with_for_update())).all()
        totals = {}
        for qty, lot, warehouse, location in rows:
            key = (lot, warehouse, location)
            totals[key] = totals.get(key, Decimal('0')) + qty
        return totals

    @staticmethod
    async def reconcile(db, material_id):
        totals = await HuStockGuard.positions(db, material_id)
        for (lot, warehouse, location), quantity in sorted(totals.items(), key=lambda item: (item[0][1], item[0][2], item[0][0] or 0)):
            balance = await db.scalar(select(InventoryBalance).where(
                InventoryBalance.material_id == material_id, InventoryBalance.lot_id == lot,
                InventoryBalance.warehouse_id == warehouse, InventoryBalance.location_id == location,
                InventoryBalance.deleted == 0).with_for_update().execution_options(populate_existing=True))
            if not balance or balance.quantity < quantity:
                raise errors.ConflictError(msg='HU_STOCK_RECONCILIATION_FAILED')

    @staticmethod
    async def protect_reduction(db, material_id, lot, warehouse, location, next_quantity):
        if await HuStockGuard.enabled(db, material_id):
            protected = (await HuStockGuard.positions(db, material_id)).get((lot, warehouse, location), Decimal('0'))
            if next_quantity < protected:
                raise errors.ConflictError(msg='HU_STOCK_PROTECTED')
