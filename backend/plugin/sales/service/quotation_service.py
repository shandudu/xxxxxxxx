"""Customer-side versioned manufacturing quotation, BOM/routing cost snapshot, SO conversion, and actual margin lookback."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.customer.model import Customer
from backend.plugin.material.model import Material
from backend.plugin.routing.model import Routing, RoutingOperation
from backend.plugin.sales.model.quotation import ManufacturingQuotation, ManufacturingQuotationTier
from backend.plugin.sales.model.sales import Shipment
from backend.plugin.sales.schema.quotation import (
    ApproveQuotationInput,
    ConvertQuotationToSoInput,
    CreateManufacturingQuotationInput,
    ManufacturingQuotationDetail,
    QuotationMarginLookbackReport,
    QuotationTierDetail,
)
from backend.plugin.sales.schema.sales import CreateSalesOrder, CreateSalesOrderLine
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')
Q4 = Decimal('0.0001')
Q2 = Decimal('0.01')
ZERO = Decimal('0')


def _q6(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _q4(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q4, rounding=ROUND_HALF_UP)


def _q2(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q2, rounding=ROUND_HALF_UP)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.now().tzinfo)
    return dt


class ManufacturingQuotationService:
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
    async def _require_quote(
        db: AsyncSession, quote_id: int, *, lock: bool = False
    ) -> ManufacturingQuotation:
        stmt = select(ManufacturingQuotation).where(
            ManufacturingQuotation.id == quote_id, ManufacturingQuotation.deleted == 0
        )
        if lock:
            stmt = stmt.with_for_update()
        row = await db.scalar(stmt)
        if not row:
            raise errors.NotFoundError(msg='QUOTATION_NOT_FOUND')
        return row

    @staticmethod
    async def _detail(db: AsyncSession, quote: ManufacturingQuotation) -> ManufacturingQuotationDetail:
        tiers = (
            await db.scalars(
                select(ManufacturingQuotationTier)
                .where(
                    ManufacturingQuotationTier.quotation_id == quote.id,
                    ManufacturingQuotationTier.deleted == 0,
                )
                .order_by(ManufacturingQuotationTier.tier_no)
            )
        ).all()
        d = ManufacturingQuotationDetail.model_validate(quote)
        d.tiers = [QuotationTierDetail.model_validate(t) for t in tiers]
        return d

    @staticmethod
    async def list_quotations(
        db: AsyncSession, customer_id: int | None = None, status: str | None = None
    ) -> list[ManufacturingQuotationDetail]:
        stmt = select(ManufacturingQuotation).where(ManufacturingQuotation.deleted == 0)
        if customer_id is not None:
            stmt = stmt.where(ManufacturingQuotation.customer_id == customer_id)
        if status:
            stmt = stmt.where(ManufacturingQuotation.status == status)
        rows = (await db.scalars(stmt.order_by(ManufacturingQuotation.id.desc()))).all()
        return [await ManufacturingQuotationService._detail(db, r) for r in rows]

    @staticmethod
    async def get_quotation(db: AsyncSession, quote_id: int) -> ManufacturingQuotationDetail:
        q = await ManufacturingQuotationService._require_quote(db, quote_id)
        return await ManufacturingQuotationService._detail(db, q)

    @staticmethod
    async def _build_snapshot(
        db: AsyncSession, product_id: int, bom_id: int | None, routing_id: int | None
    ) -> tuple[Bom | None, Routing | None, dict]:
        snapshot: dict = {'bom_items': [], 'routing_operations': []}
        bom = None
        if bom_id is not None:
            bom = await db.scalar(select(Bom).where(Bom.id == bom_id, Bom.deleted == 0))
            if not bom or bom.product_material_id != product_id:
                raise errors.ConflictError(msg='QUOTATION_BOM_PRODUCT_MISMATCH')
            items = (
                await db.scalars(
                    select(BomItem)
                    .where(BomItem.bom_id == bom.id, BomItem.deleted == 0)
                    .order_by(BomItem.line_no)
                )
            ).all()
            snapshot['bom_code'] = bom.bom_code
            snapshot['bom_version'] = bom.bom_version
            snapshot['bom_items'] = [
                {
                    'line_no': it.line_no,
                    'component_material_id': it.component_material_id,
                    'quantity': str(it.quantity),
                    'loss_rate': str(it.loss_rate),
                }
                for it in items
            ]
        routing = None
        if routing_id is not None:
            routing = await db.scalar(select(Routing).where(Routing.id == routing_id, Routing.deleted == 0))
            if not routing or routing.product_material_id != product_id:
                raise errors.ConflictError(msg='QUOTATION_ROUTING_PRODUCT_MISMATCH')
            ops = (
                await db.scalars(
                    select(RoutingOperation)
                    .where(RoutingOperation.routing_id == routing.id, RoutingOperation.deleted == 0)
                    .order_by(RoutingOperation.sequence_no)
                )
            ).all()
            snapshot['routing_code'] = routing.routing_code
            snapshot['routing_version'] = routing.routing_version
            snapshot['routing_operations'] = [
                {
                    'sequence_no': op.sequence_no,
                    'operation_id': op.operation_id,
                    'operation_name': op.operation_name_snapshot,
                }
                for op in ops
            ]
        return bom, routing, snapshot

    @staticmethod
    async def create_quotation(
        db: AsyncSession, obj: CreateManufacturingQuotationInput
    ) -> ManufacturingQuotationDetail:
        customer = await db.scalar(
            select(Customer).where(Customer.id == obj.customer_id, Customer.deleted == 0)
        )
        if not customer:
            raise errors.NotFoundError(msg='CUSTOMER_NOT_FOUND')
        product = await db.scalar(
            select(Material).where(Material.id == obj.product_material_id, Material.deleted == 0)
        )
        if not product:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')

        bom, routing, snapshot = await ManufacturingQuotationService._build_snapshot(
            db, product.id, obj.bom_id, obj.routing_id
        )

        group_code = (obj.quote_group_code or ManufacturingQuotationService._doc_no('MQG')).upper()
        prior_quotes = list(
            (
                await db.scalars(
                    select(ManufacturingQuotation)
                    .where(
                        ManufacturingQuotation.quote_group_code == group_code,
                        ManufacturingQuotation.deleted == 0,
                    )
                    .with_for_update()
                )
            ).all()
        )
        for p in prior_quotes:
            if p.customer_id != customer.id or p.product_material_id != product.id:
                raise errors.ConflictError(msg='QUOTATION_GROUP_SCOPE_MISMATCH')
        version_no = max((p.version_no for p in prior_quotes), default=0) + 1
        for p in prior_quotes:
            if p.status in ('DRAFT', 'SUBMITTED', 'APPROVED'):
                p.status = 'SUPERSEDED'

        est_total = _q6(
            Decimal(str(obj.material_unit_cost))
            + Decimal(str(obj.labor_unit_cost))
            + Decimal(str(obj.overhead_unit_cost))
            + Decimal(str(obj.subcontract_unit_cost))
            + Decimal(str(obj.tooling_amortized_unit_cost))
        )

        quote = ManufacturingQuotation(
            quote_no=f'{group_code}-V{version_no}',
            quote_group_code=group_code,
            version_no=version_no,
            customer_id=customer.id,
            customer_code_snapshot=customer.customer_code,
            customer_name_snapshot=customer.customer_name,
            product_material_id=product.id,
            product_code_snapshot=product.material_code,
            product_name_snapshot=product.material_name,
            valid_until=obj.valid_until,
            currency=obj.currency.upper(),
            bom_id=bom.id if bom else None,
            bom_version_snapshot=bom.bom_version if bom else None,
            routing_id=routing.id if routing else None,
            routing_version_snapshot=routing.routing_version if routing else None,
            material_unit_cost=_q6(obj.material_unit_cost),
            labor_unit_cost=_q6(obj.labor_unit_cost),
            overhead_unit_cost=_q6(obj.overhead_unit_cost),
            subcontract_unit_cost=_q6(obj.subcontract_unit_cost),
            tooling_amortized_unit_cost=_q6(obj.tooling_amortized_unit_cost),
            estimated_total_unit_cost=est_total,
            target_margin_rate=_q6(obj.target_margin_rate),
            bom_routing_snapshot=snapshot,
            status='DRAFT',
            remark=obj.remark,
        )
        quote.created_by = ManufacturingQuotationService._operator_id()
        db.add(quote)
        await db.flush()

        base_target_price = (
            _q6(est_total / (Decimal('1') - Decimal(str(obj.target_margin_rate))))
            if est_total > ZERO
            else Decimal('1.000000')
        )
        sorted_tiers = sorted(obj.tiers, key=lambda t: t.min_quantity)
        prev_max: Decimal | None = None
        for idx, t in enumerate(sorted_tiers, start=1):
            if t.max_quantity is not None and t.max_quantity < t.min_quantity:
                raise errors.RequestError(msg='QUOTATION_TIER_RANGE_INVALID')
            if idx > 1 and (prev_max is None or Decimal(str(t.min_quantity)) <= prev_max):
                raise errors.RequestError(msg='QUOTATION_TIER_OVERLAP')
            prev_max = Decimal(str(t.max_quantity)) if t.max_quantity is not None else None
            price = (
                _q6(t.quoted_unit_price)
                if t.quoted_unit_price is not None
                else _q6(base_target_price * (Decimal('1') - Decimal(str(t.discount_rate))))
            )
            margin_rate = (
                _q6((price - est_total) / price) if price > ZERO else ZERO
            )
            db.add(
                ManufacturingQuotationTier(
                    quotation_id=quote.id,
                    tier_no=idx,
                    min_quantity=_q6(t.min_quantity),
                    max_quantity=_q6(t.max_quantity) if t.max_quantity is not None else None,
                    discount_rate=_q6(t.discount_rate),
                    quoted_unit_price=price,
                    estimated_unit_cost=est_total,
                    estimated_margin_rate=margin_rate,
                    lead_time_days=t.lead_time_days,
                )
            )
        await db.flush()
        return await ManufacturingQuotationService._detail(db, quote)

    @staticmethod
    async def submit_quotation(db: AsyncSession, quote_id: int) -> ManufacturingQuotationDetail:
        quote = await ManufacturingQuotationService._require_quote(db, quote_id, lock=True)
        if quote.status not in ('DRAFT', 'REJECTED'):
            raise errors.ConflictError(msg='QUOTATION_NOT_SUBMITTABLE')
        quote.status = 'SUBMITTED'
        quote.submitted_by = ManufacturingQuotationService._operator_id()
        quote.submitted_at = timezone.now()
        await db.flush()
        return await ManufacturingQuotationService._detail(db, quote)

    @staticmethod
    async def approve_quotation(
        db: AsyncSession, quote_id: int, obj: ApproveQuotationInput
    ) -> ManufacturingQuotationDetail:
        quote = await ManufacturingQuotationService._require_quote(db, quote_id, lock=True)
        if quote.status != 'SUBMITTED':
            raise errors.ConflictError(msg='QUOTATION_NOT_SUBMITTED')
        op_id = ManufacturingQuotationService._operator_id()
        if op_id is not None and (
            (quote.submitted_by is not None and quote.submitted_by == op_id)
            or (quote.created_by is not None and quote.created_by == op_id)
        ):
            raise errors.ConflictError(msg='QUOTATION_APPROVAL_SOD_VIOLATION')
        quote.status = 'APPROVED' if obj.approved else 'REJECTED'
        quote.approved_by = op_id
        quote.approved_at = timezone.now()
        quote.approval_notes = obj.notes
        await db.flush()
        return await ManufacturingQuotationService._detail(db, quote)

    @staticmethod
    async def convert_to_sales_order(
        db: AsyncSession, quote_id: int, obj: ConvertQuotationToSoInput
    ) -> ManufacturingQuotationDetail:
        quote = await ManufacturingQuotationService._require_quote(db, quote_id, lock=True)
        if quote.status != 'APPROVED':
            raise errors.ConflictError(msg='QUOTATION_NOT_APPROVED')
        if quote.sales_order_id is not None:
            raise errors.ConflictError(msg='QUOTATION_ALREADY_CONVERTED')

        now = timezone.now()
        valid_until = _as_aware(quote.valid_until)
        if valid_until is not None and valid_until < now:
            raise errors.ConflictError(msg='QUOTATION_EXPIRED')

        tiers = list(
            (
                await db.scalars(
                    select(ManufacturingQuotationTier)
                    .where(
                        ManufacturingQuotationTier.quotation_id == quote.id,
                        ManufacturingQuotationTier.deleted == 0,
                    )
                    .order_by(ManufacturingQuotationTier.min_quantity.desc())
                )
            ).all()
        )
        qty = _q6(obj.order_quantity)
        matched_tier = None
        for t in tiers:
            if qty >= Decimal(str(t.min_quantity)) and (
                t.max_quantity is None or qty <= Decimal(str(t.max_quantity))
            ):
                matched_tier = t
                break
        if matched_tier is None:
            raise errors.ConflictError(msg='QUOTATION_QUANTITY_TIER_NOT_MATCHED')

        so_remark = f'QUOTE:{quote.quote_no}'
        if obj.remark:
            so_remark = f'{so_remark} | {obj.remark}'
        from backend.plugin.sales.service.sales_service import sales_service

        so = await sales_service.create_order(
            db,
            CreateSalesOrder(
                customer_id=quote.customer_id,
                currency=quote.currency,
                requested_delivery_at=obj.requested_delivery_at,
                remark=so_remark,
                lines=[
                    CreateSalesOrderLine(
                        material_id=quote.product_material_id,
                        ordered_quantity=qty,
                        unit_price=matched_tier.quoted_unit_price,
                    )
                ],
            ),
        )
        quote.sales_order_id = so.id
        quote.sales_order_no = so.sales_order_no
        quote.converted_quantity = qty
        quote.converted_unit_price = matched_tier.quoted_unit_price
        quote.converted_estimated_unit_cost = matched_tier.estimated_unit_cost
        quote.status = 'CONVERTED'
        await db.flush()
        return await ManufacturingQuotationService._detail(db, quote)

    @staticmethod
    async def margin_lookback(
        db: AsyncSession, quote_id: int, actual_work_order_id: int | None = None
    ) -> QuotationMarginLookbackReport:
        quote = await ManufacturingQuotationService._require_quote(db, quote_id)
        tiers = (
            await db.scalars(
                select(ManufacturingQuotationTier)
                .where(
                    ManufacturingQuotationTier.quotation_id == quote.id,
                    ManufacturingQuotationTier.deleted == 0,
                )
                .order_by(ManufacturingQuotationTier.tier_no)
            )
        ).all()
        qty = _q6(quote.converted_quantity or (tiers[0].min_quantity if tiers else Decimal('1')))
        unit_price = _q6(quote.converted_unit_price or (tiers[0].quoted_unit_price if tiers else ZERO))
        est_unit_cost = _q6(quote.converted_estimated_unit_cost or quote.estimated_total_unit_cost)
        est_rev = _q6(unit_price * qty)
        est_total_cost = _q6(est_unit_cost * qty)
        est_gp = _q6(est_rev - est_total_cost)
        est_margin = _q4(est_gp / est_rev) if est_rev > ZERO else ZERO

        actual_source = 'NO_ACTUAL_COST_YET'
        actual_unit_cost: Decimal | None = None
        actual_total_cost: Decimal | None = None

        # Priority 1: erp_kernel 601 actual COGS linked to shipments of the converted sales order
        if quote.sales_order_id is not None and actual_work_order_id is None:
            try:
                from backend.plugin.erp_kernel.model.erp_kernel import KernelStockWipLedger

                ship_nos = list(
                    (
                        await db.scalars(
                            select(Shipment.shipment_no).where(
                                Shipment.sales_order_id == quote.sales_order_id, Shipment.deleted == 0
                            )
                        )
                    ).all()
                )
                if ship_nos:
                    rows = (
                        await db.scalars(
                            select(KernelStockWipLedger).where(
                                KernelStockWipLedger.movement_type_code == '601',
                                KernelStockWipLedger.reference_no.in_(ship_nos),
                                KernelStockWipLedger.quantity > 0,
                                KernelStockWipLedger.deleted == 0,
                            )
                        )
                    ).all()
                    if rows:
                        tot_qty = sum((abs(Decimal(str(r.quantity))) for r in rows), ZERO)
                        tot_amt = sum((abs(Decimal(str(r.amount))) for r in rows), ZERO)
                        if tot_qty > ZERO:
                            actual_source = 'ERP_KERNEL_COGS'
                            actual_unit_cost = _q6(tot_amt / tot_qty)
                            actual_total_cost = _q6(actual_unit_cost * qty)
            except Exception:
                pass

        # Priority 2: erp_work_order_cost (costing plugin)
        if actual_unit_cost is None:
            try:
                from backend.plugin.costing.model.costing import WorkOrderCost

                stmt = select(WorkOrderCost).where(
                    WorkOrderCost.product_material_id == quote.product_material_id,
                    WorkOrderCost.deleted == 0,
                )
                if actual_work_order_id is not None:
                    stmt = stmt.where(WorkOrderCost.work_order_id == actual_work_order_id)
                woc = await db.scalar(stmt.order_by(WorkOrderCost.id.desc()).limit(1))
                if woc and Decimal(str(woc.unit_cost)) > ZERO:
                    actual_source = 'WORK_ORDER_COST'
                    actual_unit_cost = _q6(woc.unit_cost)
                    actual_total_cost = _q6(actual_unit_cost * qty)
            except Exception:
                pass

        actual_gp = actual_margin = cost_var = margin_var_pct = None
        if actual_total_cost is not None:
            actual_gp = _q6(est_rev - actual_total_cost)
            actual_margin = _q4(actual_gp / est_rev) if est_rev > ZERO else ZERO
            cost_var = _q6(actual_total_cost - est_total_cost)
            margin_var_pct = _q2((actual_margin - est_margin) * Decimal('100'))

        return QuotationMarginLookbackReport(
            quotation_id=quote.id,
            quote_no=quote.quote_no,
            sales_order_id=quote.sales_order_id,
            sales_order_no=quote.sales_order_no,
            quantity=qty,
            quoted_unit_price=unit_price,
            estimated_revenue=est_rev,
            estimated_unit_cost=est_unit_cost,
            estimated_total_cost=est_total_cost,
            estimated_gross_profit=est_gp,
            estimated_margin_rate=est_margin,
            actual_cost_source=actual_source,
            actual_unit_cost=actual_unit_cost,
            actual_total_cost=actual_total_cost,
            actual_gross_profit=actual_gp,
            actual_margin_rate=actual_margin,
            cost_variance=cost_var,
            margin_rate_variance_pct=margin_var_pct,
        )


manufacturing_quotation_service = ManufacturingQuotationService()
