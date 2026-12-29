"""SAP-inspired unified ERP+MOM movement engine, backflush, offcut recovery, and WIP settlement kernel."""

from __future__ import annotations

import calendar
import hashlib
import json
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import wraps
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.erp_kernel.enums import (
    AccountCategory,
    BackflushStatus,
    BalanceDirection,
    InvoiceStatus,
    IssueMode,
    LocationKind,
    PeriodStatus,
    SettlementStatus,
    ShortagePolicy,
    StatementStatus,
)
from backend.plugin.erp_kernel.model import (
    KernelAccountRule,
    KernelBackflushLog,
    KernelBackflushProfile,
    KernelGlAccount,
    KernelLocation,
    KernelMovementType,
    KernelOrg,
    KernelPartnerInvoice,
    KernelPartnerInvoiceLine,
    KernelPeriod,
    KernelReconciliationLine,
    KernelReconciliationStatement,
    KernelStockWipBalance,
    KernelStockWipLedger,
    KernelUniversalJournal,
    KernelWorkOrderSettlement,
)
from backend.plugin.erp_kernel.schema.erp_kernel import (
    BalanceSheetReport,
    BootstrapDemoResult,
    BootstrapDiscreteDemoRequest,
    ClearBacklogRequest,
    CreateBackflushProfileRequest,
    CreatePeriodRequest,
    FinancialStatementLine,
    IncomeStatementReport,
    KernelAccountRuleDetail,
    KernelBackflushLogDetail,
    KernelBackflushProfileDetail,
    KernelDashboard,
    KernelGlAccountDetail,
    KernelJournalPage,
    KernelLedgerPage,
    KernelLocationDetail,
    KernelMovementTypeDetail,
    KernelOrgDetail,
    KernelPeriodDetail,
    KernelStockWipBalanceDetail,
    KernelStockWipLedgerDetail,
    KernelUniversalJournalDetail,
    KernelWorkOrderSettlementDetail,
    PeriodCloseCheckItem,
    PeriodCloseCheckReport,
    PostMovementRequest,
    RecoverOffcutRequest,
    ReportBackflushRequest,
    ReportBackflushResult,
    ReverseMovementRequest,
    SettleWorkOrderRequest,
    TrialBalanceReport,
    TrialBalanceRow,
    WipSummaryRow,
    WorkOrderVarianceReport,
    WorkOrderVarianceRow,
)
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')


def _q(value: Decimal | int | str) -> Decimal:
    return Decimal(str(value)).quantize(Q6, rounding=ROUND_HALF_UP)


def _fingerprint(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')
    ).hexdigest()


def _kernel_conflicts(method):
    """Map MySQL and PostgreSQL unique/lock errors to retryable HTTP 409 conflicts."""

    @wraps(method)
    async def wrapped(*args, **kwargs):
        try:
            return await method(*args, **kwargs)
        except IntegrityError as exc:
            orig = getattr(exc, 'orig', None)
            args_tuple = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (args_tuple and args_tuple[0] == 1062) or sqlstate == '23505':
                raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_OR_UNIQUE_CONFLICT') from exc
            raise
        except OperationalError as exc:
            orig = getattr(exc, 'orig', None)
            args_tuple = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (args_tuple and args_tuple[0] in (1205, 1213, 3572)) or sqlstate in ('40P01', '55P03', '40001'):
                raise errors.ConflictError(msg='KERNEL_CONCURRENT_RETRY') from exc
            raise

    return wrapped


MOVEMENT_TYPE_SEEDS: tuple[tuple[str, str, str, str, str, bool, bool, bool], ...] = (
    # code, name, reverse_code, from_kind, to_kind, requires_wo, gen_acct, is_rev
    ('101', '采购/完工入库', '102', '*', 'STORAGE', False, True, False),
    ('102', '入库红冲', '101', 'STORAGE', '*', False, True, True),
    ('109', '完工耗用出在制', '110', 'WIP_ORDER', 'PRODUCTION_TRANSFORM', True, False, False),
    ('110', '完工耗用红冲', '109', 'PRODUCTION_TRANSFORM', 'WIP_ORDER', True, False, True),
    ('261', '工单领料/倒冲', '262', 'STORAGE|LINE_SIDE', 'WIP_ORDER', True, True, False),
    ('262', '工单退料/倒冲红冲', '261', 'WIP_ORDER', 'STORAGE|LINE_SIDE', True, True, True),
    ('311', '厂内调拨(线边仓)', '312', 'STORAGE|LINE_SIDE', 'STORAGE|LINE_SIDE', False, False, False),
    ('312', '厂内调拨红冲', '311', 'STORAGE|LINE_SIDE', 'STORAGE|LINE_SIDE', False, False, True),
    ('531', '边角废料过磅回收', '532', 'WIP_ORDER', 'OFFCUT', True, True, False),
    ('532', '边角料回收红冲', '531', 'OFFCUT', 'WIP_ORDER', True, True, True),
    ('551', '生产/库存报废', '552', 'WIP_ORDER|STORAGE|LINE_SIDE', 'SCRAP', False, True, False),
    ('552', '报废红冲', '551', 'SCRAP', 'WIP_ORDER|STORAGE|LINE_SIDE', False, True, True),
    ('601', '销售发货出库', '602', 'STORAGE', 'CUSTOMER_EXTERNAL', False, True, False),
    ('602', '销售发货红冲', '601', 'CUSTOMER_EXTERNAL', 'STORAGE', False, True, True),
)

GL_ACCOUNT_SEEDS: tuple[tuple[str, str, str, str], ...] = (
    ('1002', '银行存款', AccountCategory.ASSET.value, BalanceDirection.DEBIT.value),
    ('1122', '应收账款', AccountCategory.ASSET.value, BalanceDirection.DEBIT.value),
    ('1403', '原材料', AccountCategory.ASSET.value, BalanceDirection.DEBIT.value),
    ('1405', '库存商品', AccountCategory.ASSET.value, BalanceDirection.DEBIT.value),
    ('1409', '边角废料', AccountCategory.ASSET.value, BalanceDirection.DEBIT.value),
    ('2202', '应付账款-暂估应付', AccountCategory.LIABILITY.value, BalanceDirection.CREDIT.value),
    ('2202.01', '应付账款-正式应付', AccountCategory.LIABILITY.value, BalanceDirection.CREDIT.value),
    ('2221.01', '应交税费-进项税额', AccountCategory.ASSET.value, BalanceDirection.DEBIT.value),
    ('2221.02', '应交税费-销项税额', AccountCategory.LIABILITY.value, BalanceDirection.CREDIT.value),
    ('4103', '本年利润', AccountCategory.EQUITY.value, BalanceDirection.CREDIT.value),
    ('5001', '生产成本-基本生产', AccountCategory.COST.value, BalanceDirection.DEBIT.value),
    ('5101', '制造费用-已分配', AccountCategory.COST.value, BalanceDirection.DEBIT.value),
    ('5201', '生产成本差异', AccountCategory.COST.value, BalanceDirection.DEBIT.value),
    ('5202', '采购价格差异', AccountCategory.COST.value, BalanceDirection.DEBIT.value),
    ('6001', '主营业务收入', AccountCategory.PROFIT_LOSS.value, BalanceDirection.CREDIT.value),
    ('6401', '主营业务成本', AccountCategory.PROFIT_LOSS.value, BalanceDirection.DEBIT.value),
)


class ErpKernelService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            return ctx.user_id
        except (AttributeError, ContextDoesNotExistError, LookupError):
            return None

    @staticmethod
    def _doc_no(prefix: str) -> str:
        return f'{prefix}-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6].upper()}'

    @staticmethod
    async def _lock_org(db: AsyncSession, org_id: int) -> KernelOrg:
        org = await db.scalar(
            select(KernelOrg)
            .where(KernelOrg.id == org_id, KernelOrg.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not org:
            raise errors.NotFoundError(msg='KERNEL_ORG_NOT_FOUND')
        return org

    @staticmethod
    async def _period_for_date(db: AsyncSession, org_id: int, business_date: date, *, require_open: bool = True) -> KernelPeriod:
        period = await db.scalar(
            select(KernelPeriod)
            .where(
                KernelPeriod.org_id == org_id,
                KernelPeriod.start_date <= business_date,
                KernelPeriod.end_date >= business_date,
                KernelPeriod.deleted == 0,
            )
            .order_by(KernelPeriod.id.desc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not period:
            raise errors.ConflictError(msg='KERNEL_PERIOD_NOT_FOUND')
        if require_open and period.status != PeriodStatus.OPEN.value:
            raise errors.ConflictError(msg='FINANCE_PERIOD_CLOSED')
        return period

    @staticmethod
    async def _get_or_create_location(
        db: AsyncSession,
        org_id: int,
        code: str,
        name: str,
        location_kind: str,
        *,
        work_order_no: str | None = None,
        allow_negative: bool = False,
    ) -> KernelLocation:
        loc = await db.scalar(
            select(KernelLocation)
            .where(KernelLocation.org_id == org_id, KernelLocation.code == code, KernelLocation.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if loc:
            return loc
        loc = KernelLocation(
            org_id=org_id,
            code=code,
            name=name,
            location_kind=location_kind,
            work_order_no=work_order_no,
            allow_negative=allow_negative,
        )
        db.add(loc)
        await db.flush()
        return loc

    @staticmethod
    async def ensure_wip_location(db: AsyncSession, org_id: int, work_order_no: str) -> KernelLocation:
        wo = work_order_no.strip().upper()
        return await ErpKernelService._get_or_create_location(
            db,
            org_id,
            f'WIP:{wo}',
            f'工单在制位 {wo}',
            LocationKind.WIP_ORDER.value,
            work_order_no=wo,
            allow_negative=False,
        )

    @staticmethod
    async def _lock_balance(
        db: AsyncSession,
        org_id: int,
        location_id: int,
        material_code: str,
        material_name: str,
        lot_no: str,
        default_unit_cost: Decimal = Decimal('0'),
    ) -> KernelStockWipBalance:
        norm_lot = (lot_no or '').strip().upper()
        bal = await db.scalar(
            select(KernelStockWipBalance)
            .where(
                KernelStockWipBalance.org_id == org_id,
                KernelStockWipBalance.location_id == location_id,
                KernelStockWipBalance.material_code == material_code,
                KernelStockWipBalance.lot_no == norm_lot,
                KernelStockWipBalance.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if bal is None:
            bal = KernelStockWipBalance(
                org_id=org_id,
                location_id=location_id,
                material_code=material_code,
                material_name=material_name,
                lot_no=norm_lot,
                quantity=Decimal('0'),
                unit_cost=_q(default_unit_cost),
                version=1,
            )
            db.add(bal)
            await db.flush()
        return bal

    @staticmethod
    def _validate_kind_match(allowed: str, actual: str, side: str, mt_code: str) -> None:
        if allowed == '*':
            return
        allowed_set = set(allowed.split('|'))
        if actual not in allowed_set:
            raise errors.ConflictError(msg=f'KERNEL_INVALID_{side}_LOCATION_FOR_{mt_code}')

    @staticmethod
    async def _ensure_wo_not_settled(db: AsyncSession, org_id: int, work_order_no: str | None) -> None:
        if not work_order_no:
            return
        settled_id = await db.scalar(
            select(KernelWorkOrderSettlement.id)
            .where(
                KernelWorkOrderSettlement.org_id == org_id,
                KernelWorkOrderSettlement.work_order_no == work_order_no,
                KernelWorkOrderSettlement.deleted == 0,
            )
            .limit(1)
        )
        if settled_id is not None:
            raise errors.ConflictError(msg='WORK_ORDER_ALREADY_SETTLED')

    @staticmethod
    def _payload_matches_ledger(existing: KernelStockWipLedger, req: PostMovementRequest) -> bool:
        return (
            existing.org_id == req.org_id
            and existing.movement_type_code == req.movement_type_code
            and existing.material_code == req.material_code
            and existing.from_location_id == req.from_location_id
            and existing.to_location_id == req.to_location_id
            and _q(existing.quantity) == _q(req.quantity)
            and existing.lot_no == req.lot_no
            and existing.work_order_no == req.work_order_no
            and (existing.partner_code or None) == (req.partner_code or None)
        )

    @staticmethod
    async def _ensure_account(
        db: AsyncSession,
        org_id: int,
        code: str,
        name: str,
        category: str,
        normal_direction: str,
    ) -> KernelGlAccount:
        acct = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == org_id,
                KernelGlAccount.code == code,
                KernelGlAccount.deleted == 0,
            )
        )
        if not acct:
            acct = KernelGlAccount(
                org_id=org_id,
                code=code,
                name=name,
                category=category,
                normal_direction=normal_direction,
            )
            db.add(acct)
            await db.flush()
        return acct

    @staticmethod
    def _is_pnl_or_variance_account(acct: KernelGlAccount) -> bool:
        return acct.category == AccountCategory.PROFIT_LOSS.value or (
            acct.category == AccountCategory.COST.value and acct.code not in ('5001', '5101')
        )

    @staticmethod
    async def _post_journal_pair(
        db: AsyncSession,
        *,
        org_id: int,
        period_id: int,
        posting_date: date,
        debit_account: KernelGlAccount,
        credit_account: KernelGlAccount,
        amount: Decimal,
        quantity: Decimal = Decimal('0'),
        material_code: str | None = None,
        work_order_no: str | None = None,
        partner_code: str | None = None,
        source_ledger_id: int | None = None,
        reversal_of_voucher_no: str | None = None,
        summary: str = '',
        voucher_no: str | None = None,
    ) -> str:
        vno = voucher_no or ErpKernelService._doc_no('VCH')
        amt = _q(amount)
        qty = _q(quantity)
        db.add_all([
            KernelUniversalJournal(
                voucher_no=vno,
                line_no=1,
                org_id=org_id,
                period_id=period_id,
                posting_date=posting_date,
                account_id=debit_account.id,
                account_code=debit_account.code,
                account_name=debit_account.name,
                debit_amount=amt,
                credit_amount=Decimal('0'),
                quantity=qty,
                material_code=material_code,
                work_order_no=work_order_no,
                partner_code=partner_code,
                source_ledger_id=source_ledger_id,
                reversal_of_voucher_no=reversal_of_voucher_no,
                summary=summary,
            ),
            KernelUniversalJournal(
                voucher_no=vno,
                line_no=2,
                org_id=org_id,
                period_id=period_id,
                posting_date=posting_date,
                account_id=credit_account.id,
                account_code=credit_account.code,
                account_name=credit_account.name,
                debit_amount=Decimal('0'),
                credit_amount=amt,
                quantity=qty,
                material_code=material_code,
                work_order_no=work_order_no,
                partner_code=partner_code,
                source_ledger_id=source_ledger_id,
                reversal_of_voucher_no=reversal_of_voucher_no,
                summary=summary,
            ),
        ])
        await db.flush()
        return vno

    @staticmethod
    @_kernel_conflicts
    async def bootstrap_discrete_demo(db: AsyncSession, req: BootstrapDiscreteDemoRequest) -> BootstrapDemoResult:
        """Idempotently initialize SAP-inspired kernel for 铁芯 / 壳体 / 顶盖 discrete manufacturing."""
        org = await db.scalar(
            select(KernelOrg)
            .where(
                KernelOrg.company_code == req.company_code,
                KernelOrg.plant_code == req.plant_code,
                KernelOrg.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not org:
            org = KernelOrg(
                company_code=req.company_code,
                company_name=req.company_name,
                plant_code=req.plant_code,
                plant_name=req.plant_name,
            )
            db.add(org)
            await db.flush()

        today = timezone.now().date()
        period_code = (req.period_code or f'{today:%Y-%m}').upper()
        last_day = calendar.monthrange(today.year, today.month)[1]
        period = await db.scalar(
            select(KernelPeriod)
            .where(KernelPeriod.org_id == org.id, KernelPeriod.period_code == period_code, KernelPeriod.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not period:
            period = KernelPeriod(
                org_id=org.id,
                period_code=period_code,
                start_date=date(today.year, today.month, 1),
                end_date=date(today.year, today.month, last_day),
            )
            db.add(period)
            await db.flush()

        # Movement types
        mt_count = 0
        for code, name, rev, fk, tk, req_wo, gen_acct, is_rev in MOVEMENT_TYPE_SEEDS:
            mt = await db.scalar(select(KernelMovementType).where(KernelMovementType.code == code))
            if not mt:
                db.add(
                    KernelMovementType(
                        code=code,
                        name=name,
                        reverse_code=rev,
                        from_kind=fk,
                        to_kind=tk,
                        requires_work_order=req_wo,
                        generates_accounting=gen_acct,
                        is_reversal=is_rev,
                    )
                )
            mt_count += 1
        await db.flush()

        # GL accounts (COA)
        accounts: dict[str, KernelGlAccount] = {}
        for code, name, cat, direction in GL_ACCOUNT_SEEDS:
            acct = await db.scalar(
                select(KernelGlAccount).where(
                    KernelGlAccount.org_id == org.id, KernelGlAccount.code == code, KernelGlAccount.deleted == 0
                )
            )
            if not acct:
                acct = KernelGlAccount(
                    org_id=org.id, code=code, name=name, category=cat, normal_direction=direction
                )
                db.add(acct)
                await db.flush()
            accounts[code] = acct

        # Mini-OBYC account determination rules
        obyc_specs = (
            ('101', 'RAW', '1403', '2202', '采购入库 {material_code}'),
            ('102', 'RAW', '1403', '2202', '采购入库红冲 {material_code}'),
            ('101', 'FG', '1405', '5001', '完工成品入库 {material_code}'),
            ('102', 'FG', '1405', '5001', '完工入库红冲 {material_code}'),
            ('261', 'RAW', '5001', '1403', '工单领料/倒冲 {material_code}'),
            ('262', 'RAW', '5001', '1403', '工单退料/倒冲红冲 {material_code}'),
            ('531', 'OFFCUT', '1409', '5001', '边角废料回收 {material_code}'),
            ('532', 'OFFCUT', '1409', '5001', '边角料回收红冲 {material_code}'),
            ('551', 'RAW', '5201', '5001', '报废核销 {material_code}'),
            ('552', 'RAW', '5201', '5001', '报废红冲 {material_code}'),
            ('551', 'FG', '5201', '1405', '成品报废核销 {material_code}'),
            ('552', 'FG', '5201', '1405', '成品报废红冲 {material_code}'),
            ('551', 'OFFCUT', '5201', '1409', '边角料报废核销 {material_code}'),
            ('552', 'OFFCUT', '5201', '1409', '边角料报废红冲 {material_code}'),
            ('601', 'FG', '6401', '1405', '销售发货结转成本 {material_code}'),
            ('602', 'FG', '6401', '1405', '销售发货红冲 {material_code}'),
            ('601', 'RAW', '6401', '1403', '原料销售出库结转成本 {material_code}'),
            ('602', 'RAW', '6401', '1403', '原料销售红冲 {material_code}'),
        )
        for mt_code, val_cls, dr_code, cr_code, tpl in obyc_specs:
            exists = await db.scalar(
                select(KernelAccountRule.id).where(
                    KernelAccountRule.org_id == org.id,
                    KernelAccountRule.movement_type_code == mt_code,
                    KernelAccountRule.valuation_class == val_cls,
                    KernelAccountRule.deleted == 0,
                )
            )
            if not exists:
                db.add(
                    KernelAccountRule(
                        org_id=org.id,
                        movement_type_code=mt_code,
                        valuation_class=val_cls,
                        debit_account_id=accounts[dr_code].id,
                        credit_account_id=accounts[cr_code].id,
                        summary_template=tpl,
                    )
                )
        await db.flush()

        # Core locations (physical + virtual)
        loc_specs = (
            ('WH-RAW', '主原料仓(硅钢/铝卷)', LocationKind.STORAGE.value, False),
            ('LS-STAMP-01', '冲压与装配线边仓', LocationKind.LINE_SIDE.value, False),
            ('WH-FG', '成品仓(铁芯/壳体/顶盖)', LocationKind.STORAGE.value, False),
            ('WH-OFFCUT', '边角废料过磅库', LocationKind.OFFCUT.value, False),
            ('VIRT-SUPPLIER', '外部供应商虚拟位', LocationKind.SUPPLIER_EXTERNAL.value, True),
            ('VIRT-TRANSFORM', '生产转化虚拟位', LocationKind.PRODUCTION_TRANSFORM.value, True),
            ('VIRT-SCRAP', '虚拟报废核销位', LocationKind.SCRAP.value, True),
            ('VIRT-CUSTOMER', '外部客户虚拟位', LocationKind.CUSTOMER_EXTERNAL.value, True),
        )
        locs: dict[str, KernelLocation] = {}
        for code, name, kind, allow_neg in loc_specs:
            locs[code] = await ErpKernelService._get_or_create_location(
                db, org.id, code, name, kind, allow_negative=allow_neg
            )

        # Hybrid BOM issue profiles for 顶盖 (FG-TOPCOVER) & 铁芯 (FG-CORE)
        profile_specs = (
            ('FG-TOPCOVER', '电池顶盖', 'RM-ALU-COIL', '铝卷主材(kg)', IssueMode.DIRECT.value, Decimal('0.180000'), 'RAW', Decimal('22.000000'), Decimal('0'), True, ShortagePolicy.BACKLOG.value, None, None, False),
            ('FG-TOPCOVER', '电池顶盖', 'CMP-VENT-VALVE', '防爆阀(关键件)', IssueMode.BACKFLUSH_OP.value, Decimal('1.000000'), 'RAW', Decimal('1.800000'), Decimal('0'), True, ShortagePolicy.BACKLOG.value, locs['LS-STAMP-01'].id, 'OP-ASM', True),
            ('FG-TOPCOVER', '电池顶盖', 'CMP-SEAL-RING', '密封圈', IssueMode.BACKFLUSH_COMPLETE.value, Decimal('2.000000'), 'RAW', Decimal('0.250000'), Decimal('0.010000'), True, ShortagePolicy.BACKLOG.value, locs['LS-STAMP-01'].id, None, False),
            ('FG-TOPCOVER', '电池顶盖', 'PKG-TRAY', '吸塑盘(包材)', IssueMode.BACKFLUSH_COMPLETE.value, Decimal('1.000000'), 'RAW', Decimal('0.600000'), Decimal('0'), False, ShortagePolicy.BACKLOG.value, locs['LS-STAMP-01'].id, None, False),
            ('FG-TOPCOVER', '电池顶盖', 'CON-STAMP-OIL', '冲压油(通用耗材)', IssueMode.OVERHEAD_EXPENSE.value, Decimal('0.005000'), 'RAW', Decimal('12.000000'), Decimal('0'), False, ShortagePolicy.BACKLOG.value, None, None, False),
            ('FG-CORE', '电机定子铁芯', 'RM-SILICON-COIL', '硅钢卷(kg)', IssueMode.DIRECT.value, Decimal('2.400000'), 'RAW', Decimal('8.500000'), Decimal('0'), True, ShortagePolicy.BACKLOG.value, None, None, False),
            ('FG-CORE', '电机定子铁芯', 'CMP-INS-PAPER', '绝缘纸', IssueMode.BACKFLUSH_COMPLETE.value, Decimal('1.000000'), 'RAW', Decimal('0.800000'), Decimal('0.020000'), True, ShortagePolicy.BACKLOG.value, locs['LS-STAMP-01'].id, None, False),
            ('FG-CORE', '电机定子铁芯', 'CMP-CLEAT', '扣片', IssueMode.BACKFLUSH_COMPLETE.value, Decimal('4.000000'), 'RAW', Decimal('0.150000'), Decimal('0'), True, ShortagePolicy.BACKLOG.value, locs['LS-STAMP-01'].id, None, False),
        )
        for pcode, pname, ccode, cname, imode, qpu, vcls, cost, srate, bf_scrap, sp, ls_id, op_code, req_lot in profile_specs:
            exists = await db.scalar(
                select(KernelBackflushProfile.id).where(
                    KernelBackflushProfile.org_id == org.id,
                    KernelBackflushProfile.product_code == pcode,
                    KernelBackflushProfile.component_code == ccode,
                    KernelBackflushProfile.deleted == 0,
                )
            )
            if not exists:
                db.add(
                    KernelBackflushProfile(
                        org_id=org.id,
                        product_code=pcode,
                        product_name=pname,
                        component_code=ccode,
                        component_name=cname,
                        issue_mode=imode,
                        qty_per_unit=qpu,
                        valuation_class=vcls,
                        standard_unit_cost=cost,
                        scrap_rate=srate,
                        backflush_on_scrap=bf_scrap,
                        shortage_policy=sp,
                        line_side_location_id=ls_id,
                        operation_code=op_code,
                        require_lot_binding=req_lot,
                    )
                )
        await db.flush()

        # Optional initial stock seeding via 101 so the user can immediately test flows
        seeded = 0
        if req.seed_initial_stock:
            seed_items = (
                ('RM-ALU-COIL', '铝卷主材(kg)', 'LOT-ALU-2026A', Decimal('500'), Decimal('22.00')),
                ('RM-SILICON-COIL', '硅钢卷(kg)', 'LOT-SI-2026A', Decimal('1000'), Decimal('8.50')),
                ('CMP-VENT-VALVE', '防爆阀(关键件)', 'LOT-VALVE-01', Decimal('500'), Decimal('1.80')),
                ('CMP-SEAL-RING', '密封圈', '', Decimal('2000'), Decimal('0.25')),
                ('PKG-TRAY', '吸塑盘(包材)', '', Decimal('500'), Decimal('0.60')),
                ('CMP-INS-PAPER', '绝缘纸', '', Decimal('1000'), Decimal('0.80')),
                ('CMP-CLEAT', '扣片', '', Decimal('4000'), Decimal('0.15')),
            )
            for mcode, mname, lot_no, qty, ucost in seed_items:
                idem = f'SEED:101:{org.id}:{mcode}:{lot_no or "NONE"}'
                existing = await db.scalar(
                    select(KernelStockWipLedger.id).where(KernelStockWipLedger.idempotency_key == idem)
                )
                if not existing:
                    await ErpKernelService.post_movement(
                        db,
                        PostMovementRequest(
                            org_id=org.id,
                            business_date=today,
                            movement_type_code='101',
                            material_code=mcode,
                            material_name=mname,
                            valuation_class='RAW',
                            from_location_id=locs['VIRT-SUPPLIER'].id,
                            to_location_id=locs['WH-RAW'].id,
                            quantity=qty,
                            unit_cost=ucost,
                            lot_no=lot_no,
                            reason_code='INIT_SEED',
                            reference_type='BOOTSTRAP',
                            reference_no=period_code,
                            idempotency_key=idem,
                        ),
                    )
                    seeded += 1

        return BootstrapDemoResult(
            org=KernelOrgDetail.model_validate(org),
            period=KernelPeriodDetail.model_validate(period),
            location_count=len(locs),
            movement_type_count=mt_count,
            account_count=len(accounts),
            rule_count=len(obyc_specs),
            profile_count=len(profile_specs),
            seeded_stock_docs=seeded,
        )

    @staticmethod
    @_kernel_conflicts
    async def create_period(db: AsyncSession, req: CreatePeriodRequest) -> KernelPeriodDetail:
        await ErpKernelService._lock_org(db, req.org_id)
        if req.end_date < req.start_date:
            raise errors.RequestError(msg='KERNEL_INVALID_PERIOD_RANGE')
        exists = await db.scalar(
            select(KernelPeriod.id).where(
                KernelPeriod.org_id == req.org_id,
                KernelPeriod.period_code == req.period_code,
                KernelPeriod.deleted == 0,
            )
        )
        if exists:
            raise errors.ConflictError(msg='KERNEL_PERIOD_EXISTS')
        period = KernelPeriod(
            org_id=req.org_id,
            period_code=req.period_code,
            start_date=req.start_date,
            end_date=req.end_date,
        )
        db.add(period)
        await db.flush()
        return KernelPeriodDetail.model_validate(period)

    @staticmethod
    @_kernel_conflicts
    async def upsert_backflush_profile(
        db: AsyncSession, req: CreateBackflushProfileRequest
    ) -> KernelBackflushProfileDetail:
        await ErpKernelService._lock_org(db, req.org_id)
        issue_mode_val = req.issue_mode.value if hasattr(req.issue_mode, 'value') else str(req.issue_mode)
        shortage_policy_val = (
            req.shortage_policy.value if hasattr(req.shortage_policy, 'value') else str(req.shortage_policy)
        )
        if issue_mode_val in (IssueMode.BACKFLUSH_OP.value, IssueMode.BACKFLUSH_COMPLETE.value) and not req.line_side_location_id:
            raise errors.RequestError(msg='KERNEL_LINE_SIDE_LOCATION_REQUIRED')
        if req.line_side_location_id:
            loc = await db.get(KernelLocation, req.line_side_location_id)
            if not loc or loc.deleted or loc.org_id != req.org_id or loc.location_kind != LocationKind.LINE_SIDE.value:
                raise errors.ConflictError(msg='KERNEL_INVALID_LINE_SIDE_LOCATION')
        row = await db.scalar(
            select(KernelBackflushProfile)
            .where(
                KernelBackflushProfile.org_id == req.org_id,
                KernelBackflushProfile.product_code == req.product_code,
                KernelBackflushProfile.component_code == req.component_code,
                KernelBackflushProfile.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not row:
            row = KernelBackflushProfile(
                org_id=req.org_id,
                product_code=req.product_code,
                product_name=req.product_name,
                component_code=req.component_code,
                component_name=req.component_name,
                issue_mode=issue_mode_val,
                qty_per_unit=_q(req.qty_per_unit),
                valuation_class=req.valuation_class,
                standard_unit_cost=_q(req.standard_unit_cost),
                scrap_rate=_q(req.scrap_rate),
                backflush_on_scrap=req.backflush_on_scrap,
                shortage_policy=shortage_policy_val,
                line_side_location_id=req.line_side_location_id,
                operation_code=(req.operation_code or '').strip().upper() or None,
                require_lot_binding=req.require_lot_binding,
            )
            db.add(row)
        else:
            row.product_name = req.product_name
            row.component_name = req.component_name
            row.issue_mode = issue_mode_val
            row.qty_per_unit = _q(req.qty_per_unit)
            row.valuation_class = req.valuation_class
            row.standard_unit_cost = _q(req.standard_unit_cost)
            row.scrap_rate = _q(req.scrap_rate)
            row.backflush_on_scrap = req.backflush_on_scrap
            row.shortage_policy = shortage_policy_val
            row.line_side_location_id = req.line_side_location_id
            row.operation_code = (req.operation_code or '').strip().upper() or None
            row.require_lot_binding = req.require_lot_binding
        await db.flush()
        return KernelBackflushProfileDetail.model_validate(row)

    @staticmethod
    async def _ledger_detail(db: AsyncSession, ledger: KernelStockWipLedger) -> KernelStockWipLedgerDetail:
        locs = (
            await db.scalars(
                select(KernelLocation).where(KernelLocation.id.in_([ledger.from_location_id, ledger.to_location_id]))
            )
        ).all()
        by_id = {loc.id: loc.code for loc in locs}
        reversed_id = await db.scalar(
            select(KernelStockWipLedger.id).where(KernelStockWipLedger.reversal_of_id == ledger.id).limit(1)
        )
        detail = KernelStockWipLedgerDetail.model_validate(ledger)
        detail.from_location_code = by_id.get(ledger.from_location_id, '')
        detail.to_location_code = by_id.get(ledger.to_location_id, '')
        detail.is_reversed = reversed_id is not None
        return detail

    @staticmethod
    @_kernel_conflicts
    async def post_movement(
        db: AsyncSession,
        req: PostMovementRequest,
        *,
        _reversal_of_id: int | None = None,
        _override_voucher_amount: Decimal | None = None,
        _reversal_of_voucher_no: str | None = None,
    ) -> KernelStockWipLedgerDetail:
        """Unified SAP-style atomic movement + Mini-OBYC + Mini-ACDOCA posting."""
        await ErpKernelService._lock_org(db, req.org_id)

        existing = await db.scalar(
            select(KernelStockWipLedger)
            .where(KernelStockWipLedger.idempotency_key == req.idempotency_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing:
            if not ErpKernelService._payload_matches_ledger(existing, req):
                raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')
            return await ErpKernelService._ledger_detail(db, existing)

        period = await ErpKernelService._period_for_date(db, req.org_id, req.business_date, require_open=True)
        await ErpKernelService._ensure_wo_not_settled(db, req.org_id, req.work_order_no)
        mt = await db.scalar(
            select(KernelMovementType).where(
                KernelMovementType.code == req.movement_type_code, KernelMovementType.deleted == 0
            )
        )
        if not mt:
            raise errors.NotFoundError(msg='KERNEL_MOVEMENT_TYPE_NOT_FOUND')
        if req.from_location_id == req.to_location_id:
            raise errors.RequestError(msg='KERNEL_SAME_SOURCE_AND_TARGET')

        loc_ids = sorted({req.from_location_id, req.to_location_id})
        loc_rows = (
            await db.scalars(
                select(KernelLocation)
                .where(KernelLocation.id.in_(loc_ids), KernelLocation.org_id == req.org_id, KernelLocation.deleted == 0)
                .order_by(KernelLocation.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        loc_map = {loc.id: loc for loc in loc_rows}
        if len(loc_map) != 2:
            raise errors.NotFoundError(msg='KERNEL_LOCATION_NOT_FOUND')
        from_loc = loc_map[req.from_location_id]
        to_loc = loc_map[req.to_location_id]

        ErpKernelService._validate_kind_match(mt.from_kind, from_loc.location_kind, 'FROM', mt.code)
        ErpKernelService._validate_kind_match(mt.to_kind, to_loc.location_kind, 'TO', mt.code)

        if mt.requires_work_order and not req.work_order_no:
            raise errors.RequestError(msg='KERNEL_WORK_ORDER_REQUIRED')
        if from_loc.location_kind == LocationKind.WIP_ORDER.value and req.work_order_no:
            if from_loc.work_order_no != req.work_order_no:
                raise errors.ConflictError(msg='KERNEL_WIP_LOCATION_WO_MISMATCH')
        if to_loc.location_kind == LocationKind.WIP_ORDER.value and req.work_order_no:
            if to_loc.work_order_no != req.work_order_no:
                raise errors.ConflictError(msg='KERNEL_WIP_LOCATION_WO_MISMATCH')

        # Lock balances in strictly sorted location_id order to prevent AB-BA deadlocks
        bal_map: dict[int, KernelStockWipBalance] = {}
        for lid in loc_ids:
            bal_map[lid] = await ErpKernelService._lock_balance(
                db,
                req.org_id,
                lid,
                req.material_code,
                req.material_name,
                req.lot_no,
                req.unit_cost or Decimal('0'),
            )
        from_bal = bal_map[from_loc.id]
        to_bal = bal_map[to_loc.id]

        qty = _q(req.quantity)
        if not from_loc.allow_negative and from_bal.quantity - qty < 0:
            raise errors.ConflictError(
                msg='LINE_SIDE_STOCK_INSUFFICIENT'
                if from_loc.location_kind == LocationKind.LINE_SIDE.value
                else 'INSUFFICIENT_STOCK_AT_LOCATION'
            )

        # Compute moving average cost cleanly
        if req.unit_cost is not None:
            unit_cost = _q(req.unit_cost)
        elif from_bal.unit_cost > 0:
            unit_cost = _q(from_bal.unit_cost)
        else:
            unit_cost = _q(to_bal.unit_cost)
        amount = _q(_override_voucher_amount if _override_voucher_amount is not None else qty * unit_cost)

        # Update target moving average cost on positive inflow
        prev_to_qty = _q(to_bal.quantity)
        next_to_qty = _q(prev_to_qty + qty)
        if next_to_qty > 0 and unit_cost > 0 and not to_loc.allow_negative:
            total_val = (max(prev_to_qty, Decimal('0')) * _q(to_bal.unit_cost)) + (qty * unit_cost)
            denom = max(prev_to_qty, Decimal('0')) + qty
            to_bal.unit_cost = _q(total_val / denom) if denom > 0 else unit_cost
        elif unit_cost > 0 and to_bal.unit_cost == 0:
            to_bal.unit_cost = unit_cost

        # Recompute moving average when reversing an inbound receipt (102/532)
        if _reversal_of_id is not None and mt.code in ('102', '532') and not from_loc.allow_negative:
            prev_from_qty = _q(from_bal.quantity)
            rem_from_qty = _q(prev_from_qty - qty)
            if rem_from_qty > 0:
                prev_from_val = _q(prev_from_qty * _q(from_bal.unit_cost))
                rem_val = max(_q(prev_from_val - amount), Decimal('0'))
                from_bal.unit_cost = _q(rem_val / rem_from_qty)
            else:
                from_bal.unit_cost = Decimal('0')

        from_bal.quantity = _q(from_bal.quantity - qty)
        from_bal.version += 1
        to_bal.quantity = next_to_qty
        to_bal.version += 1

        ledger = KernelStockWipLedger(
            doc_no=ErpKernelService._doc_no(f'MD{mt.code}'),
            org_id=req.org_id,
            period_id=period.id,
            business_date=req.business_date,
            movement_type_code=mt.code,
            material_code=req.material_code,
            material_name=req.material_name,
            valuation_class=req.valuation_class,
            from_location_id=from_loc.id,
            to_location_id=to_loc.id,
            quantity=qty,
            unit_cost=unit_cost,
            amount=amount,
            idempotency_key=req.idempotency_key,
            lot_no=req.lot_no,
            serial_no=req.serial_no,
            work_order_no=req.work_order_no,
            operation_code=req.operation_code,
            partner_code=req.partner_code,
            partner_name=req.partner_name,
            reason_code=req.reason_code,
            reference_type=req.reference_type,
            reference_no=req.reference_no,
            reversal_of_id=_reversal_of_id,
            operator_id=ErpKernelService._operator_id(),
        )
        db.add(ledger)
        await db.flush()

        # Mini-OBYC -> Mini-ACDOCA universal journal posting in the SAME transaction
        if mt.generates_accounting and amount > 0:
            rule = await db.scalar(
                select(KernelAccountRule).where(
                    KernelAccountRule.org_id == req.org_id,
                    KernelAccountRule.movement_type_code == mt.code,
                    KernelAccountRule.valuation_class == req.valuation_class,
                    KernelAccountRule.deleted == 0,
                )
            )
            if not rule:
                raise errors.ConflictError(msg=f'KERNEL_OBYC_RULE_MISSING:{mt.code}:{req.valuation_class}')
            acct_rows = (
                await db.scalars(
                    select(KernelGlAccount).where(
                        KernelGlAccount.id.in_([rule.debit_account_id, rule.credit_account_id]),
                        KernelGlAccount.deleted == 0,
                    )
                )
            ).all()
            accts = {a.id: a for a in acct_rows}
            dr_acct = accts.get(rule.debit_account_id)
            cr_acct = accts.get(rule.credit_account_id)
            if not dr_acct or not cr_acct or not dr_acct.is_leaf or not cr_acct.is_leaf:
                raise errors.ConflictError(msg='KERNEL_OBYC_ACCOUNT_INVALID')
            # Scrap (551/552) credits WIP (5001) only when originating from WIP_ORDER; warehouse/line-side credits inventory
            if mt.code in ('551', '552'):
                stock_loc = from_loc if mt.code == '551' else to_loc
                if stock_loc.location_kind == LocationKind.WIP_ORDER.value:
                    if not req.work_order_no:
                        raise errors.RequestError(msg='KERNEL_WORK_ORDER_REQUIRED')
                else:
                    inv_code = {'RAW': '1403', 'FG': '1405', 'OFFCUT': '1409'}.get(req.valuation_class)
                    if inv_code:
                        inv_acct = await db.scalar(
                            select(KernelGlAccount).where(
                                KernelGlAccount.org_id == req.org_id,
                                KernelGlAccount.code == inv_code,
                                KernelGlAccount.deleted == 0,
                            )
                        )
                        if not inv_acct or not inv_acct.is_leaf:
                            raise errors.ConflictError(msg=f'KERNEL_GL_ACCOUNT_MISSING:{inv_code}')
                        cr_acct = inv_acct
            sign = Decimal('-1') if mt.is_reversal else Decimal('1')
            signed_amt = _q(amount * sign)
            signed_qty = _q(qty * sign)
            summary = rule.summary_template.format(
                movement_type=mt.code, material_code=req.material_code, work_order_no=req.work_order_no or ''
            )
            await ErpKernelService._post_journal_pair(
                db,
                org_id=req.org_id,
                period_id=period.id,
                posting_date=req.business_date,
                debit_account=dr_acct,
                credit_account=cr_acct,
                amount=signed_amt,
                quantity=signed_qty,
                material_code=req.material_code,
                work_order_no=req.work_order_no,
                partner_code=req.partner_code,
                source_ledger_id=ledger.id,
                reversal_of_voucher_no=_reversal_of_voucher_no,
                summary=summary,
            )

        return await ErpKernelService._ledger_detail(db, ledger)

    @staticmethod
    @_kernel_conflicts
    async def reverse_movement(
        db: AsyncSession, ledger_id: int, req: ReverseMovementRequest
    ) -> KernelStockWipLedgerDetail:
        # Read without lock first to preserve canonical KernelOrg -> KernelStockWipLedger lock order
        hint = await db.scalar(
            select(KernelStockWipLedger).where(
                KernelStockWipLedger.id == ledger_id, KernelStockWipLedger.deleted == 0
            )
        )
        if not hint:
            raise errors.NotFoundError(msg='KERNEL_LEDGER_NOT_FOUND')
        await ErpKernelService._lock_org(db, hint.org_id)

        original = await db.scalar(
            select(KernelStockWipLedger)
            .where(KernelStockWipLedger.id == ledger_id, KernelStockWipLedger.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not original:
            raise errors.NotFoundError(msg='KERNEL_LEDGER_NOT_FOUND')

        # Check idempotency replay BEFORE already_reversed so safe retries return the original reversal
        replay = await db.scalar(
            select(KernelStockWipLedger).where(
                KernelStockWipLedger.idempotency_key == req.idempotency_key,
                KernelStockWipLedger.deleted == 0,
            )
        )
        if replay is not None:
            if replay.reversal_of_id == original.id and replay.org_id == original.org_id:
                return await ErpKernelService._ledger_detail(db, replay)
            raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')

        mt = await db.scalar(
            select(KernelMovementType).where(KernelMovementType.code == original.movement_type_code)
        )
        if not mt or not mt.reverse_code:
            raise errors.ConflictError(msg='KERNEL_MOVEMENT_NOT_REVERSIBLE')
        if original.reversal_of_id is not None or mt.is_reversal:
            raise errors.ConflictError(msg='KERNEL_CANNOT_REVERSE_A_REVERSAL')

        already_reversed = await db.scalar(
            select(KernelStockWipLedger.id)
            .where(KernelStockWipLedger.reversal_of_id == original.id, KernelStockWipLedger.deleted == 0)
            .limit(1)
        )
        if already_reversed:
            raise errors.ConflictError(msg='KERNEL_LEDGER_ALREADY_REVERSED')

        invoiced = await db.scalar(
            select(KernelPartnerInvoiceLine.id)
            .join(KernelPartnerInvoice, KernelPartnerInvoice.id == KernelPartnerInvoiceLine.invoice_id)
            .where(
                KernelPartnerInvoiceLine.source_ledger_id == original.id,
                KernelPartnerInvoiceLine.deleted == 0,
                KernelPartnerInvoice.deleted == 0,
                KernelPartnerInvoice.status != InvoiceStatus.VOIDED.value,
            )
            .limit(1)
        )
        if invoiced:
            raise errors.ConflictError(msg='KERNEL_CANNOT_REVERSE_INVOICED_LEDGER')

        reconciled = await db.scalar(
            select(KernelReconciliationLine.id)
            .where(
                KernelReconciliationLine.ledger_id == original.id,
                KernelReconciliationLine.active_ledger_slot == 0,
                KernelReconciliationLine.deleted == 0,
            )
            .limit(1)
        )
        if reconciled:
            raise errors.ConflictError(msg='KERNEL_CANNOT_REVERSE_RECONCILED_LEDGER')

        orig_vno = await db.scalar(
            select(KernelUniversalJournal.voucher_no)
            .where(KernelUniversalJournal.source_ledger_id == original.id)
            .limit(1)
        )
        return await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=original.org_id,
                business_date=req.business_date,
                movement_type_code=mt.reverse_code,
                material_code=original.material_code,
                material_name=original.material_name,
                valuation_class=original.valuation_class,
                from_location_id=original.to_location_id,
                to_location_id=original.from_location_id,
                quantity=original.quantity,
                unit_cost=original.unit_cost,
                lot_no=original.lot_no,
                serial_no=original.serial_no,
                work_order_no=original.work_order_no,
                operation_code=original.operation_code,
                partner_code=original.partner_code,
                partner_name=original.partner_name,
                reason_code=req.reason_code,
                reference_type='REVERSAL',
                reference_no=original.doc_no,
                idempotency_key=req.idempotency_key,
            ),
            _reversal_of_id=original.id,
            _override_voucher_amount=original.amount,
            _reversal_of_voucher_no=orig_vno,
        )

    @staticmethod
    @_kernel_conflicts
    async def report_and_backflush(db: AsyncSession, req: ReportBackflushRequest) -> ReportBackflushResult:
        """Production report triggering hybrid line-side backflush (BACKLOG or STRICT) + optional 101 FG receipt."""
        await ErpKernelService._lock_org(db, req.org_id)
        await ErpKernelService._period_for_date(db, req.org_id, req.business_date, require_open=True)
        await ErpKernelService._ensure_wo_not_settled(db, req.org_id, req.work_order_no)
        wip_loc = await ErpKernelService.ensure_wip_location(db, req.org_id, req.work_order_no)

        profiles = (
            await db.scalars(
                select(KernelBackflushProfile)
                .where(
                    KernelBackflushProfile.org_id == req.org_id,
                    KernelBackflushProfile.product_code == req.product_code,
                    KernelBackflushProfile.status == 'ACTIVE',
                    KernelBackflushProfile.deleted == 0,
                    KernelBackflushProfile.issue_mode.in_(
                        [IssueMode.BACKFLUSH_OP.value, IssueMode.BACKFLUSH_COMPLETE.value]
                    ),
                )
                .order_by(KernelBackflushProfile.component_code)
            )
        ).all()

        logs: list[KernelBackflushLogDetail] = []
        norm_op = (req.operation_code or '').strip().upper() or None
        comp_lots = {k.strip().upper(): (v or '').strip().upper() for k, v in req.component_lots.items()}
        excluded = {c.strip().upper() for c in (req.excluded_component_codes or []) if c and c.strip()}

        for profile in profiles:
            if profile.component_code.strip().upper() in excluded:
                continue
            if profile.issue_mode == IssueMode.BACKFLUSH_OP.value and profile.operation_code != norm_op:
                continue
            if profile.issue_mode == IssueMode.BACKFLUSH_COMPLETE.value and norm_op is not None:
                continue
            if not profile.line_side_location_id:
                raise errors.ConflictError(msg=f'KERNEL_LINE_SIDE_LOCATION_MISSING:{profile.component_code}')

            base_qty = _q(req.good_qty + (req.scrap_qty if profile.backflush_on_scrap else Decimal('0')))
            if base_qty <= 0:
                continue
            required_qty = _q(base_qty * _q(profile.qty_per_unit) * (Decimal('1') + _q(profile.scrap_rate)))
            if required_qty <= 0:
                continue

            lot_no = comp_lots.get(profile.component_code, '')
            if profile.require_lot_binding and not lot_no:
                raise errors.ConflictError(msg=f'KERNEL_COMPONENT_LOT_REQUIRED:{profile.component_code}')

            bf_key = f'{req.idempotency_key}:BF:{profile.component_code}'
            existing_log = await db.scalar(
                select(KernelBackflushLog)
                .where(KernelBackflushLog.idempotency_key == bf_key)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if existing_log:
                if existing_log.org_id != req.org_id or existing_log.work_order_no != req.work_order_no:
                    raise errors.ConflictError(msg='KERNEL_IDEMPOTENCY_CONFLICT')
                logs.append(KernelBackflushLogDetail.model_validate(existing_log))
                continue

            ls_bal = await ErpKernelService._lock_balance(
                db,
                req.org_id,
                profile.line_side_location_id,
                profile.component_code,
                profile.component_name,
                lot_no,
                profile.standard_unit_cost,
            )
            available = max(_q(ls_bal.quantity), Decimal('0'))
            if available < required_qty and profile.shortage_policy == ShortagePolicy.STRICT.value:
                raise errors.ConflictError(msg=f'LINE_SIDE_STOCK_INSUFFICIENT:{profile.component_code}')

            flush_qty = min(available, required_qty)
            shortage_qty = _q(required_qty - flush_qty)
            ledger_id: int | None = None
            if flush_qty > 0:
                ledger_detail = await ErpKernelService.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=req.org_id,
                        business_date=req.business_date,
                        movement_type_code='261',
                        material_code=profile.component_code,
                        material_name=profile.component_name,
                        valuation_class=profile.valuation_class,
                        from_location_id=profile.line_side_location_id,
                        to_location_id=wip_loc.id,
                        quantity=flush_qty,
                        unit_cost=ls_bal.unit_cost if ls_bal.unit_cost > 0 else profile.standard_unit_cost,
                        lot_no=lot_no,
                        work_order_no=req.work_order_no,
                        operation_code=norm_op,
                        reason_code='BACKFLUSH',
                        reference_type='PROD_REPORT',
                        reference_no=req.report_no,
                        idempotency_key=f'{bf_key}:MOV',
                    ),
                )
                ledger_id = ledger_detail.id

            log = KernelBackflushLog(
                org_id=req.org_id,
                report_no=req.report_no,
                work_order_no=req.work_order_no,
                product_code=req.product_code,
                component_code=profile.component_code,
                line_side_location_id=profile.line_side_location_id,
                required_qty=required_qty,
                flushed_qty=flush_qty,
                shortage_qty=shortage_qty,
                idempotency_key=bf_key,
                lot_no=lot_no,
                operation_code=norm_op,
                stock_ledger_id=ledger_id,
                status=BackflushStatus.PARTIAL_BACKLOG.value if shortage_qty > 0 else BackflushStatus.POSTED.value,
            )
            db.add(log)
            await db.flush()
            logs.append(KernelBackflushLogDetail.model_validate(log))

        fg_ledger: KernelStockWipLedgerDetail | None = None
        if req.post_finished_receipt and req.good_qty > 0:
            fg_loc_id = req.fg_location_id
            if not fg_loc_id:
                fg_loc = await db.scalar(
                    select(KernelLocation).where(
                        KernelLocation.org_id == req.org_id,
                        KernelLocation.code == 'WH-FG',
                        KernelLocation.deleted == 0,
                    )
                )
                if not fg_loc:
                    raise errors.NotFoundError(msg='KERNEL_FG_LOCATION_NOT_FOUND')
                fg_loc_id = fg_loc.id
            transform_loc = await ErpKernelService._get_or_create_location(
                db,
                req.org_id,
                'VIRT-TRANSFORM',
                '生产转化虚拟位',
                LocationKind.PRODUCTION_TRANSFORM.value,
                allow_negative=True,
            )
            if req.fg_standard_unit_cost is not None:
                fg_cost = _q(req.fg_standard_unit_cost)
            else:
                all_profiles = (
                    await db.scalars(
                        select(KernelBackflushProfile).where(
                            KernelBackflushProfile.org_id == req.org_id,
                            KernelBackflushProfile.product_code == req.product_code,
                            KernelBackflushProfile.issue_mode != IssueMode.OVERHEAD_EXPENSE.value,
                            KernelBackflushProfile.deleted == 0,
                        )
                    )
                ).all()
                fg_cost = _q(
                    sum((_q(p.qty_per_unit) * _q(p.standard_unit_cost) for p in all_profiles), Decimal('0'))
                )
            fg_ledger = await ErpKernelService.post_movement(
                db,
                PostMovementRequest(
                    org_id=req.org_id,
                    business_date=req.business_date,
                    movement_type_code='101',
                    material_code=req.product_code,
                    material_name=req.product_name or req.product_code,
                    valuation_class='FG',
                    from_location_id=transform_loc.id,
                    to_location_id=fg_loc_id,
                    quantity=req.good_qty,
                    unit_cost=fg_cost,
                    lot_no=req.fg_lot_no,
                    work_order_no=req.work_order_no,
                    reason_code='FINISHED_RECEIPT',
                    reference_type='PROD_REPORT',
                    reference_no=req.report_no,
                    idempotency_key=f'{req.idempotency_key}:FG101',
                ),
            )

        return ReportBackflushResult(
            report_no=req.report_no,
            work_order_no=req.work_order_no,
            logs=logs,
            fg_ledger=fg_ledger,
            wip_location_code=wip_loc.code,
        )

    @staticmethod
    @_kernel_conflicts
    async def clear_backflush_backlog(
        db: AsyncSession, backlog_id: int, req: ClearBacklogRequest
    ) -> KernelBackflushLogDetail:
        hint = await db.scalar(
            select(KernelBackflushLog).where(
                KernelBackflushLog.id == backlog_id, KernelBackflushLog.deleted == 0
            )
        )
        if not hint:
            raise errors.NotFoundError(msg='KERNEL_BACKLOG_NOT_FOUND')
        await ErpKernelService._lock_org(db, hint.org_id)
        log = await db.scalar(
            select(KernelBackflushLog)
            .where(KernelBackflushLog.id == backlog_id, KernelBackflushLog.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not log:
            raise errors.NotFoundError(msg='KERNEL_BACKLOG_NOT_FOUND')
        if log.status == BackflushStatus.CLEARED.value:
            return KernelBackflushLogDetail.model_validate(log)
        if log.status != BackflushStatus.PARTIAL_BACKLOG.value or log.shortage_qty <= 0:
            raise errors.ConflictError(msg='KERNEL_BACKLOG_NOT_OPEN')

        profile = await db.scalar(
            select(KernelBackflushProfile).where(
                KernelBackflushProfile.org_id == log.org_id,
                KernelBackflushProfile.product_code == log.product_code,
                KernelBackflushProfile.component_code == log.component_code,
                KernelBackflushProfile.deleted == 0,
            )
        )
        wip_loc = await ErpKernelService.ensure_wip_location(db, log.org_id, log.work_order_no)
        use_lot = req.lot_no or log.lot_no
        ls_bal = await ErpKernelService._lock_balance(
            db,
            log.org_id,
            log.line_side_location_id,
            log.component_code,
            profile.component_name if profile else log.component_code,
            use_lot,
            profile.standard_unit_cost if profile else Decimal('0'),
        )
        resolved_cost = ls_bal.unit_cost if ls_bal.unit_cost > 0 else (profile.standard_unit_cost if profile else None)
        ledger = await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=log.org_id,
                business_date=req.business_date,
                movement_type_code='261',
                material_code=log.component_code,
                material_name=profile.component_name if profile else log.component_code,
                valuation_class=profile.valuation_class if profile else 'RAW',
                from_location_id=log.line_side_location_id,
                to_location_id=wip_loc.id,
                quantity=log.shortage_qty,
                unit_cost=resolved_cost,
                lot_no=use_lot,
                work_order_no=log.work_order_no,
                operation_code=log.operation_code,
                reason_code='BACKFLUSH_BACKLOG_CLEAR',
                reference_type='BACKLOG',
                reference_no=str(log.id),
                idempotency_key=req.idempotency_key,
            ),
        )
        log.flushed_qty = _q(log.flushed_qty + log.shortage_qty)
        log.shortage_qty = Decimal('0')
        log.stock_ledger_id = ledger.id
        log.status = BackflushStatus.CLEARED.value
        await db.flush()
        return KernelBackflushLogDetail.model_validate(log)

    @staticmethod
    @_kernel_conflicts
    async def recover_offcut(db: AsyncSession, req: RecoverOffcutRequest) -> KernelStockWipLedgerDetail:
        """Move weighed stamping offcuts / aluminum shavings out of WIP via 531."""
        await ErpKernelService._lock_org(db, req.org_id)
        wip_loc = await ErpKernelService.ensure_wip_location(db, req.org_id, req.work_order_no)
        return await ErpKernelService.post_movement(
            db,
            PostMovementRequest(
                org_id=req.org_id,
                business_date=req.business_date,
                movement_type_code='531',
                material_code=req.material_code,
                material_name=req.material_name,
                valuation_class='OFFCUT',
                from_location_id=wip_loc.id,
                to_location_id=req.offcut_location_id,
                quantity=req.quantity,
                unit_cost=req.unit_cost,
                lot_no=req.lot_no,
                work_order_no=req.work_order_no,
                reason_code=req.reason_code,
                reference_type='OFFCUT_WEIGH',
                reference_no=req.work_order_no,
                idempotency_key=req.idempotency_key,
            ),
        )

    @staticmethod
    @_kernel_conflicts
    async def consume_wip_for_completion(
        db: AsyncSession, req: PostMovementRequest
    ) -> KernelStockWipLedgerDetail:
        """Move consumed components from WIP:<WO> to VIRT-TRANSFORM via 109 (quantity only)."""
        await ErpKernelService._lock_org(db, req.org_id)
        transform_loc = await ErpKernelService._get_or_create_location(
            db,
            req.org_id,
            'VIRT-TRANSFORM',
            '生产转化虚拟位',
            LocationKind.PRODUCTION_TRANSFORM.value,
            allow_negative=True,
        )
        req.movement_type_code = '109'
        req.to_location_id = transform_loc.id
        return await ErpKernelService.post_movement(db, req)

    @staticmethod
    @_kernel_conflicts
    async def settle_work_order(
        db: AsyncSession, req: SettleWorkOrderRequest
    ) -> KernelWorkOrderSettlementDetail:
        """Zero-WIP gate settlement: requires no backlog and WIP:<WO> balance == 0 for every material."""
        await ErpKernelService._lock_org(db, req.org_id)
        existing = await db.scalar(
            select(KernelWorkOrderSettlement)
            .where(
                KernelWorkOrderSettlement.org_id == req.org_id,
                KernelWorkOrderSettlement.work_order_no == req.work_order_no,
                KernelWorkOrderSettlement.deleted == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing:
            return KernelWorkOrderSettlementDetail.model_validate(existing)

        period = await ErpKernelService._period_for_date(db, req.org_id, req.business_date, require_open=True)
        wip_loc = await ErpKernelService.ensure_wip_location(db, req.org_id, req.work_order_no)

        open_backlog = await db.scalar(
            select(func.count())
            .select_from(KernelBackflushLog)
            .where(
                KernelBackflushLog.org_id == req.org_id,
                KernelBackflushLog.work_order_no == req.work_order_no,
                KernelBackflushLog.status == BackflushStatus.PARTIAL_BACKLOG.value,
                KernelBackflushLog.deleted == 0,
            )
        )
        if open_backlog and open_backlog > 0:
            raise errors.ConflictError(msg='WORK_ORDER_HAS_OPEN_BACKFLUSH_BACKLOG')

        wip_balances = (
            await db.scalars(
                select(KernelStockWipBalance)
                .where(
                    KernelStockWipBalance.org_id == req.org_id,
                    KernelStockWipBalance.location_id == wip_loc.id,
                    KernelStockWipBalance.deleted == 0,
                )
                .order_by(KernelStockWipBalance.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        remaining = [b for b in wip_balances if _q(b.quantity) != 0]
        if remaining:
            details = [
                {'material_code': b.material_code, 'lot_no': b.lot_no, 'quantity': str(_q(b.quantity))}
                for b in remaining
            ]
            raise errors.ConflictError(msg='WORK_ORDER_WIP_NOT_ZERO', data={'remaining': details})

        # Aggregate actuals from ledger & universal journal for this work order
        wo_ledgers = (
            await db.scalars(
                select(KernelStockWipLedger).where(
                    KernelStockWipLedger.org_id == req.org_id,
                    KernelStockWipLedger.work_order_no == req.work_order_no,
                    KernelStockWipLedger.deleted == 0,
                )
            )
        ).all()
        act_material = Decimal('0')
        offcut_qty = Decimal('0')
        offcut_credit = Decimal('0')
        output_std_cost = Decimal('0')
        for row in wo_ledgers:
            if row.movement_type_code == '261':
                act_material += _q(row.amount)
            elif row.movement_type_code == '262':
                act_material -= _q(row.amount)
            elif row.movement_type_code == '531':
                offcut_qty += _q(row.quantity)
                offcut_credit += _q(row.amount)
            elif row.movement_type_code == '532':
                offcut_qty -= _q(row.quantity)
                offcut_credit -= _q(row.amount)
            elif row.movement_type_code == '101':
                output_std_cost += _q(row.amount)
            elif row.movement_type_code == '102':
                output_std_cost -= _q(row.amount)

        profiles = (
            await db.scalars(
                select(KernelBackflushProfile).where(
                    KernelBackflushProfile.org_id == req.org_id,
                    KernelBackflushProfile.product_code == req.product_code,
                    KernelBackflushProfile.issue_mode != IssueMode.OVERHEAD_EXPENSE.value,
                    KernelBackflushProfile.deleted == 0,
                )
            )
        ).all()
        std_mat_per_unit = sum(
            (_q(p.qty_per_unit) * _q(p.standard_unit_cost) for p in profiles), Decimal('0')
        )
        std_material_cost = _q(std_mat_per_unit * _q(req.good_qty))
        labor_oh = _q(req.labor_overhead_cost)
        price_var = _q(req.price_variance)

        # Residual 5001 balance for this WO (excluding variance already shifted by 551)
        wip_5001 = (
            await db.execute(
                select(
                    func.coalesce(func.sum(KernelUniversalJournal.debit_amount), 0),
                    func.coalesce(func.sum(KernelUniversalJournal.credit_amount), 0),
                ).where(
                    KernelUniversalJournal.org_id == req.org_id,
                    KernelUniversalJournal.work_order_no == req.work_order_no,
                    KernelUniversalJournal.account_code == '5001',
                    KernelUniversalJournal.deleted == 0,
                )
            )
        ).one()
        net_5001 = _q(Decimal(str(wip_5001[0])) - Decimal(str(wip_5001[1])))
        usage_var = _q(net_5001 + labor_oh - price_var)

        settlement_vno: str | None = None
        acct_5001 = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == req.org_id, KernelGlAccount.code == '5001', KernelGlAccount.deleted == 0
            )
        )
        acct_5101 = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == req.org_id, KernelGlAccount.code == '5101', KernelGlAccount.deleted == 0
            )
        )
        acct_5201 = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == req.org_id, KernelGlAccount.code == '5201', KernelGlAccount.deleted == 0
            )
        )
        acct_5202 = await db.scalar(
            select(KernelGlAccount).where(
                KernelGlAccount.org_id == req.org_id, KernelGlAccount.code == '5202', KernelGlAccount.deleted == 0
            )
        )
        if not acct_5001 or not acct_5101 or not acct_5201 or not acct_5202:
            raise errors.ConflictError(msg='KERNEL_SETTLEMENT_ACCOUNT_MISSING')
        if labor_oh > 0:
            settlement_vno = await ErpKernelService._post_journal_pair(
                db,
                org_id=req.org_id,
                period_id=period.id,
                posting_date=req.business_date,
                debit_account=acct_5001,
                credit_account=acct_5101,
                amount=labor_oh,
                work_order_no=req.work_order_no,
                summary=f'工单制造费用与人工归集 {req.work_order_no}',
            )
        if price_var != 0:
            settlement_vno = await ErpKernelService._post_journal_pair(
                db,
                org_id=req.org_id,
                period_id=period.id,
                posting_date=req.business_date,
                debit_account=acct_5202,
                credit_account=acct_5001,
                amount=price_var,
                work_order_no=req.work_order_no,
                summary=f'工单材料价差结转 {req.work_order_no}',
            )
        if usage_var != 0:
            settlement_vno = await ErpKernelService._post_journal_pair(
                db,
                org_id=req.org_id,
                period_id=period.id,
                posting_date=req.business_date,
                debit_account=acct_5201,
                credit_account=acct_5001,
                amount=usage_var,
                work_order_no=req.work_order_no,
                summary=f'工单差异结转 {req.work_order_no}',
            )

        settlement = KernelWorkOrderSettlement(
            org_id=req.org_id,
            period_id=period.id,
            work_order_no=req.work_order_no,
            product_code=req.product_code,
            wip_location_id=wip_loc.id,
            planned_qty=_q(req.planned_qty),
            good_qty=_q(req.good_qty),
            scrap_qty=_q(req.scrap_qty),
            offcut_recovered_qty=_q(offcut_qty),
            std_material_cost=std_material_cost,
            act_material_cost=_q(act_material),
            offcut_credit_amount=_q(offcut_credit),
            labor_overhead_cost=labor_oh,
            output_std_cost=_q(output_std_cost),
            usage_variance=usage_var,
            price_variance=price_var,
            wip_remaining_qty=Decimal('0'),
            settlement_voucher_no=settlement_vno,
            status=SettlementStatus.SETTLED.value,
            settled_at=timezone.now(),
        )
        db.add(settlement)
        await db.flush()
        return KernelWorkOrderSettlementDetail.model_validate(settlement)

    @staticmethod
    @_kernel_conflicts
    async def close_period(
        db: AsyncSession, period_id: int, *, carry_forward_pnl: bool = True
    ) -> KernelPeriodDetail:
        org_id = await db.scalar(
            select(KernelPeriod.org_id).where(KernelPeriod.id == period_id, KernelPeriod.deleted == 0)
        )
        if not org_id:
            raise errors.NotFoundError(msg='KERNEL_PERIOD_NOT_FOUND')
        # Canonical lock order: Org -> Period
        await ErpKernelService._lock_org(db, org_id)
        period = await db.scalar(
            select(KernelPeriod)
            .where(KernelPeriod.id == period_id, KernelPeriod.deleted == 0)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not period:
            raise errors.NotFoundError(msg='KERNEL_PERIOD_NOT_FOUND')
        if period.status == PeriodStatus.CLOSED.value:
            return KernelPeriodDetail.model_validate(period)

        period_end_cutoff = datetime.combine(period.end_date + timedelta(days=1), time.min, tzinfo=timezone.tz_info)
        open_backlog = await db.scalar(
            select(func.count())
            .select_from(KernelBackflushLog)
            .where(
                KernelBackflushLog.org_id == period.org_id,
                KernelBackflushLog.status == BackflushStatus.PARTIAL_BACKLOG.value,
                KernelBackflushLog.created_time < period_end_cutoff,
                KernelBackflushLog.deleted == 0,
            )
        )
        if open_backlog and open_backlog > 0:
            raise errors.ConflictError(msg='KERNEL_CLOSE_BLOCKED_OPEN_BACKLOG')

        tb = await ErpKernelService.trial_balance(db, period.org_id, period.id)
        if not tb.balanced:
            raise errors.ConflictError(msg='KERNEL_CLOSE_TRIAL_BALANCE_UNBALANCED')

        if carry_forward_pnl:
            existing_close = await db.scalar(
                select(KernelUniversalJournal.id)
                .where(
                    KernelUniversalJournal.org_id == period.org_id,
                    KernelUniversalJournal.period_id == period.id,
                    KernelUniversalJournal.voucher_no.startswith('CLO-'),
                    KernelUniversalJournal.deleted == 0,
                )
                .limit(1)
            )
            if not existing_close:
                accts = {
                    a.id: a
                    for a in (
                        await db.scalars(
                            select(KernelGlAccount).where(
                                KernelGlAccount.org_id == period.org_id,
                                KernelGlAccount.deleted == 0,
                            )
                        )
                    ).all()
                }
                lines = (
                    await db.scalars(
                        select(KernelUniversalJournal).where(
                            KernelUniversalJournal.org_id == period.org_id,
                            KernelUniversalJournal.period_id == period.id,
                            ~KernelUniversalJournal.voucher_no.startswith('CLO-'),
                            KernelUniversalJournal.deleted == 0,
                        )
                    )
                ).all()
                agg: dict[int, tuple[Decimal, Decimal]] = {}
                for ln in lines:
                    acct = accts.get(ln.account_id)
                    if not acct or not ErpKernelService._is_pnl_or_variance_account(acct):
                        continue
                    dr, cr = agg.get(acct.id, (Decimal('0'), Decimal('0')))
                    agg[acct.id] = (_q(dr + _q(ln.debit_amount)), _q(cr + _q(ln.credit_amount)))

                to_close = []
                for acct_id, (dr, cr) in agg.items():
                    bal = _q(dr - cr)
                    if bal != 0:
                        to_close.append((accts[acct_id], bal))
                to_close.sort(key=lambda item: item[0].code)

                if to_close:
                    profit_acct = await ErpKernelService._ensure_account(
                        db,
                        period.org_id,
                        '4103',
                        '本年利润',
                        AccountCategory.EQUITY.value,
                        BalanceDirection.CREDIT.value,
                    )
                    vno = f'CLO-{period.period_code}-{uuid4().hex[:6].upper()}'
                    journal_entries: list[KernelUniversalJournal] = []
                    line_no = 1
                    for acct, bal in to_close:
                        summary = f'期末结转损益 {period.period_code} ({acct.code})'
                        if bal > 0:
                            journal_entries.append(
                                KernelUniversalJournal(
                                    voucher_no=vno,
                                    line_no=line_no,
                                    org_id=period.org_id,
                                    period_id=period.id,
                                    posting_date=period.end_date,
                                    account_id=profit_acct.id,
                                    account_code=profit_acct.code,
                                    account_name=profit_acct.name,
                                    debit_amount=bal,
                                    credit_amount=Decimal('0'),
                                    quantity=Decimal('0'),
                                    summary=summary,
                                )
                            )
                            line_no += 1
                            journal_entries.append(
                                KernelUniversalJournal(
                                    voucher_no=vno,
                                    line_no=line_no,
                                    org_id=period.org_id,
                                    period_id=period.id,
                                    posting_date=period.end_date,
                                    account_id=acct.id,
                                    account_code=acct.code,
                                    account_name=acct.name,
                                    debit_amount=Decimal('0'),
                                    credit_amount=bal,
                                    quantity=Decimal('0'),
                                    summary=summary,
                                )
                            )
                            line_no += 1
                        else:
                            pos = _q(-bal)
                            journal_entries.append(
                                KernelUniversalJournal(
                                    voucher_no=vno,
                                    line_no=line_no,
                                    org_id=period.org_id,
                                    period_id=period.id,
                                    posting_date=period.end_date,
                                    account_id=acct.id,
                                    account_code=acct.code,
                                    account_name=acct.name,
                                    debit_amount=pos,
                                    credit_amount=Decimal('0'),
                                    quantity=Decimal('0'),
                                    summary=summary,
                                )
                            )
                            line_no += 1
                            journal_entries.append(
                                KernelUniversalJournal(
                                    voucher_no=vno,
                                    line_no=line_no,
                                    org_id=period.org_id,
                                    period_id=period.id,
                                    posting_date=period.end_date,
                                    account_id=profit_acct.id,
                                    account_code=profit_acct.code,
                                    account_name=profit_acct.name,
                                    debit_amount=Decimal('0'),
                                    credit_amount=pos,
                                    quantity=Decimal('0'),
                                    summary=summary,
                                )
                            )
                            line_no += 1
                    db.add_all(journal_entries)
                    await db.flush()
                    tb_after = await ErpKernelService.trial_balance(db, period.org_id, period.id)
                    if not tb_after.balanced:
                        raise errors.ConflictError(msg='KERNEL_CLOSE_TRIAL_BALANCE_UNBALANCED')

        period.status = PeriodStatus.CLOSED.value
        period.closed_at = timezone.now()
        period.closed_by = ErpKernelService._operator_id()
        await db.flush()
        return KernelPeriodDetail.model_validate(period)

    # ---------------- Read / Query Views ----------------

    @staticmethod
    async def list_orgs(db: AsyncSession) -> list[KernelOrgDetail]:
        rows = (await db.scalars(select(KernelOrg).where(KernelOrg.deleted == 0).order_by(KernelOrg.id))).all()
        return [KernelOrgDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_periods(db: AsyncSession, org_id: int | None = None) -> list[KernelPeriodDetail]:
        stmt = select(KernelPeriod).where(KernelPeriod.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelPeriod.org_id == org_id)
        rows = (await db.scalars(stmt.order_by(KernelPeriod.period_code.desc()))).all()
        return [KernelPeriodDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_locations(db: AsyncSession, org_id: int | None = None) -> list[KernelLocationDetail]:
        stmt = select(KernelLocation).where(KernelLocation.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelLocation.org_id == org_id)
        rows = (await db.scalars(stmt.order_by(KernelLocation.id))).all()
        return [KernelLocationDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_movement_types(db: AsyncSession) -> list[KernelMovementTypeDetail]:
        rows = (
            await db.scalars(
                select(KernelMovementType)
                .where(KernelMovementType.deleted == 0)
                .order_by(KernelMovementType.code)
            )
        ).all()
        return [KernelMovementTypeDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_accounts(db: AsyncSession, org_id: int | None = None) -> list[KernelGlAccountDetail]:
        stmt = select(KernelGlAccount).where(KernelGlAccount.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelGlAccount.org_id == org_id)
        rows = (await db.scalars(stmt.order_by(KernelGlAccount.code))).all()
        return [KernelGlAccountDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_account_rules(db: AsyncSession, org_id: int | None = None) -> list[KernelAccountRuleDetail]:
        stmt = select(KernelAccountRule).where(KernelAccountRule.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelAccountRule.org_id == org_id)
        rows = (await db.scalars(stmt.order_by(KernelAccountRule.movement_type_code, KernelAccountRule.valuation_class))).all()
        return [KernelAccountRuleDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_backflush_profiles(
        db: AsyncSession, org_id: int | None = None, product_code: str | None = None
    ) -> list[KernelBackflushProfileDetail]:
        stmt = select(KernelBackflushProfile).where(KernelBackflushProfile.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelBackflushProfile.org_id == org_id)
        if product_code:
            stmt = stmt.where(KernelBackflushProfile.product_code == product_code.strip().upper())
        rows = (
            await db.scalars(stmt.order_by(KernelBackflushProfile.product_code, KernelBackflushProfile.component_code))
        ).all()
        return [KernelBackflushProfileDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_balances(
        db: AsyncSession, org_id: int | None = None, location_kind: str | None = None
    ) -> list[KernelStockWipBalanceDetail]:
        stmt = (
            select(KernelStockWipBalance, KernelLocation)
            .join(KernelLocation, KernelLocation.id == KernelStockWipBalance.location_id)
            .where(KernelStockWipBalance.deleted == 0, KernelLocation.deleted == 0)
        )
        if org_id:
            stmt = stmt.where(KernelStockWipBalance.org_id == org_id)
        if location_kind:
            stmt = stmt.where(KernelLocation.location_kind == location_kind)
        rows = (await db.execute(stmt.order_by(KernelLocation.code, KernelStockWipBalance.material_code))).all()
        result = []
        for bal, loc in rows:
            item = KernelStockWipBalanceDetail.model_validate(bal)
            item.location_code = loc.code
            item.location_name = loc.name
            item.location_kind = loc.location_kind
            item.work_order_no = loc.work_order_no
            result.append(item)
        return result

    @staticmethod
    async def list_wip_summary(db: AsyncSession, org_id: int | None = None) -> list[WipSummaryRow]:
        stmt = select(KernelLocation).where(
            KernelLocation.location_kind == LocationKind.WIP_ORDER.value,
            KernelLocation.deleted == 0,
        )
        if org_id:
            stmt = stmt.where(KernelLocation.org_id == org_id)
        wip_locs = (await db.scalars(stmt.order_by(KernelLocation.id.desc()))).all()
        results: list[WipSummaryRow] = []
        for loc in wip_locs:
            wo = loc.work_order_no or loc.code.removeprefix('WIP:')
            bals = (
                await db.scalars(
                    select(KernelStockWipBalance).where(
                        KernelStockWipBalance.location_id == loc.id,
                        KernelStockWipBalance.deleted == 0,
                    )
                )
            ).all()
            nonzero = []
            for b in bals:
                if _q(b.quantity) != 0:
                    d = KernelStockWipBalanceDetail.model_validate(b)
                    d.location_code = loc.code
                    d.location_name = loc.name
                    d.location_kind = loc.location_kind
                    d.work_order_no = wo
                    nonzero.append(d)
            total_qty = _q(sum((_q(b.quantity) for b in nonzero), Decimal('0')))
            open_bl = await db.scalar(
                select(func.count())
                .select_from(KernelBackflushLog)
                .where(
                    KernelBackflushLog.org_id == loc.org_id,
                    KernelBackflushLog.work_order_no == wo,
                    KernelBackflushLog.status == BackflushStatus.PARTIAL_BACKLOG.value,
                    KernelBackflushLog.deleted == 0,
                )
            ) or 0
            settled = await db.scalar(
                select(KernelWorkOrderSettlement.id)
                .where(
                    KernelWorkOrderSettlement.org_id == loc.org_id,
                    KernelWorkOrderSettlement.work_order_no == wo,
                    KernelWorkOrderSettlement.deleted == 0,
                )
                .limit(1)
            )
            status = 'SETTLED' if settled else ('READY_TO_SETTLE' if (not nonzero and open_bl == 0) else 'OPEN')
            results.append(
                WipSummaryRow(
                    work_order_no=wo,
                    wip_location_id=loc.id,
                    wip_location_code=loc.code,
                    total_qty=total_qty,
                    item_count=len(nonzero),
                    open_backlog_count=open_bl,
                    can_settle=(status == 'READY_TO_SETTLE'),
                    items=nonzero,
                    status=status,
                )
            )
        return results

    @staticmethod
    async def list_ledger(
        db: AsyncSession, org_id: int | None = None, work_order_no: str | None = None, page: int = 1, size: int = 20
    ) -> KernelLedgerPage:
        stmt = select(KernelStockWipLedger).where(KernelStockWipLedger.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelStockWipLedger.org_id == org_id)
        if work_order_no:
            stmt = stmt.where(KernelStockWipLedger.work_order_no == work_order_no.strip().upper())
        total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = (
            await db.scalars(
                stmt.order_by(KernelStockWipLedger.id.desc()).offset((page - 1) * size).limit(size)
            )
        ).all()
        items = [await ErpKernelService._ledger_detail(db, r) for r in rows]
        return KernelLedgerPage(items=items, total=total, page=page, size=size)

    @staticmethod
    async def list_journal(
        db: AsyncSession,
        org_id: int | None = None,
        period_id: int | None = None,
        work_order_no: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> KernelJournalPage:
        stmt = select(KernelUniversalJournal).where(KernelUniversalJournal.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelUniversalJournal.org_id == org_id)
        if period_id:
            stmt = stmt.where(KernelUniversalJournal.period_id == period_id)
        if work_order_no:
            stmt = stmt.where(KernelUniversalJournal.work_order_no == work_order_no.strip().upper())
        total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = (
            await db.scalars(
                stmt.order_by(KernelUniversalJournal.id.desc()).offset((page - 1) * size).limit(size)
            )
        ).all()
        return KernelJournalPage(
            items=[KernelUniversalJournalDetail.model_validate(r) for r in rows],
            total=total,
            page=page,
            size=size,
        )

    @staticmethod
    async def trial_balance(
        db: AsyncSession, org_id: int, period_id: int | None = None
    ) -> TrialBalanceReport:
        accts = (
            await db.scalars(
                select(KernelGlAccount)
                .where(KernelGlAccount.org_id == org_id, KernelGlAccount.deleted == 0)
                .order_by(KernelGlAccount.code)
            )
        ).all()
        stmt = select(KernelUniversalJournal).where(
            KernelUniversalJournal.org_id == org_id, KernelUniversalJournal.deleted == 0
        )
        if period_id:
            stmt = stmt.where(KernelUniversalJournal.period_id == period_id)
        lines = (await db.scalars(stmt)).all()
        agg: dict[int, tuple[Decimal, Decimal]] = {}
        for ln in lines:
            dr, cr = agg.get(ln.account_id, (Decimal('0'), Decimal('0')))
            agg[ln.account_id] = (_q(dr + _q(ln.debit_amount)), _q(cr + _q(ln.credit_amount)))

        rows: list[TrialBalanceRow] = []
        total_dr = Decimal('0')
        total_cr = Decimal('0')
        for acct in accts:
            dr, cr = agg.get(acct.id, (Decimal('0'), Decimal('0')))
            if dr == 0 and cr == 0:
                continue
            net = _q(dr - cr) if acct.normal_direction == BalanceDirection.DEBIT.value else _q(cr - dr)
            total_dr += dr
            total_cr += cr
            rows.append(
                TrialBalanceRow(
                    account_id=acct.id,
                    account_code=acct.code,
                    account_name=acct.name,
                    category=acct.category,
                    debit_total=_q(dr),
                    credit_total=_q(cr),
                    net_balance=net,
                )
            )
        diff = _q(total_dr - total_cr)
        return TrialBalanceReport(
            org_id=org_id,
            period_id=period_id,
            total_debit=_q(total_dr),
            total_credit=_q(total_cr),
            difference=diff,
            balanced=(diff == 0),
            rows=rows,
        )

    @staticmethod
    async def income_statement(
        db: AsyncSession, org_id: int, period_id: int | None = None
    ) -> IncomeStatementReport:
        org = await db.scalar(select(KernelOrg).where(KernelOrg.id == org_id, KernelOrg.deleted == 0))
        if not org:
            raise errors.NotFoundError(msg='KERNEL_ORG_NOT_FOUND')
        period_code: str | None = None
        if period_id is not None:
            period = await db.scalar(
                select(KernelPeriod).where(
                    KernelPeriod.id == period_id,
                    KernelPeriod.org_id == org_id,
                    KernelPeriod.deleted == 0,
                )
            )
            if not period:
                raise errors.NotFoundError(msg='KERNEL_PERIOD_NOT_FOUND')
            period_code = period.period_code

        accts = (
            await db.scalars(
                select(KernelGlAccount)
                .where(KernelGlAccount.org_id == org_id, KernelGlAccount.deleted == 0)
                .order_by(KernelGlAccount.code)
            )
        ).all()
        stmt = select(KernelUniversalJournal).where(
            KernelUniversalJournal.org_id == org_id,
            ~KernelUniversalJournal.voucher_no.startswith('CLO-'),
            KernelUniversalJournal.deleted == 0,
        )
        if period_id is not None:
            stmt = stmt.where(KernelUniversalJournal.period_id == period_id)
        lines = (await db.scalars(stmt)).all()
        agg: dict[int, tuple[Decimal, Decimal]] = {}
        for ln in lines:
            dr, cr = agg.get(ln.account_id, (Decimal('0'), Decimal('0')))
            agg[ln.account_id] = (_q(dr + _q(ln.debit_amount)), _q(cr + _q(ln.credit_amount)))

        revenue = Decimal('0')
        cogs = Decimal('0')
        prod_var = Decimal('0')
        ppv = Decimal('0')
        out_lines: list[FinancialStatementLine] = []
        for acct in accts:
            if not ErpKernelService._is_pnl_or_variance_account(acct):
                continue
            dr, cr = agg.get(acct.id, (Decimal('0'), Decimal('0')))
            if dr == 0 and cr == 0:
                continue
            if (
                acct.category == AccountCategory.PROFIT_LOSS.value
                and acct.normal_direction == BalanceDirection.CREDIT.value
            ):
                amt = _q(cr - dr)
                revenue = _q(revenue + amt)
            elif acct.category == AccountCategory.PROFIT_LOSS.value:
                amt = _q(dr - cr)
                cogs = _q(cogs + amt)
            elif acct.code == '5202':
                amt = _q(dr - cr)
                ppv = _q(ppv + amt)
            else:
                amt = _q(dr - cr)
                prod_var = _q(prod_var + amt)
            if amt != 0:
                out_lines.append(
                    FinancialStatementLine(
                        account_id=acct.id,
                        account_code=acct.code,
                        account_name=acct.name,
                        category=acct.category,
                        amount=amt,
                    )
                )

        gross_profit = _q(revenue - cogs - prod_var - ppv)
        gross_margin_pct = (
            ((gross_profit / revenue) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            if revenue != 0
            else Decimal('0.00')
        )
        return IncomeStatementReport(
            org_id=org_id,
            period_id=period_id,
            period_code=period_code,
            revenue=_q(revenue),
            cost_of_goods_sold=_q(cogs),
            production_variance=_q(prod_var),
            purchase_price_variance=_q(ppv),
            gross_profit=gross_profit,
            gross_margin_pct=gross_margin_pct,
            net_profit=gross_profit,
            lines=out_lines,
        )

    @staticmethod
    async def balance_sheet(
        db: AsyncSession, org_id: int, period_id: int | None = None
    ) -> BalanceSheetReport:
        org = await db.scalar(select(KernelOrg).where(KernelOrg.id == org_id, KernelOrg.deleted == 0))
        if not org:
            raise errors.NotFoundError(msg='KERNEL_ORG_NOT_FOUND')
        as_of_date: date | None = None
        if period_id is not None:
            period = await db.scalar(
                select(KernelPeriod).where(
                    KernelPeriod.id == period_id,
                    KernelPeriod.org_id == org_id,
                    KernelPeriod.deleted == 0,
                )
            )
            if not period:
                raise errors.NotFoundError(msg='KERNEL_PERIOD_NOT_FOUND')
            as_of_date = period.end_date

        accts = (
            await db.scalars(
                select(KernelGlAccount)
                .where(KernelGlAccount.org_id == org_id, KernelGlAccount.deleted == 0)
                .order_by(KernelGlAccount.code)
            )
        ).all()
        stmt = select(KernelUniversalJournal).where(
            KernelUniversalJournal.org_id == org_id,
            KernelUniversalJournal.deleted == 0,
        )
        if as_of_date is not None:
            stmt = stmt.join(KernelPeriod, KernelPeriod.id == KernelUniversalJournal.period_id).where(
                KernelPeriod.end_date <= as_of_date,
                KernelPeriod.deleted == 0,
            )
        lines = (await db.scalars(stmt)).all()
        agg: dict[int, tuple[Decimal, Decimal]] = {}
        for ln in lines:
            dr, cr = agg.get(ln.account_id, (Decimal('0'), Decimal('0')))
            agg[ln.account_id] = (_q(dr + _q(ln.debit_amount)), _q(cr + _q(ln.credit_amount)))

        assets: list[FinancialStatementLine] = []
        liabilities: list[FinancialStatementLine] = []
        equity: list[FinancialStatementLine] = []
        total_assets = Decimal('0')
        total_liabilities = Decimal('0')
        posted_equity = Decimal('0')
        unclosed_net_profit = Decimal('0')

        for acct in accts:
            dr, cr = agg.get(acct.id, (Decimal('0'), Decimal('0')))
            if dr == 0 and cr == 0:
                continue
            if acct.category == AccountCategory.ASSET.value or acct.code == '5001':
                amt = _q(dr - cr)
                total_assets = _q(total_assets + amt)
                if amt != 0:
                    assets.append(
                        FinancialStatementLine(
                            account_id=acct.id,
                            account_code=acct.code,
                            account_name=acct.name,
                            category=acct.category,
                            amount=amt,
                        )
                    )
            elif acct.category == AccountCategory.LIABILITY.value or acct.code == '5101':
                amt = _q(cr - dr)
                total_liabilities = _q(total_liabilities + amt)
                if amt != 0:
                    liabilities.append(
                        FinancialStatementLine(
                            account_id=acct.id,
                            account_code=acct.code,
                            account_name=acct.name,
                            category=acct.category,
                            amount=amt,
                        )
                    )
            elif acct.category == AccountCategory.EQUITY.value:
                amt = _q(cr - dr)
                posted_equity = _q(posted_equity + amt)
                if amt != 0:
                    equity.append(
                        FinancialStatementLine(
                            account_id=acct.id,
                            account_code=acct.code,
                            account_name=acct.name,
                            category=acct.category,
                            amount=amt,
                        )
                    )
            else:
                unclosed_net_profit = _q(unclosed_net_profit + _q(cr - dr))

        total_equity = _q(posted_equity + unclosed_net_profit)
        total_le = _q(total_liabilities + total_equity)
        diff = _q(total_assets - total_le)
        return BalanceSheetReport(
            org_id=org_id,
            period_id=period_id,
            as_of_date=as_of_date,
            assets=assets,
            liabilities=liabilities,
            equity=equity,
            total_assets=_q(total_assets),
            total_liabilities=_q(total_liabilities),
            posted_equity=_q(posted_equity),
            unclosed_net_profit=_q(unclosed_net_profit),
            total_equity=total_equity,
            total_liabilities_and_equity=total_le,
            difference=diff,
            balanced=(diff == 0),
        )

    @staticmethod
    async def work_order_variance_report(
        db: AsyncSession, org_id: int, period_id: int | None = None
    ) -> WorkOrderVarianceReport:
        stmt = select(KernelWorkOrderSettlement).where(
            KernelWorkOrderSettlement.org_id == org_id,
            KernelWorkOrderSettlement.deleted == 0,
        )
        if period_id is not None:
            stmt = stmt.where(KernelWorkOrderSettlement.period_id == period_id)
        settlements = (await db.scalars(stmt.order_by(KernelWorkOrderSettlement.id.desc()))).all()

        rows: list[WorkOrderVarianceRow] = []
        total_std = Decimal('0')
        total_act = Decimal('0')
        total_usage = Decimal('0')
        total_price = Decimal('0')
        for s in settlements:
            good_q = _q(s.good_qty)
            scrap_q = _q(s.scrap_qty)
            total_out = _q(good_q + scrap_q)
            yield_pct = (
                ((good_q / total_out) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                if total_out > 0
                else Decimal('0.00')
            )
            act_net = _q(_q(s.act_material_cost) - _q(s.offcut_credit_amount) + _q(s.labor_overhead_cost))
            out_std = _q(s.output_std_cost)
            u_var = _q(s.usage_variance)
            p_var = _q(s.price_variance)
            t_var = _q(u_var + p_var)
            var_rate = (
                ((t_var / out_std) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                if out_std != 0
                else Decimal('0.00')
            )
            total_std = _q(total_std + out_std)
            total_act = _q(total_act + act_net)
            total_usage = _q(total_usage + u_var)
            total_price = _q(total_price + p_var)
            rows.append(
                WorkOrderVarianceRow(
                    settlement_id=s.id,
                    period_id=s.period_id,
                    work_order_no=s.work_order_no,
                    product_code=s.product_code,
                    planned_qty=_q(s.planned_qty),
                    good_qty=good_q,
                    scrap_qty=scrap_q,
                    yield_pct=yield_pct,
                    std_material_cost=_q(s.std_material_cost),
                    act_material_cost=_q(s.act_material_cost),
                    offcut_credit_amount=_q(s.offcut_credit_amount),
                    labor_overhead_cost=_q(s.labor_overhead_cost),
                    actual_net_cost=act_net,
                    output_std_cost=out_std,
                    usage_variance=u_var,
                    price_variance=p_var,
                    total_variance=t_var,
                    variance_rate_pct=var_rate,
                    settlement_voucher_no=s.settlement_voucher_no,
                    settled_at=s.settled_at,
                )
            )
        return WorkOrderVarianceReport(
            org_id=org_id,
            period_id=period_id,
            settled_count=len(rows),
            total_output_std_cost=_q(total_std),
            total_actual_net_cost=_q(total_act),
            total_usage_variance=_q(total_usage),
            total_price_variance=_q(total_price),
            total_variance=_q(total_usage + total_price),
            rows=rows,
        )

    @staticmethod
    async def period_close_check(db: AsyncSession, period_id: int) -> PeriodCloseCheckReport:
        period = await db.scalar(
            select(KernelPeriod).where(KernelPeriod.id == period_id, KernelPeriod.deleted == 0)
        )
        if not period:
            raise errors.NotFoundError(msg='KERNEL_PERIOD_NOT_FOUND')

        items: list[PeriodCloseCheckItem] = []

        # 1. Trial balance check (BLOCKING)
        tb = await ErpKernelService.trial_balance(db, period.org_id, period.id)
        items.append(
            PeriodCloseCheckItem(
                code='TRIAL_BALANCE',
                name='本期试算平衡校验',
                severity='BLOCKING',
                passed=tb.balanced,
                detail=f'借方合计={tb.total_debit}，贷方合计={tb.total_credit}，差额={tb.difference}',
            )
        )

        # 2. Open backflush backlog check (BLOCKING)
        period_end_cutoff = datetime.combine(period.end_date + timedelta(days=1), time.min, tzinfo=timezone.tz_info)
        open_backlog = (
            await db.scalar(
                select(func.count())
                .select_from(KernelBackflushLog)
                .where(
                    KernelBackflushLog.org_id == period.org_id,
                    KernelBackflushLog.status == BackflushStatus.PARTIAL_BACKLOG.value,
                    KernelBackflushLog.created_time < period_end_cutoff,
                    KernelBackflushLog.deleted == 0,
                )
            )
            or 0
        )
        items.append(
            PeriodCloseCheckItem(
                code='OPEN_BACKFLUSH_BACKLOG',
                name='倒冲欠料队列清零',
                severity='BLOCKING',
                passed=(open_backlog == 0),
                detail=f'截止 {period.end_date} 待补冲欠料笔数={open_backlog}',
            )
        )

        # 3. Draft reconciliation statements (WARNING)
        draft_stmts = (
            await db.scalar(
                select(func.count())
                .select_from(KernelReconciliationStatement)
                .where(
                    KernelReconciliationStatement.org_id == period.org_id,
                    KernelReconciliationStatement.status == StatementStatus.DRAFT.value,
                    KernelReconciliationStatement.period_end <= period.end_date,
                    KernelReconciliationStatement.deleted == 0,
                )
            )
            or 0
        )
        items.append(
            PeriodCloseCheckItem(
                code='DRAFT_STATEMENTS',
                name='草稿往来对账单提醒',
                severity='WARNING',
                passed=(draft_stmts == 0),
                detail=f'截止 {period.end_date} 未确认草稿对账单数={draft_stmts}',
            )
        )

        # 4. Inventory subledger vs GL reconciliation (INFO)
        sub_stmt = (
            select(KernelStockWipBalance.quantity, KernelStockWipBalance.unit_cost)
            .join(KernelLocation, KernelLocation.id == KernelStockWipBalance.location_id)
            .where(
                KernelStockWipBalance.org_id == period.org_id,
                KernelLocation.location_kind.in_([
                    LocationKind.STORAGE.value,
                    LocationKind.LINE_SIDE.value,
                    LocationKind.OFFCUT.value,
                ]),
                KernelStockWipBalance.deleted == 0,
                KernelLocation.deleted == 0,
            )
        )
        sub_rows = (await db.execute(sub_stmt)).all()
        sub_val = _q(sum((_q(q) * _q(c) for q, c in sub_rows), Decimal('0')))

        gl_stmt = (
            select(
                KernelUniversalJournal.account_code,
                KernelUniversalJournal.debit_amount,
                KernelUniversalJournal.credit_amount,
            )
            .join(KernelPeriod, KernelPeriod.id == KernelUniversalJournal.period_id)
            .where(
                KernelUniversalJournal.org_id == period.org_id,
                KernelUniversalJournal.account_code.in_(['1403', '1405', '1409', '5001']),
                KernelPeriod.end_date <= period.end_date,
                KernelUniversalJournal.deleted == 0,
                KernelPeriod.deleted == 0,
            )
        )
        inv_gl = Decimal('0')
        wip_gl = Decimal('0')
        for code, dr, cr in (await db.execute(gl_stmt)).all():
            net = _q(_q(dr) - _q(cr))
            if code == '5001':
                wip_gl = _q(wip_gl + net)
            else:
                inv_gl = _q(inv_gl + net)

        items.append(
            PeriodCloseCheckItem(
                code='INVENTORY_GL_RECON',
                name='存货明细与总账参考核对',
                severity='INFO',
                passed=True,
                detail=(
                    f'仓库/线边/废料当前明细估值={sub_val}，'
                    f'总账(1403+1405+1409)截止{period.end_date}余额={inv_gl}，'
                    f'差额={_q(sub_val - inv_gl)}'
                ),
            )
        )

        # 5. Open WIP snapshot carrying forward (INFO)
        wip_rows = await ErpKernelService.list_wip_summary(db, period.org_id)
        open_wip_count = sum(1 for r in wip_rows if r.item_count > 0)
        items.append(
            PeriodCloseCheckItem(
                code='OPEN_WIP_SNAPSHOT',
                name='期末在制品(WIP)快照',
                severity='INFO',
                passed=True,
                detail=f'存在非零在制余额工单数={open_wip_count}，5001生产成本账面在制余额={wip_gl}',
            )
        )

        blocking_count = sum(1 for i in items if i.severity == 'BLOCKING' and not i.passed)
        warning_count = sum(1 for i in items if i.severity == 'WARNING' and not i.passed)
        return PeriodCloseCheckReport(
            org_id=period.org_id,
            period_id=period.id,
            period_code=period.period_code,
            status=period.status,
            can_close=(period.status == PeriodStatus.OPEN.value and blocking_count == 0),
            blocking_count=blocking_count,
            warning_count=warning_count,
            wip_open_order_count=open_wip_count,
            wip_book_value=wip_gl,
            inventory_subledger_value=sub_val,
            inventory_gl_value=inv_gl,
            items=items,
        )

    @staticmethod
    async def list_backflush_logs(
        db: AsyncSession, org_id: int | None = None, status: str | None = None
    ) -> list[KernelBackflushLogDetail]:
        stmt = select(KernelBackflushLog).where(KernelBackflushLog.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelBackflushLog.org_id == org_id)
        if status:
            stmt = stmt.where(KernelBackflushLog.status == status.strip().upper())
        rows = (await db.scalars(stmt.order_by(KernelBackflushLog.id.desc()).limit(200))).all()
        return [KernelBackflushLogDetail.model_validate(r) for r in rows]

    @staticmethod
    async def list_settlements(db: AsyncSession, org_id: int | None = None) -> list[KernelWorkOrderSettlementDetail]:
        stmt = select(KernelWorkOrderSettlement).where(KernelWorkOrderSettlement.deleted == 0)
        if org_id:
            stmt = stmt.where(KernelWorkOrderSettlement.org_id == org_id)
        rows = (await db.scalars(stmt.order_by(KernelWorkOrderSettlement.id.desc()))).all()
        return [KernelWorkOrderSettlementDetail.model_validate(r) for r in rows]

    @staticmethod
    async def dashboard(db: AsyncSession, org_id: int | None = None) -> KernelDashboard:
        org_count = await db.scalar(select(func.count()).select_from(KernelOrg).where(KernelOrg.deleted == 0)) or 0
        period_stmt = select(func.count()).select_from(KernelPeriod).where(
            KernelPeriod.status == PeriodStatus.OPEN.value, KernelPeriod.deleted == 0
        )
        wip_stmt = select(func.count()).select_from(KernelLocation).where(
            KernelLocation.location_kind == LocationKind.WIP_ORDER.value, KernelLocation.deleted == 0
        )
        bl_stmt = select(func.count()).select_from(KernelBackflushLog).where(
            KernelBackflushLog.status == BackflushStatus.PARTIAL_BACKLOG.value, KernelBackflushLog.deleted == 0
        )
        led_stmt = select(func.count()).select_from(KernelStockWipLedger).where(KernelStockWipLedger.deleted == 0)
        uj_stmt = select(func.count()).select_from(KernelUniversalJournal).where(KernelUniversalJournal.deleted == 0)
        set_stmt = select(func.count()).select_from(KernelWorkOrderSettlement).where(
            KernelWorkOrderSettlement.deleted == 0
        )
        if org_id:
            period_stmt = period_stmt.where(KernelPeriod.org_id == org_id)
            wip_stmt = wip_stmt.where(KernelLocation.org_id == org_id)
            bl_stmt = bl_stmt.where(KernelBackflushLog.org_id == org_id)
            led_stmt = led_stmt.where(KernelStockWipLedger.org_id == org_id)
            uj_stmt = uj_stmt.where(KernelUniversalJournal.org_id == org_id)
            set_stmt = set_stmt.where(KernelWorkOrderSettlement.org_id == org_id)

        sum_stmt = select(
            func.coalesce(func.sum(KernelUniversalJournal.debit_amount), 0),
            func.coalesce(func.sum(KernelUniversalJournal.credit_amount), 0),
        ).where(KernelUniversalJournal.deleted == 0)
        if org_id:
            sum_stmt = sum_stmt.where(KernelUniversalJournal.org_id == org_id)
        totals = (await db.execute(sum_stmt)).one()
        diff = _q(Decimal(str(totals[0])) - Decimal(str(totals[1])))
        return KernelDashboard(
            org_count=org_count,
            open_period_count=await db.scalar(period_stmt) or 0,
            active_wip_orders=await db.scalar(wip_stmt) or 0,
            open_backflush_backlogs=await db.scalar(bl_stmt) or 0,
            ledger_count=await db.scalar(led_stmt) or 0,
            journal_line_count=await db.scalar(uj_stmt) or 0,
            trial_balance_diff=diff,
            trial_balanced=(diff == 0),
            settled_order_count=await db.scalar(set_stmt) or 0,
        )


erp_kernel_service = ErpKernelService()
