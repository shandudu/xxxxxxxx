"""Subcontracting closed loop: issue company material -> vendor stock -> receive goods + fee -> return/scrap -> zero-stock close."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.inventory.enums import StockTransactionType
from backend.plugin.inventory.service import inventory_service
from backend.plugin.material.enums import MaterialStatus
from backend.plugin.material.model import Material
from backend.plugin.purchasing.enums import SubcontractOrderStatus, SubcontractReturnScrapType
from backend.plugin.purchasing.model import (
    SubcontractIssue,
    SubcontractMaterialReq,
    SubcontractOrder,
    SubcontractReceipt,
    SubcontractReturnScrap,
)
from backend.plugin.purchasing.schema.subcontract import (
    CreateSubcontractOrder,
    SubcontractIssueDetail,
    SubcontractIssueInput,
    SubcontractOrderDetail,
    SubcontractReceiptDetail,
    SubcontractReceiveInput,
    SubcontractReqDetail,
    SubcontractReturnInput,
    SubcontractReturnScrapDetail,
    SubcontractScrapInput,
    VendorHeldStockRow,
)
from backend.plugin.supplier.enums import CooperationStatus, SupplierStatus
from backend.plugin.supplier.model import Supplier
from backend.plugin.trace.enums import LotSourceType, LotType, QualityStatus
from backend.plugin.trace.model import MaterialLot
from backend.plugin.warehouse.model import Location, Warehouse
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')


def _q(val: Decimal | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _vendor_held(req: SubcontractMaterialReq) -> Decimal:
    return _q(
        Decimal(str(req.issued_quantity))
        - Decimal(str(req.consumed_quantity))
        - Decimal(str(req.returned_quantity))
        - Decimal(str(req.scrap_quantity))
    )


def _enum_val(v) -> str:
    return v.value if hasattr(v, 'value') else str(v)


class SubcontractService:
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
    async def _require_supplier(db: AsyncSession, supplier_id: int) -> Supplier:
        supplier = await db.scalar(select(Supplier).where(Supplier.id == supplier_id, Supplier.deleted == 0))
        if not supplier:
            raise errors.NotFoundError(msg='SUPPLIER_NOT_FOUND')
        if (
            _enum_val(supplier.status) != SupplierStatus.ACTIVE.value
            or _enum_val(supplier.cooperation_status) != CooperationStatus.NORMAL.value
            or not supplier.purchasing_enabled
        ):
            raise errors.ConflictError(msg='SUPPLIER_NOT_PURCHASABLE')
        from backend.plugin.quality.service.sqm_service import sqm_service

        await sqm_service.ensure_supplier_purchasable(db, supplier.id)
        return supplier

    @staticmethod
    async def _validate_wh_loc(db: AsyncSession, warehouse_id: int, location_id: int) -> None:
        wh = await db.scalar(select(Warehouse).where(Warehouse.id == warehouse_id, Warehouse.deleted == 0))
        loc = await db.scalar(select(Location).where(Location.id == location_id, Location.deleted == 0))
        if not wh or not loc:
            raise errors.NotFoundError(msg='SUBCONTRACT_LOCATION_NOT_FOUND')
        if loc.warehouse_id != wh.id:
            raise errors.ConflictError(msg='LOCATION_WAREHOUSE_MISMATCH')

    @staticmethod
    async def _order_detail(db: AsyncSession, order: SubcontractOrder) -> SubcontractOrderDetail:
        reqs = list(
            (
                await db.scalars(
                    select(SubcontractMaterialReq)
                    .where(
                        SubcontractMaterialReq.subcontract_order_id == order.id,
                        SubcontractMaterialReq.deleted == 0,
                    )
                    .order_by(SubcontractMaterialReq.line_no)
                )
            ).all()
        )
        issues = list(
            (
                await db.scalars(
                    select(SubcontractIssue)
                    .where(SubcontractIssue.subcontract_order_id == order.id, SubcontractIssue.deleted == 0)
                    .order_by(SubcontractIssue.id.desc())
                )
            ).all()
        )
        receipts = list(
            (
                await db.scalars(
                    select(SubcontractReceipt)
                    .where(SubcontractReceipt.subcontract_order_id == order.id, SubcontractReceipt.deleted == 0)
                    .order_by(SubcontractReceipt.id.desc())
                )
            ).all()
        )
        ret_scraps = list(
            (
                await db.scalars(
                    select(SubcontractReturnScrap)
                    .where(
                        SubcontractReturnScrap.subcontract_order_id == order.id,
                        SubcontractReturnScrap.deleted == 0,
                    )
                    .order_by(SubcontractReturnScrap.id.desc())
                )
            ).all()
        )
        req_details = []
        for r in reqs:
            d = SubcontractReqDetail.model_validate(r)
            d.vendor_held_quantity = _vendor_held(r)
            req_details.append(d)
        detail = SubcontractOrderDetail.model_validate(order)
        detail.requirements = req_details
        detail.issues = [SubcontractIssueDetail.model_validate(i) for i in issues]
        detail.receipts = [SubcontractReceiptDetail.model_validate(r) for r in receipts]
        detail.return_scraps = [SubcontractReturnScrapDetail.model_validate(x) for x in ret_scraps]
        return detail

    @staticmethod
    async def list_orders(
        db: AsyncSession, supplier_id: int | None = None, status: str | None = None
    ) -> list[SubcontractOrderDetail]:
        stmt = select(SubcontractOrder).where(SubcontractOrder.deleted == 0)
        if supplier_id is not None:
            stmt = stmt.where(SubcontractOrder.supplier_id == supplier_id)
        if status:
            stmt = stmt.where(SubcontractOrder.status == status.strip().upper())
        rows = (await db.scalars(stmt.order_by(SubcontractOrder.id.desc()))).all()
        return [await SubcontractService._order_detail(db, r) for r in rows]

    @staticmethod
    async def get_order(db: AsyncSession, order_id: int) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder).where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
        )
        if not order:
            raise errors.NotFoundError(msg='SUBCONTRACT_ORDER_NOT_FOUND')
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def list_vendor_stock(
        db: AsyncSession, supplier_id: int | None = None
    ) -> list[VendorHeldStockRow]:
        stmt = (
            select(SubcontractMaterialReq, SubcontractOrder)
            .join(SubcontractOrder, SubcontractOrder.id == SubcontractMaterialReq.subcontract_order_id)
            .where(
                SubcontractMaterialReq.deleted == 0,
                SubcontractOrder.deleted == 0,
                SubcontractOrder.status.in_([
                    SubcontractOrderStatus.CONFIRMED.value,
                    SubcontractOrderStatus.IN_PROGRESS.value,
                ]),
            )
        )
        if supplier_id is not None:
            stmt = stmt.where(SubcontractOrder.supplier_id == supplier_id)
        rows = (await db.execute(stmt.order_by(SubcontractOrder.id.desc(), SubcontractMaterialReq.line_no))).all()
        result: list[VendorHeldStockRow] = []
        for req, order in rows:
            held = _vendor_held(req)
            if held <= 0:
                continue
            result.append(
                VendorHeldStockRow(
                    subcontract_order_id=order.id,
                    order_no=order.order_no,
                    supplier_id=order.supplier_id,
                    supplier_code=order.supplier_code_snapshot,
                    supplier_name=order.supplier_name_snapshot,
                    material_code=req.material_code_snapshot,
                    material_name=req.material_name_snapshot,
                    issued_quantity=req.issued_quantity,
                    consumed_quantity=req.consumed_quantity,
                    returned_quantity=req.returned_quantity,
                    scrap_quantity=req.scrap_quantity,
                    vendor_held_quantity=held,
                )
            )
        return result

    @staticmethod
    async def create_order(db: AsyncSession, obj: CreateSubcontractOrder) -> SubcontractOrderDetail:
        supplier = await SubcontractService._require_supplier(db, obj.supplier_id)
        product = await db.scalar(
            select(Material).where(Material.id == obj.product_material_id, Material.deleted == 0)
        )
        if not product or _enum_val(product.status) != MaterialStatus.ACTIVE.value:
            raise errors.ConflictError(msg='SUBCONTRACT_PRODUCT_UNAVAILABLE')

        order_no = (obj.order_no or SubcontractService._doc_no('SUB')).upper()
        dup = await db.scalar(
            select(SubcontractOrder.id).where(SubcontractOrder.order_no == order_no, SubcontractOrder.deleted == 0)
        )
        if dup:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NO_EXISTS')

        order = SubcontractOrder(
            order_no=order_no,
            supplier_id=supplier.id,
            supplier_code_snapshot=supplier.supplier_code,
            supplier_name_snapshot=supplier.supplier_name,
            product_material_id=product.id,
            product_code_snapshot=product.material_code,
            product_name_snapshot=product.material_name,
            unit_id=product.base_unit_id,
            process_name=obj.process_name.strip(),
            planned_quantity=_q(obj.planned_quantity),
            processing_unit_fee=_q(obj.processing_unit_fee),
            currency=obj.currency.strip().upper() or 'CNY',
            requested_delivery_at=obj.requested_delivery_at,
            remark=obj.remark,
        )
        db.add(order)
        await db.flush()

        for line_no, item in enumerate(obj.materials, start=1):
            mat = await db.scalar(select(Material).where(Material.id == item.material_id, Material.deleted == 0))
            if not mat or _enum_val(mat.status) != MaterialStatus.ACTIVE.value:
                raise errors.ConflictError(msg='SUBCONTRACT_MATERIAL_UNAVAILABLE')
            db.add(
                SubcontractMaterialReq(
                    subcontract_order_id=order.id,
                    line_no=line_no,
                    material_id=mat.id,
                    unit_id=mat.base_unit_id,
                    material_code_snapshot=mat.material_code,
                    material_name_snapshot=mat.material_name,
                    required_quantity=_q(item.required_quantity),
                )
            )
        await db.flush()
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def confirm_order(db: AsyncSession, order_id: int) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order:
            raise errors.NotFoundError(msg='SUBCONTRACT_ORDER_NOT_FOUND')
        if _enum_val(order.status) == SubcontractOrderStatus.CONFIRMED.value:
            return await SubcontractService._order_detail(db, order)
        if _enum_val(order.status) != SubcontractOrderStatus.DRAFT.value:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NOT_DRAFT')
        from backend.plugin.purchasing.service.purchasing_service import purchasing_service

        await purchasing_service._require_supplier(db, order.supplier_id)
        order.status = SubcontractOrderStatus.CONFIRMED
        await db.flush()
        from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

        await kernel_auto_sync.on_subcontract_confirmed(db, order)
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def cancel_order(db: AsyncSession, order_id: int) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order:
            raise errors.NotFoundError(msg='SUBCONTRACT_ORDER_NOT_FOUND')
        if _enum_val(order.status) == SubcontractOrderStatus.COMPLETED.value:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_COMPLETED')
        if _enum_val(order.status) == SubcontractOrderStatus.CANCELLED.value:
            return await SubcontractService._order_detail(db, order)
        has_issue = await db.scalar(
            select(SubcontractIssue.id).where(
                SubcontractIssue.subcontract_order_id == order.id, SubcontractIssue.deleted == 0
            )
        )
        has_rcpt = await db.scalar(
            select(SubcontractReceipt.id).where(
                SubcontractReceipt.subcontract_order_id == order.id, SubcontractReceipt.deleted == 0
            )
        )
        if has_issue or has_rcpt:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_HAS_MOVEMENTS')
        order.status = SubcontractOrderStatus.CANCELLED
        await db.flush()
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def issue_material(
        db: AsyncSession, order_id: int, obj: SubcontractIssueInput
    ) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order or _enum_val(order.status) not in (
            SubcontractOrderStatus.CONFIRMED.value,
            SubcontractOrderStatus.IN_PROGRESS.value,
        ):
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NOT_ISSUABLE')
        req = await db.scalar(
            select(SubcontractMaterialReq)
            .where(
                SubcontractMaterialReq.id == obj.req_id,
                SubcontractMaterialReq.subcontract_order_id == order.id,
                SubcontractMaterialReq.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not req:
            raise errors.NotFoundError(msg='SUBCONTRACT_REQ_NOT_FOUND')
        await SubcontractService._validate_wh_loc(db, obj.warehouse_id, obj.location_id)

        lot_no = None
        if obj.lot_id is not None:
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == obj.lot_id, MaterialLot.deleted == 0))
            if not lot or lot.material_id != req.material_id:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_MISMATCH')
            lot_no = lot.lot_no

        issue_no = SubcontractService._doc_no('SCI')
        tx = await inventory_service.post_transaction(
            db,
            idempotency_key=f'SUBCONTRACT_ISSUE:{issue_no}',
            transaction_type=StockTransactionType.ISSUE,
            material_id=req.material_id,
            lot_id=obj.lot_id,
            warehouse_id=obj.warehouse_id,
            location_id=obj.location_id,
            quantity_delta=-_q(obj.quantity),
            reference_type='SUBCONTRACT_ISSUE',
            reference_id=order.id,
            reference_no=issue_no,
            remark=obj.remark,
            operator_id=SubcontractService._operator_id(),
        )
        issue = SubcontractIssue(
            issue_no=issue_no,
            subcontract_order_id=order.id,
            req_id=req.id,
            material_id=req.material_id,
            warehouse_id=obj.warehouse_id,
            location_id=obj.location_id,
            lot_id=obj.lot_id,
            lot_no_snapshot=lot_no,
            quantity=_q(obj.quantity),
            stock_transaction_id=tx.id,
            remark=obj.remark,
            operator_id=SubcontractService._operator_id(),
        )
        db.add(issue)
        req.issued_quantity = _q(Decimal(str(req.issued_quantity)) + _q(obj.quantity))
        order.status = SubcontractOrderStatus.IN_PROGRESS
        await db.flush()

        from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

        await kernel_auto_sync.on_subcontract_issue(db, order, req, issue)
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def receive_goods(
        db: AsyncSession, order_id: int, obj: SubcontractReceiveInput
    ) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order or _enum_val(order.status) not in (
            SubcontractOrderStatus.CONFIRMED.value,
            SubcontractOrderStatus.IN_PROGRESS.value,
        ):
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NOT_RECEIVABLE')
        if _q(Decimal(str(order.received_quantity)) + _q(obj.good_quantity)) > _q(order.planned_quantity):
            raise errors.ConflictError(msg='SUBCONTRACT_RECEIPT_EXCEEDS_PLANNED')
        await SubcontractService._validate_wh_loc(db, obj.warehouse_id, obj.location_id)

        reqs = list(
            (
                await db.scalars(
                    select(SubcontractMaterialReq)
                    .where(
                        SubcontractMaterialReq.subcontract_order_id == order.id,
                        SubcontractMaterialReq.deleted == 0,
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        req_map = {r.id: r for r in reqs}
        explicit_map = {c.req_id: _q(c.consumed_quantity) for c in obj.consumptions}
        for rid in explicit_map:
            if rid not in req_map:
                raise errors.NotFoundError(msg='SUBCONTRACT_REQ_NOT_FOUND')

        ratio = (
            Decimal(str(obj.good_quantity)) / Decimal(str(order.planned_quantity))
            if order.planned_quantity > 0
            else Decimal('0')
        )
        consumed_by_material: dict[str, Decimal] = {}
        for req in reqs:
            held = _vendor_held(req)
            if req.id in explicit_map:
                consume_qty = explicit_map[req.id]
                if consume_qty > held:
                    raise errors.ConflictError(msg='SUBCONTRACT_CONSUMPTION_EXCEEDS_VENDOR_STOCK')
            else:
                consume_qty = _q(min(held, _q(Decimal(str(req.required_quantity)) * ratio)))
            if consume_qty > 0:
                req.consumed_quantity = _q(Decimal(str(req.consumed_quantity)) + consume_qty)
                mcode = req.material_code_snapshot.strip().upper()
                consumed_by_material[mcode] = _q(consumed_by_material.get(mcode, Decimal('0')) + consume_qty)

        lot: MaterialLot | None = None
        if obj.lot_id is not None:
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == obj.lot_id, MaterialLot.deleted == 0))
            if not lot or lot.material_id != order.product_material_id:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_MISMATCH')
        elif obj.lot_no and obj.lot_no.strip():
            lno = obj.lot_no.strip().upper()
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.lot_no == lno, MaterialLot.deleted == 0))
            if lot and lot.material_id != order.product_material_id:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_MISMATCH')
            if not lot:
                product = await db.scalar(
                    select(Material).where(Material.id == order.product_material_id, Material.deleted == 0)
                )
                lot = MaterialLot(
                    lot_no=lno,
                    material_id=order.product_material_id,
                    lot_type=LotType.FINISHED,
                    source_type=LotSourceType.PURCHASE_RECEIPT,
                    source_ref_id=order.id,
                    source_ref_no=order.order_no,
                    quantity=_q(obj.good_quantity),
                    unit_id=order.unit_id,
                    quality_status=(
                        QualityStatus.UNINSPECTED
                        if product and product.quality_inspection_required
                        else QualityStatus.PASS
                    ),
                )
                db.add(lot)
                await db.flush()

        receipt_no = SubcontractService._doc_no('SCR')
        tx = await inventory_service.post_transaction(
            db,
            idempotency_key=f'SUBCONTRACT_RECEIPT:{receipt_no}',
            transaction_type=StockTransactionType.PRODUCTION_RECEIPT,
            material_id=order.product_material_id,
            lot_id=lot.id if lot else None,
            warehouse_id=obj.warehouse_id,
            location_id=obj.location_id,
            quantity_delta=_q(obj.good_quantity),
            reference_type='SUBCONTRACT_RECEIPT',
            reference_id=order.id,
            reference_no=receipt_no,
            remark=obj.remark,
            operator_id=SubcontractService._operator_id(),
        )
        fee_amt = _q(_q(obj.good_quantity) * _q(order.processing_unit_fee))
        receipt = SubcontractReceipt(
            receipt_no=receipt_no,
            subcontract_order_id=order.id,
            warehouse_id=obj.warehouse_id,
            location_id=obj.location_id,
            lot_id=lot.id if lot else None,
            lot_no_snapshot=lot.lot_no if lot else None,
            good_quantity=_q(obj.good_quantity),
            scrap_quantity=_q(obj.scrap_quantity),
            processing_fee_amount=fee_amt,
            stock_transaction_id=tx.id,
            remark=obj.remark,
            operator_id=SubcontractService._operator_id(),
        )
        db.add(receipt)
        order.received_quantity = _q(Decimal(str(order.received_quantity)) + _q(obj.good_quantity))
        order.scrap_output_quantity = _q(Decimal(str(order.scrap_output_quantity)) + _q(obj.scrap_quantity))
        order.total_processing_fee = _q(Decimal(str(order.total_processing_fee)) + fee_amt)
        order.status = SubcontractOrderStatus.IN_PROGRESS
        await db.flush()

        from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

        await kernel_auto_sync.on_subcontract_receipt(
            db, order, receipt, consumed_by_material, lot.lot_no if lot else ''
        )
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def return_material(
        db: AsyncSession, order_id: int, obj: SubcontractReturnInput
    ) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order or _enum_val(order.status) != SubcontractOrderStatus.IN_PROGRESS.value:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NOT_IN_PROGRESS')
        req = await db.scalar(
            select(SubcontractMaterialReq)
            .where(
                SubcontractMaterialReq.id == obj.req_id,
                SubcontractMaterialReq.subcontract_order_id == order.id,
                SubcontractMaterialReq.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not req:
            raise errors.NotFoundError(msg='SUBCONTRACT_REQ_NOT_FOUND')
        if _q(obj.quantity) > _vendor_held(req):
            raise errors.ConflictError(msg='SUBCONTRACT_RETURN_EXCEEDS_VENDOR_STOCK')
        await SubcontractService._validate_wh_loc(db, obj.warehouse_id, obj.location_id)

        mat = await db.scalar(select(Material).where(Material.id == req.material_id, Material.deleted == 0))
        if mat and mat.batch_control and obj.lot_id is None:
            raise errors.RequestError(msg='SUBCONTRACT_LOT_REQUIRED')
        lot_no = None
        if obj.lot_id is not None:
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == obj.lot_id, MaterialLot.deleted == 0))
            if not lot or lot.material_id != req.material_id:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_MISMATCH')
            issued_lot = await db.scalar(
                select(SubcontractIssue.id).where(
                    SubcontractIssue.subcontract_order_id == order.id,
                    SubcontractIssue.req_id == req.id,
                    SubcontractIssue.lot_id == obj.lot_id,
                    SubcontractIssue.deleted == 0,
                )
            )
            if not issued_lot:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_NOT_ISSUED')
            lot_no = lot.lot_no

        doc_no = SubcontractService._doc_no('SCB')
        tx = await inventory_service.post_transaction(
            db,
            idempotency_key=f'SUBCONTRACT_RETURN:{doc_no}',
            transaction_type=StockTransactionType.RETURN,
            material_id=req.material_id,
            lot_id=obj.lot_id,
            warehouse_id=obj.warehouse_id,
            location_id=obj.location_id,
            quantity_delta=_q(obj.quantity),
            reference_type='SUBCONTRACT_RETURN',
            reference_id=order.id,
            reference_no=doc_no,
            remark=obj.reason,
            operator_id=SubcontractService._operator_id(),
        )
        doc = SubcontractReturnScrap(
            doc_no=doc_no,
            subcontract_order_id=order.id,
            req_id=req.id,
            action_type=SubcontractReturnScrapType.RETURN,
            quantity=_q(obj.quantity),
            reason=obj.reason,
            warehouse_id=obj.warehouse_id,
            location_id=obj.location_id,
            lot_id=obj.lot_id,
            lot_no_snapshot=lot_no,
            stock_transaction_id=tx.id,
            operator_id=SubcontractService._operator_id(),
        )
        db.add(doc)
        req.returned_quantity = _q(Decimal(str(req.returned_quantity)) + _q(obj.quantity))
        await db.flush()

        from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

        await kernel_auto_sync.on_subcontract_return(db, order, req, doc)
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def record_scrap(
        db: AsyncSession, order_id: int, obj: SubcontractScrapInput
    ) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order or _enum_val(order.status) != SubcontractOrderStatus.IN_PROGRESS.value:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NOT_IN_PROGRESS')
        req = await db.scalar(
            select(SubcontractMaterialReq)
            .where(
                SubcontractMaterialReq.id == obj.req_id,
                SubcontractMaterialReq.subcontract_order_id == order.id,
                SubcontractMaterialReq.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not req:
            raise errors.NotFoundError(msg='SUBCONTRACT_REQ_NOT_FOUND')
        if _q(obj.quantity) > _vendor_held(req):
            raise errors.ConflictError(msg='SUBCONTRACT_SCRAP_EXCEEDS_VENDOR_STOCK')

        mat = await db.scalar(select(Material).where(Material.id == req.material_id, Material.deleted == 0))
        if mat and mat.batch_control and obj.lot_id is None:
            raise errors.RequestError(msg='SUBCONTRACT_LOT_REQUIRED')
        lot_no = None
        if obj.lot_id is not None:
            lot = await db.scalar(select(MaterialLot).where(MaterialLot.id == obj.lot_id, MaterialLot.deleted == 0))
            if not lot or lot.material_id != req.material_id:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_MISMATCH')
            issued_lot = await db.scalar(
                select(SubcontractIssue.id).where(
                    SubcontractIssue.subcontract_order_id == order.id,
                    SubcontractIssue.req_id == req.id,
                    SubcontractIssue.lot_id == obj.lot_id,
                    SubcontractIssue.deleted == 0,
                )
            )
            if not issued_lot:
                raise errors.ConflictError(msg='SUBCONTRACT_LOT_NOT_ISSUED')
            lot_no = lot.lot_no

        doc = SubcontractReturnScrap(
            doc_no=SubcontractService._doc_no('SCS'),
            subcontract_order_id=order.id,
            req_id=req.id,
            action_type=SubcontractReturnScrapType.SCRAP,
            quantity=_q(obj.quantity),
            reason=obj.reason.strip(),
            lot_id=obj.lot_id,
            lot_no_snapshot=lot_no,
            operator_id=SubcontractService._operator_id(),
        )
        db.add(doc)
        req.scrap_quantity = _q(Decimal(str(req.scrap_quantity)) + _q(obj.quantity))
        await db.flush()

        from backend.plugin.erp_kernel.service.auto_sync_service import kernel_auto_sync

        await kernel_auto_sync.on_subcontract_scrap(db, order, req, doc)
        return await SubcontractService._order_detail(db, order)

    @staticmethod
    async def close_order(db: AsyncSession, order_id: int) -> SubcontractOrderDetail:
        order = await db.scalar(
            select(SubcontractOrder)
            .where(SubcontractOrder.id == order_id, SubcontractOrder.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not order:
            raise errors.NotFoundError(msg='SUBCONTRACT_ORDER_NOT_FOUND')
        if _enum_val(order.status) == SubcontractOrderStatus.COMPLETED.value:
            return await SubcontractService._order_detail(db, order)
        if _enum_val(order.status) != SubcontractOrderStatus.IN_PROGRESS.value:
            raise errors.ConflictError(msg='SUBCONTRACT_ORDER_NOT_IN_PROGRESS')
        reqs = list(
            (
                await db.scalars(
                    select(SubcontractMaterialReq).where(
                        SubcontractMaterialReq.subcontract_order_id == order.id,
                        SubcontractMaterialReq.deleted == 0,
                    )
                )
            ).all()
        )
        for req in reqs:
            if _vendor_held(req) != Decimal('0'):
                raise errors.ConflictError(msg='SUBCONTRACT_VENDOR_STOCK_NOT_ZERO')
        order.status = SubcontractOrderStatus.COMPLETED
        order.closed_at = timezone.now()
        await db.flush()
        return await SubcontractService._order_detail(db, order)


subcontract_service = SubcontractService()
