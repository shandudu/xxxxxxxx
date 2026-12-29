"""Partner monthly reconciliation statements, line-level 3-way match, Odoo-style stock interim clearance, and multi-to-multi payment allocations."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.common.exception import errors
from backend.plugin.erp_kernel.enums import (
    AllocationStatus,
    InvoiceDirection,
    InvoiceStatus,
    PartyType,
    PaymentDirection,
    PaymentStatus,
    StatementStatus,
    ThreeWayStatus,
)
from backend.plugin.erp_kernel.model import (
    KernelGlAccount,
    KernelPartnerInvoice,
    KernelPartnerInvoiceLine,
    KernelPaymentSettlement,
    KernelReconciliationLine,
    KernelReconciliationStatement,
    KernelSettlementAllocation,
    KernelStockWipLedger,
    KernelUniversalJournal,
)
from backend.plugin.erp_kernel.schema.reconciliation import (
    AgingBucketRow,
    AgingReport,
    AllocatePaymentRequest,
    CreateInvoiceRequest,
    GenerateStatementRequest,
    InvoiceLineDetail,
    PartnerInvoiceDetail,
    PaymentSettlementDetail,
    ReconLineDetail,
    ReconStatementDetail,
    RecordPaymentRequest,
    SettlementAllocationDetail,
    StockInterimReport,
    StockInterimRow,
)
from backend.plugin.erp_kernel.service.kernel_service import ErpKernelService, _kernel_conflicts, _q
from backend.utils.timezone import timezone


def _enum_val(value) -> str:
    return value.value if hasattr(value, 'value') else str(value)


class KernelReconciliationService:
    @staticmethod
    async def _get_account(db: AsyncSession, org_id: int, code: str) -> KernelGlAccount:
        acct = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == org_id,
                KernelGlAccount.code == code,
                KernelGlAccount.deleted == 0,
            )
        )
        if not acct:
            raise errors.ConflictError(msg=f'KERNEL_GL_ACCOUNT_MISSING:{code}')
        return acct

    @staticmethod
    async def _post_multi_journal(
        db: AsyncSession,
        *,
        org_id: int,
        period_id: int,
        posting_date: date,
        entries: list[tuple[KernelGlAccount, Decimal, Decimal, str]],
        summary: str,
        partner_code: str,
        source_ledger_id: int | None = None,
    ) -> str:
        """Write a strictly balanced multi-line voucher into Mini-ACDOCA."""
        total_dr = _q(sum((_q(dr) for _, dr, _, _ in entries), Decimal('0')))
        total_cr = _q(sum((_q(cr) for _, _, cr, _ in entries), Decimal('0')))
        if total_dr != total_cr:
            raise errors.ConflictError(msg=f'KERNEL_JOURNAL_UNBALANCED:{total_dr}!={total_cr}')
        vno = ErpKernelService._doc_no('VCH')
        line_no = 0
        for acct, dr, cr, line_summary in entries:
            dr_q, cr_q = _q(dr), _q(cr)
            if dr_q == 0 and cr_q == 0:
                continue
            line_no += 1
            db.add(
                KernelUniversalJournal(
                    voucher_no=vno,
                    line_no=line_no,
                    org_id=org_id,
                    period_id=period_id,
                    posting_date=posting_date,
                    account_id=acct.id,
                    account_code=acct.code,
                    account_name=acct.name,
                    debit_amount=dr_q,
                    credit_amount=cr_q,
                    partner_code=partner_code,
                    source_ledger_id=source_ledger_id,
                    summary=line_summary or summary,
                )
            )
        await db.flush()
        return vno

    @staticmethod
    async def _statement_detail(db: AsyncSession, stmt: KernelReconciliationStatement) -> ReconStatementDetail:
        lines = (
            await db.scalars(
                select(KernelReconciliationLine)
                .where(KernelReconciliationLine.statement_id == stmt.id, KernelReconciliationLine.deleted == 0)
                .order_by(KernelReconciliationLine.id)
            )
        ).all()
        detail = ReconStatementDetail.model_validate(stmt)
        detail.lines = [ReconLineDetail.model_validate(line) for line in lines]
        return detail

    @staticmethod
    async def _invoice_detail(db: AsyncSession, inv: KernelPartnerInvoice) -> PartnerInvoiceDetail:
        lines = (
            await db.scalars(
                select(KernelPartnerInvoiceLine)
                .where(KernelPartnerInvoiceLine.invoice_id == inv.id, KernelPartnerInvoiceLine.deleted == 0)
                .order_by(KernelPartnerInvoiceLine.line_no)
            )
        ).all()
        detail = PartnerInvoiceDetail.model_validate(inv)
        detail.lines = [InvoiceLineDetail.model_validate(line) for line in lines]
        return detail

    # ---------------- Monthly Statements ----------------

    @staticmethod
    @_kernel_conflicts
    async def generate_statement(db: AsyncSession, req: GenerateStatementRequest) -> ReconStatementDetail:
        await ErpKernelService._lock_org(db, req.org_id)
        if req.period_end < req.period_start:
            raise errors.RequestError(msg='KERNEL_INVALID_PERIOD_RANGE')
        period = await ErpKernelService._period_for_date(db, req.org_id, req.period_end, require_open=True)

        party_type = _enum_val(req.party_type)
        if party_type == PartyType.SUPPLIER.value:
            mt_codes, val_cls, pos_type = ('101', '102'), 'RAW', 'RECEIPT'
        else:
            mt_codes, val_cls, pos_type = ('601', '602'), 'FG', 'SHIPMENT'

        if req.ledger_ids is not None:
            ledgers = (
                await db.scalars(
                    select(KernelStockWipLedger)
                    .where(
                        KernelStockWipLedger.id.in_(sorted(set(req.ledger_ids))),
                        KernelStockWipLedger.org_id == req.org_id,
                        KernelStockWipLedger.deleted == 0,
                    )
                    .order_by(KernelStockWipLedger.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).all()
            if len(ledgers) != len(set(req.ledger_ids)):
                raise errors.NotFoundError(msg='KERNEL_LEDGER_NOT_FOUND')
            for led in ledgers:
                if led.movement_type_code not in mt_codes or led.valuation_class != val_cls:
                    raise errors.ConflictError(msg='KERNEL_LEDGER_NOT_ELIGIBLE_FOR_STATEMENT')
                if led.reference_type != 'BOOTSTRAP' and (not led.partner_code or led.partner_code != req.party_code):
                    raise errors.ConflictError(msg='KERNEL_LEDGER_PARTNER_MISMATCH')
                elif led.partner_code and led.partner_code != req.party_code:
                    raise errors.ConflictError(msg='KERNEL_LEDGER_PARTNER_MISMATCH')
        else:
            candidates = (
                await db.scalars(
                    select(KernelStockWipLedger)
                    .where(
                        KernelStockWipLedger.org_id == req.org_id,
                        KernelStockWipLedger.movement_type_code.in_(mt_codes),
                        KernelStockWipLedger.valuation_class == val_cls,
                        KernelStockWipLedger.partner_code == req.party_code,
                        or_(
                            KernelStockWipLedger.reference_type.is_(None),
                            KernelStockWipLedger.reference_type != 'BOOTSTRAP',
                        ),
                        KernelStockWipLedger.business_date >= req.period_start,
                        KernelStockWipLedger.business_date <= req.period_end,
                        KernelStockWipLedger.deleted == 0,
                    )
                    .order_by(KernelStockWipLedger.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).all()
            active_ids = set(
                (
                    await db.scalars(
                        select(KernelReconciliationLine.ledger_id).where(
                            KernelReconciliationLine.ledger_id.is_not(None),
                            KernelReconciliationLine.active_ledger_slot == 0,
                            KernelReconciliationLine.deleted == 0,
                        )
                    )
                ).all()
            )
            ledgers = [led for led in candidates if led.id not in active_ids]

        if not ledgers and not req.adjustments:
            raise errors.ConflictError(msg='KERNEL_NO_UNRECONCILED_LEDGERS')

        if ledgers:
            dup = await db.scalar(
                select(KernelReconciliationLine.id).where(
                    KernelReconciliationLine.ledger_id.in_([l.id for l in ledgers]),
                    KernelReconciliationLine.active_ledger_slot == 0,
                    KernelReconciliationLine.deleted == 0,
                ).limit(1)
            )
            if dup:
                raise errors.ConflictError(msg='LEDGER_ALREADY_RECONCILED')

        subtotal = Decimal('0')
        draft_lines: list[dict] = []
        for led in ledgers:
            is_rev = led.movement_type_code in ('102', '602')
            sign = Decimal('-1') if is_rev else Decimal('1')
            qty = _q(Decimal(str(led.quantity)) * sign)
            amt = _q(Decimal(str(led.amount)) * sign)
            subtotal = _q(subtotal + amt)
            draft_lines.append(
                dict(
                    line_type='RETURN' if is_rev else pos_type,
                    material_code=led.material_code,
                    material_name=led.material_name,
                    quantity=qty,
                    unit_price=_q(led.unit_cost),
                    amount=amt,
                    ledger_id=led.id,
                    active_ledger_slot=0,
                    remark=led.doc_no,
                )
            )

        adj_total = Decimal('0')
        for adj in req.adjustments:
            amt = _q(adj.amount)
            adj_total = _q(adj_total + amt)
            draft_lines.append(
                dict(
                    line_type='ADJUSTMENT',
                    material_code=adj.material_code,
                    material_name=adj.material_name,
                    quantity=_q(adj.quantity),
                    unit_price=amt,
                    amount=amt,
                    ledger_id=None,
                    active_ledger_slot=0,
                    remark=adj.remark,
                )
            )

        prefix = 'STMT-AP' if party_type == PartyType.SUPPLIER.value else 'STMT-AR'
        stmt = KernelReconciliationStatement(
            statement_no=ErpKernelService._doc_no(prefix),
            org_id=req.org_id,
            period_id=period.id,
            party_type=party_type,
            party_code=req.party_code,
            party_name=req.party_name,
            period_start=req.period_start,
            period_end=req.period_end,
            subtotal_amount=subtotal,
            adjustment_amount=adj_total,
            total_amount=_q(subtotal + adj_total),
            status=StatementStatus.DRAFT.value,
            remark=req.remark,
        )
        db.add(stmt)
        await db.flush()
        for line_data in draft_lines:
            db.add(KernelReconciliationLine(statement_id=stmt.id, **line_data))
        await db.flush()
        return await KernelReconciliationService._statement_detail(db, stmt)

    @staticmethod
    @_kernel_conflicts
    async def confirm_statement(db: AsyncSession, statement_id: int) -> ReconStatementDetail:
        stmt = await db.scalar(
            select(KernelReconciliationStatement)
            .where(KernelReconciliationStatement.id == statement_id, KernelReconciliationStatement.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not stmt:
            raise errors.NotFoundError(msg='KERNEL_STATEMENT_NOT_FOUND')
        if stmt.status == StatementStatus.CONFIRMED.value:
            return await KernelReconciliationService._statement_detail(db, stmt)
        if stmt.status != StatementStatus.DRAFT.value:
            raise errors.ConflictError(msg='KERNEL_STATEMENT_NOT_DRAFT')
        stmt.status = StatementStatus.CONFIRMED.value
        stmt.confirmed_at = timezone.now()
        stmt.confirmed_by = ErpKernelService._operator_id()
        await db.flush()
        return await KernelReconciliationService._statement_detail(db, stmt)

    @staticmethod
    @_kernel_conflicts
    async def cancel_statement(db: AsyncSession, statement_id: int) -> ReconStatementDetail:
        stmt = await db.scalar(
            select(KernelReconciliationStatement)
            .where(KernelReconciliationStatement.id == statement_id, KernelReconciliationStatement.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not stmt:
            raise errors.NotFoundError(msg='KERNEL_STATEMENT_NOT_FOUND')
        if stmt.status == StatementStatus.CANCELLED.value:
            return await KernelReconciliationService._statement_detail(db, stmt)
        if stmt.status != StatementStatus.DRAFT.value:
            raise errors.ConflictError(msg='KERNEL_STATEMENT_NOT_CANCELLABLE')
        lines = (
            await db.scalars(
                select(KernelReconciliationLine)
                .where(KernelReconciliationLine.statement_id == stmt.id, KernelReconciliationLine.deleted == 0)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        for line in lines:
            if line.ledger_id is not None:
                line.active_ledger_slot = line.id
        stmt.status = StatementStatus.CANCELLED.value
        await db.flush()
        return await KernelReconciliationService._statement_detail(db, stmt)

    # ---------------- Invoices & 3-Way Match + Stock Interim ----------------

    @staticmethod
    @_kernel_conflicts
    async def create_invoice(db: AsyncSession, req: CreateInvoiceRequest) -> PartnerInvoiceDetail:
        await ErpKernelService._lock_org(db, req.org_id)
        existing = await db.scalar(
            select(KernelPartnerInvoice)
            .where(KernelPartnerInvoice.idempotency_key == req.idempotency_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing:
            if (
                existing.org_id != req.org_id
                or existing.direction != _enum_val(req.direction)
                or existing.party_code != req.party_code
                or existing.invoice_date != req.invoice_date
                or existing.statement_id != req.statement_id
                or _q(existing.tax_rate) != _q(req.tax_rate)
            ):
                raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')
            detail = await KernelReconciliationService._invoice_detail(db, existing)
            if len(detail.lines) != len(req.lines):
                raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')
            return detail

        if req.due_date < req.invoice_date:
            raise errors.RequestError(msg='KERNEL_INVALID_DUE_DATE')
        period = await ErpKernelService._period_for_date(db, req.org_id, req.invoice_date, require_open=True)
        direction = _enum_val(req.direction)

        stmt_obj: KernelReconciliationStatement | None = None
        if req.statement_id is not None:
            stmt_obj = await db.scalar(
                select(KernelReconciliationStatement)
                .where(KernelReconciliationStatement.id == req.statement_id, KernelReconciliationStatement.deleted == 0)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if not stmt_obj or stmt_obj.org_id != req.org_id:
                raise errors.NotFoundError(msg='KERNEL_STATEMENT_NOT_FOUND')
            if stmt_obj.status != StatementStatus.CONFIRMED.value:
                raise errors.ConflictError(msg='KERNEL_STATEMENT_NOT_CONFIRMED')
            expected_party_type = PartyType.SUPPLIER.value if direction == InvoiceDirection.AP.value else PartyType.CUSTOMER.value
            if stmt_obj.party_type != expected_party_type or stmt_obj.party_code != req.party_code:
                raise errors.ConflictError(msg='KERNEL_STATEMENT_PARTY_MISMATCH')

        net_total = Decimal('0')
        tax_total = Decimal('0')
        provisional_total = Decimal('0')
        unmatched_ap_total = Decimal('0')
        total_price_variance = Decimal('0')
        in_request_qty: dict[int, Decimal] = {}
        has_three_way = False
        has_variance = False
        prepared_lines: list[dict] = []

        for idx, line in enumerate(req.lines, start=1):
            qty = _q(line.quantity)
            inv_price = _q(line.invoice_unit_price)
            net_amt = _q(qty * inv_price)
            tax_amt = _q(net_amt * _q(req.tax_rate))
            ref_price = inv_price
            price_var = Decimal('0')
            qty_var = Decimal('0')

            if direction == InvoiceDirection.AP.value and line.source_ledger_id is not None:
                led = await db.scalar(
                    select(KernelStockWipLedger)
                    .where(
                        KernelStockWipLedger.id == line.source_ledger_id,
                        KernelStockWipLedger.org_id == req.org_id,
                        KernelStockWipLedger.deleted == 0,
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if not led or led.movement_type_code != '101' or led.valuation_class != 'RAW':
                    raise errors.ConflictError(msg='KERNEL_INVALID_RECEIPT_LEDGER')
                if led.material_code != line.material_code:
                    raise errors.ConflictError(msg='KERNEL_INVOICE_MATERIAL_MISMATCH')
                if led.reference_type != 'BOOTSTRAP' and (not led.partner_code or led.partner_code != req.party_code):
                    raise errors.ConflictError(msg='KERNEL_INVOICE_PARTNER_MISMATCH')
                elif led.partner_code and led.partner_code != req.party_code:
                    raise errors.ConflictError(msg='KERNEL_INVOICE_PARTNER_MISMATCH')
                is_reversed = await db.scalar(
                    select(KernelStockWipLedger.id)
                    .where(KernelStockWipLedger.reversal_of_id == led.id, KernelStockWipLedger.deleted == 0)
                    .limit(1)
                )
                if is_reversed:
                    raise errors.ConflictError(msg='KERNEL_RECEIPT_LEDGER_REVERSED')
                prior_rows = (
                    await db.scalars(
                        select(KernelPartnerInvoiceLine.quantity)
                        .join(KernelPartnerInvoice, KernelPartnerInvoice.id == KernelPartnerInvoiceLine.invoice_id)
                        .where(
                            KernelPartnerInvoiceLine.source_ledger_id == led.id,
                            KernelPartnerInvoice.direction == InvoiceDirection.AP.value,
                            KernelPartnerInvoice.status != InvoiceStatus.VOIDED.value,
                            KernelPartnerInvoice.deleted == 0,
                            KernelPartnerInvoiceLine.deleted == 0,
                        )
                        .with_for_update()
                    )
                ).all()
                already_inv = _q(sum((_q(q) for q in prior_rows), Decimal('0')))
                pending_inv = in_request_qty.get(led.id, Decimal('0'))
                cumulative = _q(already_inv + pending_inv + qty)
                if cumulative > _q(led.quantity):
                    raise errors.ConflictError(msg='INVOICE_QTY_EXCEEDS_RECEIPT')
                in_request_qty[led.id] = _q(pending_inv + qty)
                ref_price = _q(led.unit_cost)
                prov_amt = _q(ref_price * qty)
                # Compute price variance as residual so prov_amt + price_var == net_amt exactly
                price_var = _q(net_amt - prov_amt)
                qty_var = _q(cumulative - _q(led.quantity))
                provisional_total = _q(provisional_total + prov_amt)
                total_price_variance = _q(total_price_variance + price_var)
                has_three_way = True
                if price_var != 0:
                    has_variance = True
            elif direction == InvoiceDirection.AP.value:
                unmatched_ap_total = _q(unmatched_ap_total + net_amt)

            net_total = _q(net_total + net_amt)
            tax_total = _q(tax_total + tax_amt)
            prepared_lines.append(
                dict(
                    line_no=idx,
                    material_code=line.material_code,
                    material_name=line.material_name,
                    quantity=qty,
                    reference_unit_price=ref_price,
                    invoice_unit_price=inv_price,
                    net_amount=net_amt,
                    tax_amount=tax_amt,
                    source_ledger_id=line.source_ledger_id,
                    price_variance=price_var,
                    qty_variance=qty_var,
                )
            )

        gross_total = _q(net_total + tax_total)
        three_way = (
            ThreeWayStatus.NOT_APPLICABLE.value
            if not has_three_way
            else (ThreeWayStatus.PRICE_VARIANCE.value if has_variance else ThreeWayStatus.MATCHED.value)
        )

        inv_no = (req.invoice_no or ErpKernelService._doc_no(f'INV-{direction}')).strip().upper()
        if direction == InvoiceDirection.AP.value:
            acct_ap = await KernelReconciliationService._get_account(db, req.org_id, '2202.01')
            acct_vat_in = await KernelReconciliationService._get_account(db, req.org_id, '2221.01')
            acct_pvar = await KernelReconciliationService._get_account(db, req.org_id, '5202')
            entries = [
                (acct_ap, Decimal('0'), gross_total, f'正式应付立账 {inv_no}'),
            ]
            if provisional_total > 0:
                acct_interim = await KernelReconciliationService._get_account(db, req.org_id, '2202')
                entries.insert(0, (acct_interim, provisional_total, Decimal('0'), f'暂估冲销 {inv_no}'))
            if unmatched_ap_total > 0:
                acct_raw = await KernelReconciliationService._get_account(db, req.org_id, '1403')
                entries.append((acct_raw, unmatched_ap_total, Decimal('0'), f'直接采购立账 {inv_no}'))
            if tax_total > 0:
                entries.append((acct_vat_in, tax_total, Decimal('0'), f'进项税额 {inv_no}'))
            if total_price_variance > 0:
                entries.append((acct_pvar, total_price_variance, Decimal('0'), f'采购价格差异 {inv_no}'))
            elif total_price_variance < 0:
                entries.append((acct_pvar, Decimal('0'), abs(total_price_variance), f'采购价格差异(节约) {inv_no}'))
        else:
            acct_ar = await KernelReconciliationService._get_account(db, req.org_id, '1122')
            acct_rev = await KernelReconciliationService._get_account(db, req.org_id, '6001')
            acct_vat_out = await KernelReconciliationService._get_account(db, req.org_id, '2221.02')
            entries = [
                (acct_ar, gross_total, Decimal('0'), f'应收立账 {inv_no}'),
                (acct_rev, Decimal('0'), net_total, f'主营业务收入 {inv_no}'),
            ]
            if tax_total > 0:
                entries.append((acct_vat_out, Decimal('0'), tax_total, f'销项税额 {inv_no}'))

        voucher_no = await KernelReconciliationService._post_multi_journal(
            db,
            org_id=req.org_id,
            period_id=period.id,
            posting_date=req.invoice_date,
            entries=entries,
            summary=f'{direction}发票 {inv_no}',
            partner_code=req.party_code,
        )

        inv = KernelPartnerInvoice(
            invoice_no=inv_no,
            org_id=req.org_id,
            period_id=period.id,
            direction=direction,
            party_code=req.party_code,
            party_name=req.party_name,
            invoice_date=req.invoice_date,
            due_date=req.due_date,
            net_amount=net_total,
            tax_rate=_q(req.tax_rate),
            tax_amount=tax_total,
            gross_amount=gross_total,
            settled_amount=Decimal('0'),
            remaining_amount=gross_total,
            three_way_status=three_way,
            price_variance_amount=total_price_variance,
            voucher_no=voucher_no,
            statement_id=req.statement_id,
            idempotency_key=req.idempotency_key,
            status=InvoiceStatus.OPEN.value,
        )
        db.add(inv)
        await db.flush()
        for pline in prepared_lines:
            db.add(KernelPartnerInvoiceLine(invoice_id=inv.id, **pline))
        if stmt_obj:
            stmt_obj.status = StatementStatus.INVOICED.value
        await db.flush()
        return await KernelReconciliationService._invoice_detail(db, inv)

    # ---------------- Payments & Multi-to-Multi Allocation ----------------

    @staticmethod
    @_kernel_conflicts
    async def record_payment(db: AsyncSession, req: RecordPaymentRequest) -> PaymentSettlementDetail:
        await ErpKernelService._lock_org(db, req.org_id)
        existing = await db.scalar(
            select(KernelPaymentSettlement)
            .where(KernelPaymentSettlement.idempotency_key == req.idempotency_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing:
            if (
                existing.org_id != req.org_id
                or existing.direction != _enum_val(req.direction)
                or existing.party_code != req.party_code
                or _q(existing.amount) != _q(req.amount)
            ):
                raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')
            return PaymentSettlementDetail.model_validate(existing)

        period = await ErpKernelService._period_for_date(db, req.org_id, req.payment_date, require_open=True)
        direction = _enum_val(req.direction)
        amt = _q(req.amount)
        pay_no = ErpKernelService._doc_no('PAY' if direction == PaymentDirection.AP_PAYMENT.value else 'RCV')

        acct_bank = await KernelReconciliationService._get_account(db, req.org_id, '1002')
        if direction == PaymentDirection.AP_PAYMENT.value:
            acct_ap = await KernelReconciliationService._get_account(db, req.org_id, '2202.01')
            entries = [
                (acct_ap, amt, Decimal('0'), f'付供应商货款 {pay_no}'),
                (acct_bank, Decimal('0'), amt, f'银行付款 {pay_no}'),
            ]
        else:
            acct_ar = await KernelReconciliationService._get_account(db, req.org_id, '1122')
            entries = [
                (acct_bank, amt, Decimal('0'), f'银行收款 {pay_no}'),
                (acct_ar, Decimal('0'), amt, f'收客户回款 {pay_no}'),
            ]

        voucher_no = await KernelReconciliationService._post_multi_journal(
            db,
            org_id=req.org_id,
            period_id=period.id,
            posting_date=req.payment_date,
            entries=entries,
            summary=f'{direction} {pay_no}',
            partner_code=req.party_code,
        )

        pay = KernelPaymentSettlement(
            payment_no=pay_no,
            org_id=req.org_id,
            period_id=period.id,
            direction=direction,
            party_code=req.party_code,
            party_name=req.party_name,
            payment_date=req.payment_date,
            amount=amt,
            allocated_amount=Decimal('0'),
            unallocated_amount=amt,
            bank_ref=req.bank_ref,
            voucher_no=voucher_no,
            idempotency_key=req.idempotency_key,
            status=PaymentStatus.OPEN.value,
        )
        db.add(pay)
        await db.flush()

        for idx, alloc in enumerate(req.allocations, start=1):
            await KernelReconciliationService.allocate_payment(
                db,
                AllocatePaymentRequest(
                    payment_id=pay.id,
                    invoice_id=alloc.invoice_id,
                    allocated_amount=alloc.allocated_amount,
                    allocation_date=req.payment_date,
                    idempotency_key=f'{req.idempotency_key}:A{idx}',
                ),
            )
        return PaymentSettlementDetail.model_validate(pay)

    @staticmethod
    @_kernel_conflicts
    async def allocate_payment(db: AsyncSession, req: AllocatePaymentRequest) -> SettlementAllocationDetail:
        # Canonical lock order matching record_payment: Org -> Period -> Payment -> Invoice
        pay_hint = await db.scalar(
            select(KernelPaymentSettlement).where(
                KernelPaymentSettlement.id == req.payment_id, KernelPaymentSettlement.deleted == 0
            )
        )
        if not pay_hint:
            raise errors.NotFoundError(msg='KERNEL_PAYMENT_NOT_FOUND')
        await ErpKernelService._lock_org(db, pay_hint.org_id)

        existing = await db.scalar(
            select(KernelSettlementAllocation)
            .where(KernelSettlementAllocation.idempotency_key == req.idempotency_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing:
            if (
                existing.payment_id != req.payment_id
                or existing.invoice_id != req.invoice_id
                or _q(existing.allocated_amount) != _q(req.allocated_amount)
            ):
                raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')
            return SettlementAllocationDetail.model_validate(existing)

        alloc_date = req.allocation_date or timezone.now().date()
        period = await ErpKernelService._period_for_date(db, pay_hint.org_id, alloc_date, require_open=True)

        pay = await db.scalar(
            select(KernelPaymentSettlement)
            .where(KernelPaymentSettlement.id == req.payment_id, KernelPaymentSettlement.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not pay:
            raise errors.NotFoundError(msg='KERNEL_PAYMENT_NOT_FOUND')
        inv = await db.scalar(
            select(KernelPartnerInvoice)
            .where(KernelPartnerInvoice.id == req.invoice_id, KernelPartnerInvoice.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not inv:
            raise errors.NotFoundError(msg='KERNEL_INVOICE_NOT_FOUND')
        if pay.org_id != inv.org_id or pay.party_code != inv.party_code:
            raise errors.ConflictError(msg='KERNEL_ALLOCATION_PARTY_MISMATCH')
        expected_dir = InvoiceDirection.AP.value if pay.direction == PaymentDirection.AP_PAYMENT.value else InvoiceDirection.AR.value
        if inv.direction != expected_dir or inv.status == InvoiceStatus.VOIDED.value:
            raise errors.ConflictError(msg='KERNEL_ALLOCATION_DIRECTION_MISMATCH')

        amt = _q(req.allocated_amount)
        if amt > _q(pay.unallocated_amount):
            raise errors.ConflictError(msg='PAYMENT_UNALLOCATED_INSUFFICIENT')
        if amt > _q(inv.remaining_amount):
            raise errors.ConflictError(msg='INVOICE_REMAINING_INSUFFICIENT')

        pay.allocated_amount = _q(_q(pay.allocated_amount) + amt)
        pay.unallocated_amount = _q(_q(pay.amount) - pay.allocated_amount)
        pay.status = (
            PaymentStatus.ALLOCATED.value
            if pay.unallocated_amount == 0
            else PaymentStatus.PARTIALLY_ALLOCATED.value
        )

        inv.settled_amount = _q(_q(inv.settled_amount) + amt)
        inv.remaining_amount = _q(_q(inv.gross_amount) - inv.settled_amount)
        inv.status = (
            InvoiceStatus.SETTLED.value
            if inv.remaining_amount == 0
            else InvoiceStatus.PARTIALLY_SETTLED.value
        )

        alloc = KernelSettlementAllocation(
            org_id=pay.org_id,
            period_id=period.id,
            payment_id=pay.id,
            invoice_id=inv.id,
            allocated_amount=amt,
            idempotency_key=req.idempotency_key,
            status=AllocationStatus.ACTIVE.value,
            allocated_at=timezone.now(),
        )
        db.add(alloc)
        await db.flush()
        return SettlementAllocationDetail.model_validate(alloc)

    # ---------------- Reports & Listings ----------------

    @staticmethod
    async def aging_report(
        db: AsyncSession, org_id: int, direction: str, as_of_date: date | None = None
    ) -> AgingReport:
        as_of = as_of_date or timezone.now().date()
        dir_val = direction.strip().upper()
        invoices = (
            await db.scalars(
                select(KernelPartnerInvoice).where(
                    KernelPartnerInvoice.org_id == org_id,
                    KernelPartnerInvoice.direction == dir_val,
                    KernelPartnerInvoice.status != InvoiceStatus.VOIDED.value,
                    KernelPartnerInvoice.remaining_amount > 0,
                    KernelPartnerInvoice.deleted == 0,
                )
            )
        ).all()
        buckets: dict[str, dict] = {}
        total = Decimal('0')
        for inv in invoices:
            rem = _q(inv.remaining_amount)
            total = _q(total + rem)
            entry = buckets.setdefault(
                inv.party_code,
                {
                    'party_code': inv.party_code,
                    'party_name': inv.party_name,
                    'not_due': Decimal('0'),
                    'days_1_30': Decimal('0'),
                    'days_31_60': Decimal('0'),
                    'days_61_90': Decimal('0'),
                    'over_90': Decimal('0'),
                    'total_remaining': Decimal('0'),
                },
            )
            overdue = (as_of - inv.due_date).days
            if overdue <= 0:
                entry['not_due'] = _q(entry['not_due'] + rem)
            elif overdue <= 30:
                entry['days_1_30'] = _q(entry['days_1_30'] + rem)
            elif overdue <= 60:
                entry['days_31_60'] = _q(entry['days_31_60'] + rem)
            elif overdue <= 90:
                entry['days_61_90'] = _q(entry['days_61_90'] + rem)
            else:
                entry['over_90'] = _q(entry['over_90'] + rem)
            entry['total_remaining'] = _q(entry['total_remaining'] + rem)

        rows = [AgingBucketRow(**v) for _, v in sorted(buckets.items())]
        return AgingReport(org_id=org_id, direction=dir_val, as_of_date=as_of, total_remaining=total, rows=rows)

    @staticmethod
    async def stock_interim_report(db: AsyncSession, org_id: int) -> StockInterimReport:
        """Odoo-style Stock Interim (2202 应付暂估) breakdown of received-but-not-yet-invoiced 101 RAW ledgers."""
        reversed_ids = set(
            (
                await db.scalars(
                    select(KernelStockWipLedger.reversal_of_id).where(
                        KernelStockWipLedger.org_id == org_id,
                        KernelStockWipLedger.reversal_of_id.is_not(None),
                        KernelStockWipLedger.deleted == 0,
                    )
                )
            ).all()
        )
        receipts = (
            await db.scalars(
                select(KernelStockWipLedger)
                .where(
                    KernelStockWipLedger.org_id == org_id,
                    KernelStockWipLedger.movement_type_code == '101',
                    KernelStockWipLedger.valuation_class == 'RAW',
                    KernelStockWipLedger.deleted == 0,
                )
                .order_by(KernelStockWipLedger.id)
            )
        ).all()
        inv_agg: dict[int, Decimal] = {}
        inv_lines = (
            await db.execute(
                select(KernelPartnerInvoiceLine.source_ledger_id, KernelPartnerInvoiceLine.quantity)
                .join(KernelPartnerInvoice, KernelPartnerInvoice.id == KernelPartnerInvoiceLine.invoice_id)
                .where(
                    KernelPartnerInvoice.org_id == org_id,
                    KernelPartnerInvoice.direction == InvoiceDirection.AP.value,
                    KernelPartnerInvoice.status != InvoiceStatus.VOIDED.value,
                    KernelPartnerInvoice.deleted == 0,
                    KernelPartnerInvoiceLine.source_ledger_id.is_not(None),
                    KernelPartnerInvoiceLine.deleted == 0,
                )
            )
        ).all()
        for lid, qty in inv_lines:
            inv_agg[lid] = _q(inv_agg.get(lid, Decimal('0')) + _q(qty))

        items: list[StockInterimRow] = []
        total_open = Decimal('0')
        for r in receipts:
            if r.id in reversed_ids:
                continue
            inv_qty = inv_agg.get(r.id, Decimal('0'))
            open_qty = _q(_q(r.quantity) - inv_qty)
            if open_qty <= 0:
                continue
            open_amt = _q(open_qty * _q(r.unit_cost))
            total_open = _q(total_open + open_amt)
            items.append(
                StockInterimRow(
                    ledger_id=r.id,
                    doc_no=r.doc_no,
                    business_date=r.business_date,
                    material_code=r.material_code,
                    material_name=r.material_name,
                    receipt_qty=_q(r.quantity),
                    invoiced_qty=inv_qty,
                    open_qty=open_qty,
                    unit_cost=_q(r.unit_cost),
                    open_provisional_amount=open_amt,
                )
            )
        return StockInterimReport(org_id=org_id, total_open_amount=total_open, items=items)

    @staticmethod
    async def list_statements(
        db: AsyncSession, org_id: int | None = None, party_type: str | None = None
    ) -> list[ReconStatementDetail]:
        stmt = select(KernelReconciliationStatement).where(KernelReconciliationStatement.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelReconciliationStatement.org_id == org_id)
        if party_type:
            stmt = stmt.where(KernelReconciliationStatement.party_type == party_type.strip().upper())
        rows = (await db.scalars(stmt.order_by(KernelReconciliationStatement.id.desc()))).all()
        return [await KernelReconciliationService._statement_detail(db, r) for r in rows]

    @staticmethod
    async def list_invoices(
        db: AsyncSession, org_id: int | None = None, direction: str | None = None
    ) -> list[PartnerInvoiceDetail]:
        stmt = select(KernelPartnerInvoice).where(KernelPartnerInvoice.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelPartnerInvoice.org_id == org_id)
        if direction:
            stmt = stmt.where(KernelPartnerInvoice.direction == direction.strip().upper())
        rows = (await db.scalars(stmt.order_by(KernelPartnerInvoice.id.desc()))).all()
        return [await KernelReconciliationService._invoice_detail(db, r) for r in rows]

    @staticmethod
    async def list_payments(
        db: AsyncSession, org_id: int | None = None, direction: str | None = None
    ) -> list[PaymentSettlementDetail]:
        stmt = select(KernelPaymentSettlement).where(KernelPaymentSettlement.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelPaymentSettlement.org_id == org_id)
        if direction:
            stmt = stmt.where(KernelPaymentSettlement.direction == direction.strip().upper())
        rows = (await db.scalars(stmt.order_by(KernelPaymentSettlement.id.desc()))).all()
        return [PaymentSettlementDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_allocations(db: AsyncSession, org_id: int | None = None) -> list[SettlementAllocationDetail]:
        stmt = select(KernelSettlementAllocation).where(KernelSettlementAllocation.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelSettlementAllocation.org_id == org_id)
        rows = (await db.scalars(stmt.order_by(KernelSettlementAllocation.id.desc()))).all()
        return [SettlementAllocationDetail.model_validate(r) for r in rows]


kernel_recon_service = KernelReconciliationService()
