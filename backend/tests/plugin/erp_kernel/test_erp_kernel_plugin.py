from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker


@compiles(BigInteger, 'sqlite')
def _render_bigint_sqlite(type_, compiler, **kw):
    return 'INTEGER'

from backend.common.enums import PluginLevelType
from backend.common.exception import errors
from backend.common.model import MappedBase
from backend.plugin.core import load_plugin_config
from backend.plugin.erp_kernel.api.v1.erp.erp_kernel import router
from backend.plugin.erp_kernel.enums import BackflushStatus, IssueMode, ShortagePolicy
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
    KernelPaymentSettlement,
    KernelPeriod,
    KernelReconciliationLine,
    KernelReconciliationStatement,
    KernelSettlementAllocation,
    KernelStockWipBalance,
    KernelStockWipLedger,
    KernelUniversalJournal,
    KernelWorkOrderSettlement,
)
from backend.plugin.erp_kernel.schema.erp_kernel import (
    BootstrapDiscreteDemoRequest,
    ClearBacklogRequest,
    CreateBackflushProfileRequest,
    PostMovementRequest,
    RecoverOffcutRequest,
    ReportBackflushRequest,
    ReverseMovementRequest,
    SettleWorkOrderRequest,
)
from backend.plugin.erp_kernel.service.kernel_service import erp_kernel_service as svc
from backend.plugin.erp_kernel.service.reconciliation_service import kernel_recon_service as recon_svc
from backend.plugin.erp_kernel.schema.reconciliation import (
    AllocatePaymentRequest,
    CreateInvoiceLineInput,
    CreateInvoiceRequest,
    GenerateStatementRequest,
    RecordPaymentAllocationInput,
    RecordPaymentRequest,
    StatementAdjustmentInput,
)
from backend.plugin.erp_kernel.enums import InvoiceDirection, PartyType, PaymentDirection, StatementStatus, ThreeWayStatus
from backend.plugin.validator import validate_plugin_config


class _SyncAsAsyncSession:
    """Thin async adapter over synchronous SQLAlchemy Session for offline SQLite testing."""

    def __init__(self, session: Session) -> None:
        self._s = session

    async def scalar(self, stmt):
        return self._s.scalar(stmt)

    async def scalars(self, stmt):
        return self._s.scalars(stmt)

    async def execute(self, stmt):
        return self._s.execute(stmt)

    async def get(self, model, pk):
        return self._s.get(model, pk)

    def add(self, obj) -> None:
        self._s.add(obj)

    def add_all(self, objs) -> None:
        self._s.add_all(objs)

    async def flush(self) -> None:
        self._s.flush()


def _make_memory_db() -> Session:
    engine = create_engine('sqlite:///:memory:')

    @event.listens_for(engine, 'connect')
    def _fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.close()

    tables = [
        KernelOrg.__table__,
        KernelPeriod.__table__,
        KernelLocation.__table__,
        KernelMovementType.__table__,
        KernelStockWipLedger.__table__,
        KernelStockWipBalance.__table__,
        KernelGlAccount.__table__,
        KernelAccountRule.__table__,
        KernelUniversalJournal.__table__,
        KernelBackflushProfile.__table__,
        KernelBackflushLog.__table__,
        KernelWorkOrderSettlement.__table__,
        KernelReconciliationStatement.__table__,
        KernelReconciliationLine.__table__,
        KernelPartnerInvoice.__table__,
        KernelPartnerInvoiceLine.__table__,
        KernelPaymentSettlement.__table__,
        KernelSettlementAllocation.__table__,
    ]
    MappedBase.metadata.create_all(engine, tables=tables)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def test_erp_kernel_plugin_config_validates() -> None:
    cfg = load_plugin_config('erp_kernel')
    assert validate_plugin_config('erp_kernel', cfg) == PluginLevelType.extend
    assert cfg['plugin']['tags'] == ['other']
    assert cfg['api']['erp_kernel']['prefix'] == '/kernel'


def test_erp_kernel_models_and_constraints() -> None:
    expected = {
        'erp_kernel_org',
        'erp_kernel_period',
        'erp_kernel_location',
        'erp_kernel_movement_type',
        'erp_kernel_stock_wip_ledger',
        'erp_kernel_stock_wip_balance',
        'erp_kernel_gl_account',
        'erp_kernel_account_rule',
        'erp_kernel_universal_journal',
        'erp_kernel_backflush_profile',
        'erp_kernel_backflush_log',
        'erp_kernel_wo_settlement',
    }
    models = (
        KernelOrg,
        KernelPeriod,
        KernelLocation,
        KernelMovementType,
        KernelStockWipLedger,
        KernelStockWipBalance,
        KernelGlAccount,
        KernelAccountRule,
        KernelUniversalJournal,
        KernelBackflushProfile,
        KernelBackflushLog,
        KernelWorkOrderSettlement,
    )
    assert {m.__tablename__ for m in models} == expected
    uk_bal = {c.name for c in KernelStockWipBalance.__table__.constraints}
    assert 'uk_kernel_balance_pos' in uk_bal
    assert KernelStockWipBalance.__table__.c.lot_no.nullable is False


def test_erp_kernel_api_routes_and_permissions() -> None:
    routes = {(r.path, frozenset(r.methods or set())) for r in router.routes}
    for expected in (
        ('/dashboard', frozenset({'GET'})),
        ('/bootstrap-demo', frozenset({'POST'})),
        ('/movements', frozenset({'POST'})),
        ('/ledger/{ledger_id}/reverse', frozenset({'POST'})),
        ('/backflush/report', frozenset({'POST'})),
        ('/backflush/backlogs/{backlog_id}/clear', frozenset({'POST'})),
        ('/offcuts/recover', frozenset({'POST'})),
        ('/settlements', frozenset({'POST'})),
        ('/periods/{period_id}/close-check', frozenset({'GET'})),
        ('/periods/{period_id}/close', frozenset({'POST'})),
        ('/trial-balance', frozenset({'GET'})),
        ('/reports/income-statement', frozenset({'GET'})),
        ('/reports/balance-sheet', frozenset({'GET'})),
        ('/reports/work-order-variance', frozenset({'GET'})),
    ):
        assert expected in routes
    # Every route must declare dependencies (JWT + RequestPermission + RBAC)
    for route in router.routes:
        assert len(route.dependencies) == 3, f'Missing RBAC deps on {route.path}'


def test_erp_kernel_schema_validators() -> None:
    with pytest.raises(ValidationError):
        PostMovementRequest(
            org_id=1,
            business_date=date.today(),
            movement_type_code='261',
            material_code='RM-ALU-COIL',
            material_name='铝卷',
            from_location_id=1,
            to_location_id=2,
            quantity=Decimal('0'),
            idempotency_key='KEY-12345678',
        )
    with pytest.raises(ValidationError):
        ReverseMovementRequest(
            business_date=date.today(),
            reason_code='fix',
            idempotency_key='        ',  # whitespace-only must be rejected
        )


def test_end_to_end_topcover_hybrid_backflush_offcut_and_zero_wip_settlement() -> None:
    """Full discrete manufacturing flow for 电池顶盖 (FG-TOPCOVER)."""
    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        today = date.today()
        boot = await svc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=True))
        org_id = boot.org.id
        period_id = boot.period.id

        # Idempotent re-bootstrap does not duplicate seeded stock
        boot2 = await svc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=True))
        assert boot2.seeded_stock_docs == 0

        locs = {l.code: l for l in await svc.list_locations(db, org_id)}
        wh_raw = locs['WH-RAW']
        ls_loc = locs['LS-STAMP-01']
        wh_fg = locs['WH-FG']
        wh_offcut = locs['WH-OFFCUT']

        # Create WIP location for WO-TC-001
        wip_loc = await svc.ensure_wip_location(db, org_id, 'WO-TC-001')

        # 1. 311 Transfer seal rings & trays to line-side (200 rings, 100 trays)
        t_ring = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='311',
                material_code='CMP-SEAL-RING',
                material_name='密封圈',
                valuation_class='RAW',
                from_location_id=wh_raw.id,
                to_location_id=ls_loc.id,
                quantity=Decimal('200'),
                idempotency_key='TEST-311-RING-001',
            ),
        )
        assert t_ring.movement_type_code == '311'

        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='311',
                material_code='PKG-TRAY',
                material_name='吸塑盘(包材)',
                valuation_class='RAW',
                from_location_id=wh_raw.id,
                to_location_id=ls_loc.id,
                quantity=Decimal('100'),
                idempotency_key='TEST-311-TRAY-001',
            ),
        )

        # Transfer safety valve LOT-VALVE-01 to line-side
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='311',
                material_code='CMP-VENT-VALVE',
                material_name='防爆阀(关键件)',
                valuation_class='RAW',
                from_location_id=wh_raw.id,
                to_location_id=ls_loc.id,
                quantity=Decimal('120'),
                lot_no='LOT-VALVE-01',
                idempotency_key='TEST-311-VALVE-001',
            ),
        )

        # 2. 261 Direct issue main material (铝卷主材 21 kg, where 18 kg goes to 100 covers and 3 kg becomes offcut)
        issue_alu = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='261',
                material_code='RM-ALU-COIL',
                material_name='铝卷主材(kg)',
                valuation_class='RAW',
                from_location_id=wh_raw.id,
                to_location_id=wip_loc.id,
                quantity=Decimal('21'),
                lot_no='LOT-ALU-2026A',
                work_order_no='WO-TC-001',
                idempotency_key='TEST-261-ALU-001',
            ),
        )
        assert issue_alu.amount == Decimal('462.000000')

        # 3. OP-ASM backflush requires lot binding on CMP-VENT-VALVE
        with pytest.raises(errors.ConflictError, match='KERNEL_COMPONENT_LOT_REQUIRED:CMP-VENT-VALVE'):
            await svc.report_and_backflush(
                db,
                ReportBackflushRequest(
                    org_id=org_id,
                    business_date=today,
                    report_no='RPT-OP-MISS',
                    work_order_no='WO-TC-001',
                    product_code='FG-TOPCOVER',
                    good_qty=Decimal('100'),
                    scrap_qty=Decimal('2'),
                    operation_code='OP-ASM',
                    post_finished_receipt=False,
                    idempotency_key='TEST-BF-OP-MISS',
                ),
            )

        # OP-ASM with lot binding succeeds
        op_res = await svc.report_and_backflush(
            db,
            ReportBackflushRequest(
                org_id=org_id,
                business_date=today,
                report_no='RPT-OP-001',
                work_order_no='WO-TC-001',
                product_code='FG-TOPCOVER',
                good_qty=Decimal('100'),
                scrap_qty=Decimal('2'),
                operation_code='OP-ASM',
                component_lots={'CMP-VENT-VALVE': 'LOT-VALVE-01'},
                post_finished_receipt=False,
                idempotency_key='TEST-BF-OP-001',
            ),
        )
        assert op_res.logs[0].flushed_qty == Decimal('102.000000')
        assert op_res.logs[0].status == BackflushStatus.POSTED.value

        # 4. Complete report backflush: seals need (100+2)*2*1.01 = 206.04, only 200 on line-side -> BACKLOG shortage 6.04!
        comp_res = await svc.report_and_backflush(
            db,
            ReportBackflushRequest(
                org_id=org_id,
                business_date=today,
                report_no='RPT-TC-001',
                work_order_no='WO-TC-001',
                product_code='FG-TOPCOVER',
                product_name='电池顶盖',
                good_qty=Decimal('100'),
                scrap_qty=Decimal('2'),
                fg_location_id=wh_fg.id,
                idempotency_key='TEST-BF-COMP-001',
            ),
        )
        by_comp = {l.component_code: l for l in comp_res.logs}
        ring_log = by_comp['CMP-SEAL-RING']
        assert ring_log.required_qty == Decimal('206.040000')
        assert ring_log.flushed_qty == Decimal('200.000000')
        assert ring_log.shortage_qty == Decimal('6.040000')
        assert ring_log.status == BackflushStatus.PARTIAL_BACKLOG.value
        assert comp_res.fg_ledger is not None
        assert comp_res.fg_ledger.quantity == Decimal('100.000000')

        # 5. Settlement blocked while open backlog exists
        with pytest.raises(errors.ConflictError, match='WORK_ORDER_HAS_OPEN_BACKFLUSH_BACKLOG'):
            await svc.settle_work_order(
                db,
                SettleWorkOrderRequest(
                    org_id=org_id,
                    business_date=today,
                    work_order_no='WO-TC-001',
                    product_code='FG-TOPCOVER',
                    planned_qty=Decimal('100'),
                    good_qty=Decimal('100'),
                    scrap_qty=Decimal('2'),
                    idempotency_key='TEST-STL-FAIL-1',
                ),
            )

        # Period close also blocked while backlog is open
        with pytest.raises(errors.ConflictError, match='KERNEL_CLOSE_BLOCKED_OPEN_BACKLOG'):
            await svc.close_period(db, period_id)

        # Replenish line-side and clear backlog
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='311',
                material_code='CMP-SEAL-RING',
                material_name='密封圈',
                valuation_class='RAW',
                from_location_id=wh_raw.id,
                to_location_id=ls_loc.id,
                quantity=Decimal('50'),
                idempotency_key='TEST-311-RING-002',
            ),
        )
        cleared = await svc.clear_backflush_backlog(
            db,
            ring_log.id,
            ClearBacklogRequest(business_date=today, idempotency_key='TEST-CLR-RING-001'),
        )
        assert cleared.status == BackflushStatus.CLEARED.value
        assert cleared.shortage_qty == Decimal('0')

        # 6. Settlement STILL blocked while WIP:<WO> is non-zero!
        with pytest.raises(errors.ConflictError, match='WORK_ORDER_WIP_NOT_ZERO'):
            await svc.settle_work_order(
                db,
                SettleWorkOrderRequest(
                    org_id=org_id,
                    business_date=today,
                    work_order_no='WO-TC-001',
                    product_code='FG-TOPCOVER',
                    planned_qty=Decimal('100'),
                    good_qty=Decimal('100'),
                    scrap_qty=Decimal('2'),
                    idempotency_key='TEST-STL-FAIL-2',
                ),
            )

        # 7. Recover 3 kg stamping offcut from WIP via 531
        offcut = await svc.recover_offcut(
            db,
            RecoverOffcutRequest(
                org_id=org_id,
                business_date=today,
                work_order_no='WO-TC-001',
                material_code='RM-ALU-COIL',
                material_name='铝材冲压边角料(kg)',
                offcut_location_id=wh_offcut.id,
                quantity=Decimal('3'),
                unit_cost=Decimal('12'),
                lot_no='LOT-ALU-2026A',
                idempotency_key='TEST-531-OFFCUT-1',
            ),
        )
        assert offcut.movement_type_code == '531'
        assert offcut.amount == Decimal('36.000000')

        # Consume remaining WIP components via 109 (so WIP:<WO> reaches exact ZERO)
        wip_items = (await svc.list_wip_summary(db, org_id))[0].items
        for idx, item in enumerate(wip_items):
            await svc.consume_wip_for_completion(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=today,
                    movement_type_code='109',
                    material_code=item.material_code,
                    material_name=item.material_name,
                    valuation_class='RAW',
                    from_location_id=wip_loc.id,
                    to_location_id=locs['VIRT-TRANSFORM'].id,
                    quantity=item.quantity,
                    lot_no=item.lot_no,
                    work_order_no='WO-TC-001',
                    idempotency_key=f'TEST-109-CONSUME-{idx}',
                ),
            )

        # 8. Now zero-WIP settlement succeeds and clears 5001 variance!
        settled = await svc.settle_work_order(
            db,
            SettleWorkOrderRequest(
                org_id=org_id,
                business_date=today,
                work_order_no='WO-TC-001',
                product_code='FG-TOPCOVER',
                planned_qty=Decimal('100'),
                good_qty=Decimal('100'),
                scrap_qty=Decimal('2'),
                labor_overhead_cost=Decimal('350'),
                idempotency_key='TEST-STL-OK-001',
            ),
        )
        assert settled.wip_remaining_qty == Decimal('0')
        assert settled.offcut_credit_amount == Decimal('36.000000')
        assert settled.settlement_voucher_no is not None

        # 9. Reversing an already-consumed transfer is blocked; reversing an unconsumed 311 succeeds as 312
        with pytest.raises(errors.ConflictError, match='LINE_SIDE_STOCK_INSUFFICIENT'):
            await svc.reverse_movement(
                db,
                t_ring.id,
                ReverseMovementRequest(
                    business_date=today,
                    reason_code='WRONG_QTY',
                    idempotency_key='TEST-REV-311-FAIL',
                ),
            )
        t_extra = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='311',
                material_code='PKG-TRAY',
                material_name='吸塑盘(包材)',
                valuation_class='RAW',
                from_location_id=wh_raw.id,
                to_location_id=ls_loc.id,
                quantity=Decimal('20'),
                idempotency_key='TEST-311-EXTRA-001',
            ),
        )
        rev = await svc.reverse_movement(
            db,
            t_extra.id,
            ReverseMovementRequest(
                business_date=today,
                reason_code='WRONG_QTY',
                idempotency_key='TEST-REV-311-001',
            ),
        )
        assert rev.movement_type_code == '312'
        assert rev.reversal_of_id == t_extra.id

        # 10. Trial balance MUST be strictly balanced (debit == credit)
        tb = await svc.trial_balance(db, org_id, period_id)
        assert tb.balanced is True
        assert tb.difference == Decimal('0')

        # 11. Period close succeeds and blocks subsequent posting into closed period
        closed = await svc.close_period(db, period_id)
        assert closed.status == 'CLOSED'

        with pytest.raises(errors.ConflictError, match='FINANCE_PERIOD_CLOSED'):
            await svc.post_movement(
                db,
                PostMovementRequest(
                    org_id=org_id,
                    business_date=today,
                    movement_type_code='311',
                    material_code='PKG-TRAY',
                    material_name='吸塑盘(包材)',
                    valuation_class='RAW',
                    from_location_id=wh_raw.id,
                    to_location_id=ls_loc.id,
                    quantity=Decimal('1'),
                    idempotency_key='TEST-AFTER-CLOSE-1',
                ),
            )

    asyncio.run(run())


def test_phase2_reconciliation_three_way_match_interim_and_allocation() -> None:
    """E2E: monthly statement -> 3-way match invoice clearing 2202 Stock Interim -> multi-to-multi allocation -> aging."""
    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        today = date.today()
        boot = await svc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=False))
        org_id = boot.org.id
        period_id = boot.period.id
        locs = {l.code: l for l in await svc.list_locations(db, org_id)}

        # Receive 100 kg aluminum coil @ 22.00 (provisional 2202 = 2200.00)
        rcv1 = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='101',
                material_code='RM-ALU-COIL',
                material_name='铝卷主材(kg)',
                valuation_class='RAW',
                from_location_id=locs['VIRT-SUPPLIER'].id,
                to_location_id=locs['WH-RAW'].id,
                quantity=Decimal('100'),
                unit_cost=Decimal('22'),
                lot_no='LOT-ALU-P2',
                partner_code='SUP-001',
                idempotency_key='P2-101-ALU-001',
            ),
        )
        # Unrelated supplier receipt must NOT be pulled into SUP-001's monthly statement
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id,
                business_date=today,
                movement_type_code='101',
                material_code='RM-ALU-COIL',
                material_name='铝卷主材(kg)',
                valuation_class='RAW',
                from_location_id=locs['VIRT-SUPPLIER'].id,
                to_location_id=locs['WH-RAW'].id,
                quantity=Decimal('50'),
                unit_cost=Decimal('20'),
                lot_no='LOT-ALU-OTHER',
                partner_code='SUP-002',
                idempotency_key='P2-101-ALU-OTHER',
            ),
        )
        # Stock interim shows 2200 + 1000 = 3200 open
        interim0 = await recon_svc.stock_interim_report(db, org_id)
        assert interim0.total_open_amount == Decimal('3200.000000')

        # Generate supplier monthly statement (auto-picks rcv1 + rebate adjustment -100)
        stmt1 = await recon_svc.generate_statement(
            db,
            GenerateStatementRequest(
                org_id=org_id,
                party_type=PartyType.SUPPLIER,
                party_code='SUP-001',
                party_name='华东硅钢铝业',
                period_start=date(today.year, today.month, 1),
                period_end=today,
                adjustments=[StatementAdjustmentInput(amount=Decimal('-100'), remark='季度返利')],
            ),
        )
        assert stmt1.subtotal_amount == Decimal('2200.000000')
        assert stmt1.adjustment_amount == Decimal('-100.000000')
        assert stmt1.total_amount == Decimal('2100.000000')

        # Duplicate ledger reconciliation blocked
        with pytest.raises(errors.ConflictError, match='LEDGER_ALREADY_RECONCILED'):
            await recon_svc.generate_statement(
                db,
                GenerateStatementRequest(
                    org_id=org_id,
                    party_type=PartyType.SUPPLIER,
                    party_code='SUP-001',
                    party_name='华东硅钢铝业',
                    period_start=date(today.year, today.month, 1),
                    period_end=today,
                    ledger_ids=[rcv1.id],
                ),
            )

        # Cancel frees the ledger; regenerate & confirm
        await recon_svc.cancel_statement(db, stmt1.id)
        stmt2 = await recon_svc.generate_statement(
            db,
            GenerateStatementRequest(
                org_id=org_id,
                party_type=PartyType.SUPPLIER,
                party_code='SUP-001',
                party_name='华东硅钢铝业',
                period_start=date(today.year, today.month, 1),
                period_end=today,
            ),
        )
        confirmed = await recon_svc.confirm_statement(db, stmt2.id)
        assert confirmed.status == StatementStatus.CONFIRMED.value

        # Partial AP invoice #1: 60 kg @ 23.00 (price variance +60.00!)
        inv1 = await recon_svc.create_invoice(
            db,
            CreateInvoiceRequest(
                org_id=org_id,
                direction=InvoiceDirection.AP,
                party_code='SUP-001',
                party_name='华东硅钢铝业',
                invoice_date=today,
                due_date=today,  # overdue 5 days relative to as_of = today + 5
                tax_rate=Decimal('0.13'),
                statement_id=confirmed.id,
                lines=[
                    CreateInvoiceLineInput(
                        material_code='RM-ALU-COIL',
                        material_name='铝卷主材(kg)',
                        quantity=Decimal('60'),
                        invoice_unit_price=Decimal('23'),
                        source_ledger_id=rcv1.id,
                    )
                ],
                idempotency_key='P2-INV-AP-001',
            ),
        )
        assert inv1.three_way_status == ThreeWayStatus.PRICE_VARIANCE.value
        assert inv1.price_variance_amount == Decimal('60.000000')
        assert inv1.net_amount == Decimal('1380.000000')

        # Over-invoicing rejected (already 60 of 100 invoiced, trying 50)
        with pytest.raises(errors.ConflictError, match='INVOICE_QTY_EXCEEDS_RECEIPT'):
            await recon_svc.create_invoice(
                db,
                CreateInvoiceRequest(
                    org_id=org_id,
                    direction=InvoiceDirection.AP,
                    party_code='SUP-001',
                    party_name='华东硅钢铝业',
                    invoice_date=today,
                    due_date=today,
                    lines=[
                        CreateInvoiceLineInput(
                            material_code='RM-ALU-COIL',
                            material_name='铝卷主材(kg)',
                            quantity=Decimal('50'),
                            invoice_unit_price=Decimal('22'),
                            source_ledger_id=rcv1.id,
                        )
                    ],
                    idempotency_key='P2-INV-AP-OVER',
                ),
            )

        # Remaining AP invoice #2: 40 kg @ 22.00 (matched, clears Stock Interim completely!)
        inv2 = await recon_svc.create_invoice(
            db,
            CreateInvoiceRequest(
                org_id=org_id,
                direction=InvoiceDirection.AP,
                party_code='SUP-001',
                party_name='华东硅钢铝业',
                invoice_date=today,
                due_date=today + timedelta(days=30),
                tax_rate=Decimal('0.13'),
                lines=[
                    CreateInvoiceLineInput(
                        material_code='RM-ALU-COIL',
                        material_name='铝卷主材(kg)',
                        quantity=Decimal('40'),
                        invoice_unit_price=Decimal('22'),
                        source_ledger_id=rcv1.id,
                    )
                ],
                idempotency_key='P2-INV-AP-002',
            ),
        )
        assert inv2.three_way_status == ThreeWayStatus.MATCHED.value
        interim_after = await recon_svc.stock_interim_report(db, org_id)
        # SUP-001's 2200 is fully cleared; SUP-002's 1000 remains open
        assert interim_after.total_open_amount == Decimal('1000.000000')

        # Aging report separates overdue inv1 from not-due inv2
        ap_aging = await recon_svc.aging_report(db, org_id, 'AP', today + timedelta(days=5))
        assert len(ap_aging.rows) == 1
        assert ap_aging.rows[0].days_1_30 == inv1.gross_amount
        assert ap_aging.rows[0].not_due == inv2.gross_amount

        # One payment split across TWO invoices (many-to-many allocation)
        pay_amt = inv1.gross_amount + Decimal('200')
        pay = await recon_svc.record_payment(
            db,
            RecordPaymentRequest(
                org_id=org_id,
                direction=PaymentDirection.AP_PAYMENT,
                party_code='SUP-001',
                party_name='华东硅钢铝业',
                payment_date=today,
                amount=pay_amt,
                bank_ref='BANK-2026-001',
                allocations=[
                    RecordPaymentAllocationInput(invoice_id=inv1.id, allocated_amount=inv1.gross_amount),
                    RecordPaymentAllocationInput(invoice_id=inv2.id, allocated_amount=Decimal('200')),
                ],
                idempotency_key='P2-PAY-001',
            ),
        )
        assert pay.status == 'ALLOCATED'
        assert pay.unallocated_amount == Decimal('0')

        # Over-allocation rejected
        with pytest.raises(errors.ConflictError, match='PAYMENT_UNALLOCATED_INSUFFICIENT'):
            await recon_svc.allocate_payment(
                db,
                AllocatePaymentRequest(
                    payment_id=pay.id,
                    invoice_id=inv2.id,
                    allocated_amount=Decimal('1'),
                    idempotency_key='P2-ALC-OVER',
                ),
            )

        # Trial balance MUST be strictly balanced across all 101 + AP invoices + variance + VAT + bank payment
        tb = await svc.trial_balance(db, org_id, period_id)
        assert tb.balanced is True
        assert tb.difference == Decimal('0')

    asyncio.run(run())


def test_strict_shortage_policy_blocks_backflush() -> None:
    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        today = date.today()
        boot = await svc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=False))
        org_id = boot.org.id
        locs = {l.code: l for l in await svc.list_locations(db, org_id)}
        await svc.upsert_backflush_profile(
            db,
            CreateBackflushProfileRequest(
                org_id=org_id,
                product_code='FG-CORE',
                product_name='电机定子铁芯',
                component_code='CMP-CLEAT',
                component_name='扣片',
                issue_mode=IssueMode.BACKFLUSH_COMPLETE,
                qty_per_unit=Decimal('4'),
                valuation_class='RAW',
                standard_unit_cost=Decimal('0.15'),
                shortage_policy=ShortagePolicy.STRICT,
                line_side_location_id=locs['LS-STAMP-01'].id,
            ),
        )
        with pytest.raises(errors.ConflictError, match='LINE_SIDE_STOCK_INSUFFICIENT:CMP-CLEAT'):
            await svc.report_and_backflush(
                db,
                ReportBackflushRequest(
                    org_id=org_id,
                    business_date=today,
                    report_no='RPT-STRICT-1',
                    work_order_no='WO-CORE-001',
                    product_code='FG-CORE',
                    good_qty=Decimal('10'),
                    post_finished_receipt=False,
                    idempotency_key='TEST-STRICT-BF-1',
                ),
            )

    asyncio.run(run())


def test_review_hardening_invariants() -> None:
    """Regression coverage for P0/P1/P2 audit findings in erp_kernel."""
    from sqlalchemy import func, select

    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        today = date.today()
        boot1 = await svc.bootstrap_discrete_demo(
            db, BootstrapDiscreteDemoRequest(company_code='C1', plant_code='P1', seed_initial_stock=False)
        )
        boot2 = await svc.bootstrap_discrete_demo(
            db, BootstrapDiscreteDemoRequest(company_code='C2', plant_code='P2', seed_initial_stock=False)
        )
        o1, o2 = boot1.org.id, boot2.org.id
        l1_map = {l.code: l.id for l in await svc.list_locations(db, o1)}
        l2_map = {l.code: l.id for l in await svc.list_locations(db, o2)}

        # 1. 102 reversal recomputes moving-average unit_cost (100@10 + 100@20 -> rev 100@20 => avg 10)
        rcv_a = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=o1, business_date=today, movement_type_code='101',
                material_code='RM-MA', material_name='MA', valuation_class='RAW',
                from_location_id=l1_map['VIRT-SUPPLIER'], to_location_id=l1_map['WH-RAW'],
                quantity=Decimal('100'), unit_cost=Decimal('10'), partner_code='SUP-A',
                idempotency_key='HRD-101-A-001',
            ),
        )
        rcv_b = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=o1, business_date=today, movement_type_code='101',
                material_code='RM-MA', material_name='MA', valuation_class='RAW',
                from_location_id=l1_map['VIRT-SUPPLIER'], to_location_id=l1_map['WH-RAW'],
                quantity=Decimal('100'), unit_cost=Decimal('20'), partner_code='SUP-A',
                idempotency_key='HRD-101-B-001',
            ),
        )
        rev_b1 = await svc.reverse_movement(
            db, rcv_b.id, ReverseMovementRequest(business_date=today, reason_code='ERR', idempotency_key='HRD-102-B-001')
        )
        # Same idempotency_key replay succeeds instead of 409 ALREADY_REVERSED
        rev_b2 = await svc.reverse_movement(
            db, rcv_b.id, ReverseMovementRequest(business_date=today, reason_code='ERR', idempotency_key='HRD-102-B-001')
        )
        assert rev_b2.id == rev_b1.id
        bal_ma = session.scalar(
            select(KernelStockWipBalance).where(
                KernelStockWipBalance.org_id == o1,
                KernelStockWipBalance.location_id == l1_map['WH-RAW'],
                KernelStockWipBalance.material_code == 'RM-MA',
            )
        )
        assert bal_ma.quantity == Decimal('100.000000')
        assert bal_ma.unit_cost == Decimal('10.000000')

        # 2. 551 scrap from WH-RAW credits 1403 (not 5001)
        scrap_led = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=o1, business_date=today, movement_type_code='551',
                material_code='RM-MA', material_name='MA', valuation_class='RAW',
                from_location_id=l1_map['WH-RAW'], to_location_id=l1_map['VIRT-SCRAP'],
                quantity=Decimal('10'), idempotency_key='HRD-551-WH-001',
            ),
        )
        scrap_cr_codes = set(
            session.scalars(
                select(KernelUniversalJournal.account_code).where(
                    KernelUniversalJournal.source_ledger_id == scrap_led.id,
                    KernelUniversalJournal.credit_amount > 0,
                )
            ).all()
        )
        assert scrap_cr_codes == {'1403'}

        # 3. Duplicate source_ledger_id in one invoice rejected; reversed receipt rejected; unmatched AP avoids 2202
        with pytest.raises(errors.ConflictError, match='INVOICE_QTY_EXCEEDS_RECEIPT'):
            await recon_svc.create_invoice(
                db,
                CreateInvoiceRequest(
                    org_id=o1, direction=InvoiceDirection.AP, party_code='SUP-A', party_name='SA',
                    invoice_date=today, due_date=today, tax_rate=Decimal('0'),
                    lines=[
                        CreateInvoiceLineInput(material_code='RM-MA', material_name='MA', quantity=Decimal('60'), invoice_unit_price=Decimal('10'), source_ledger_id=rcv_a.id),
                        CreateInvoiceLineInput(material_code='RM-MA', material_name='MA', quantity=Decimal('60'), invoice_unit_price=Decimal('10'), source_ledger_id=rcv_a.id),
                    ],
                    idempotency_key='HRD-INV-DUP-001',
                ),
            )
        with pytest.raises(errors.ConflictError, match='KERNEL_RECEIPT_LEDGER_REVERSED'):
            await recon_svc.create_invoice(
                db,
                CreateInvoiceRequest(
                    org_id=o1, direction=InvoiceDirection.AP, party_code='SUP-A', party_name='SA',
                    invoice_date=today, due_date=today, tax_rate=Decimal('0'),
                    lines=[
                        CreateInvoiceLineInput(material_code='RM-MA', material_name='MA', quantity=Decimal('10'), invoice_unit_price=Decimal('20'), source_ledger_id=rcv_b.id),
                    ],
                    idempotency_key='HRD-INV-REV-001',
                ),
            )
        # Unmatched AP line debits 1403, NOT 2202
        unmatched_inv = await recon_svc.create_invoice(
            db,
            CreateInvoiceRequest(
                org_id=o1, direction=InvoiceDirection.AP, party_code='SUP-A', party_name='SA',
                invoice_date=today, due_date=today, tax_rate=Decimal('0'),
                lines=[
                    CreateInvoiceLineInput(material_code='RM-DIRECT', material_name='Direct', quantity=Decimal('1'), invoice_unit_price=Decimal('50')),
                ],
                idempotency_key='HRD-INV-UNM-001',
            ),
        )
        unm_dr_codes = set(
            session.scalars(
                select(KernelUniversalJournal.account_code).where(
                    KernelUniversalJournal.voucher_no == unmatched_inv.voucher_no,
                    KernelUniversalJournal.debit_amount > 0,
                )
            ).all()
        )
        assert unm_dr_codes == {'1403'}

        # 4. Fractional rounding balance (1.5 * 10.000001 vs 1.5 * 11.000002) succeeds without 409 unbalanced
        rcv_frac = await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=o1, business_date=today, movement_type_code='101',
                material_code='RM-FRAC', material_name='FRAC', valuation_class='RAW',
                from_location_id=l1_map['VIRT-SUPPLIER'], to_location_id=l1_map['WH-RAW'],
                quantity=Decimal('1.5'), unit_cost=Decimal('10.000001'), partner_code='SUP-F',
                idempotency_key='HRD-101-FRAC-001',
            ),
        )
        inv_frac = await recon_svc.create_invoice(
            db,
            CreateInvoiceRequest(
                org_id=o1, direction=InvoiceDirection.AP, party_code='SUP-F', party_name='SF',
                invoice_date=today, due_date=today, tax_rate=Decimal('0'),
                lines=[
                    CreateInvoiceLineInput(
                        material_code='RM-FRAC', material_name='FRAC',
                        quantity=Decimal('1.5'), invoice_unit_price=Decimal('11.000002'),
                        source_ledger_id=rcv_frac.id,
                    ),
                ],
                idempotency_key='HRD-INV-FRAC-001',
            ),
        )
        assert inv_frac.net_amount == Decimal('16.500003')
        # Reversing invoiced receipt is blocked
        with pytest.raises(errors.ConflictError, match='KERNEL_CANNOT_REVERSE_INVOICED_LEDGER'):
            await svc.reverse_movement(
                db, rcv_frac.id, ReverseMovementRequest(business_date=today, reason_code='ERR', idempotency_key='HRD-102-FRAC-001')
            )

        # 5. Settlement posts price_variance -> 5001 strictly 0; multi-org WO-SHARED isolated; settled WO rejects new movements
        await svc.ensure_wip_location(db, o1, 'WO-SHARED')
        await svc.ensure_wip_location(db, o2, 'WO-SHARED')
        s1 = await svc.settle_work_order(
            db,
            SettleWorkOrderRequest(
                org_id=o1, business_date=today, work_order_no='WO-SHARED', product_code='FG-TOPCOVER',
                planned_qty=Decimal('10'), good_qty=Decimal('10'), labor_overhead_cost=Decimal('100'),
                price_variance=Decimal('50'), idempotency_key='HRD-STL-O1',
            ),
        )
        s2 = await svc.settle_work_order(
            db,
            SettleWorkOrderRequest(
                org_id=o2, business_date=today, work_order_no='WO-SHARED', product_code='FG-TOPCOVER',
                planned_qty=Decimal('5'), good_qty=Decimal('5'), labor_overhead_cost=Decimal('20'),
                price_variance=Decimal('0'), idempotency_key='HRD-STL-O2',
            ),
        )
        assert s1.org_id == o1 and s2.org_id == o2 and s1.id != s2.id
        dr_5001, cr_5001 = session.execute(
            select(
                func.coalesce(func.sum(KernelUniversalJournal.debit_amount), 0),
                func.coalesce(func.sum(KernelUniversalJournal.credit_amount), 0),
            ).where(
                KernelUniversalJournal.org_id == o1,
                KernelUniversalJournal.work_order_no == 'WO-SHARED',
                KernelUniversalJournal.account_code == '5001',
            )
        ).one()
        assert Decimal(str(dr_5001)) - Decimal(str(cr_5001)) == Decimal('0')

        wip1 = await svc.ensure_wip_location(db, o1, 'WO-SHARED')
        with pytest.raises(errors.ConflictError, match='WORK_ORDER_ALREADY_SETTLED'):
            await svc.post_movement(
                db,
                PostMovementRequest(
                    org_id=o1, business_date=today, movement_type_code='261',
                    material_code='RM-MA', material_name='MA', valuation_class='RAW',
                    from_location_id=l1_map['WH-RAW'], to_location_id=wip1.id,
                    quantity=Decimal('1'), work_order_no='WO-SHARED',
                    idempotency_key='HRD-POST-SETTLED-WO',
                ),
            )

        # Trial balance across both orgs remains strictly balanced
        tb1 = await svc.trial_balance(db, o1)
        tb2 = await svc.trial_balance(db, o2)
        assert tb1.balanced is True and tb1.difference == Decimal('0')
        assert tb2.balanced is True and tb2.difference == Decimal('0')

    asyncio.run(run())


def test_financial_reports_variance_and_period_close_carry_forward() -> None:
    """Phase 4: Income statement, balance sheet, WO variance, 5-point close check, and 4103 P&L carry-forward."""
    from sqlalchemy import select

    session = _make_memory_db()
    db = _SyncAsAsyncSession(session)

    async def run() -> None:
        today = date.today()
        boot = await svc.bootstrap_discrete_demo(db, BootstrapDiscreteDemoRequest(seed_initial_stock=True))
        org_id = boot.org.id
        period_id = boot.period.id
        locs = {l.code: l for l in await svc.list_locations(db, org_id)}
        wip_loc = await svc.ensure_wip_location(db, org_id, 'WO-P4-001')

        # 1. Replenish line-side (leave CMP-SEAL-RING short to trigger backlog first)
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='311',
                material_code='CMP-SEAL-RING', material_name='密封圈', valuation_class='RAW',
                from_location_id=locs['WH-RAW'].id, to_location_id=locs['LS-STAMP-01'].id,
                quantity=Decimal('100'), idempotency_key='P4-311-RING-1',
            ),
        )
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='311',
                material_code='PKG-TRAY', material_name='吸塑盘(包材)', valuation_class='RAW',
                from_location_id=locs['WH-RAW'].id, to_location_id=locs['LS-STAMP-01'].id,
                quantity=Decimal('100'), idempotency_key='P4-311-TRAY-1',
            ),
        )
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='311',
                material_code='CMP-VENT-VALVE', material_name='防爆阀(关键件)', valuation_class='RAW',
                from_location_id=locs['WH-RAW'].id, to_location_id=locs['LS-STAMP-01'].id,
                quantity=Decimal('120'), lot_no='LOT-VALVE-01', idempotency_key='P4-311-VALVE-1',
            ),
        )
        # Direct issue aluminum coil
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='261',
                material_code='RM-ALU-COIL', material_name='铝卷主材(kg)', valuation_class='RAW',
                from_location_id=locs['WH-RAW'].id, to_location_id=wip_loc.id,
                quantity=Decimal('21'), lot_no='LOT-ALU-2026A', work_order_no='WO-P4-001',
                idempotency_key='P4-261-ALU-1',
            ),
        )
        bf_res = await svc.report_and_backflush(
            db,
            ReportBackflushRequest(
                org_id=org_id, business_date=today, report_no='RPT-P4-001',
                work_order_no='WO-P4-001', product_code='FG-TOPCOVER', product_name='电池顶盖',
                good_qty=Decimal('100'), scrap_qty=Decimal('2'),
                component_lots={'CMP-VENT-VALVE': 'LOT-VALVE-01'},
                idempotency_key='P4-BF-0001',
            ),
        )
        # Open backlog must block close_check
        check_blocked = await svc.period_close_check(db, period_id)
        assert check_blocked.can_close is False
        assert check_blocked.blocking_count >= 1
        assert any(i.code == 'OPEN_BACKFLUSH_BACKLOG' and not i.passed for i in check_blocked.items)

        # Clear backlog
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='311',
                material_code='CMP-SEAL-RING', material_name='密封圈', valuation_class='RAW',
                from_location_id=locs['WH-RAW'].id, to_location_id=locs['LS-STAMP-01'].id,
                quantity=Decimal('150'), idempotency_key='P4-311-RING-2',
            ),
        )
        ring_log = next(l for l in bf_res.logs if l.component_code == 'CMP-SEAL-RING')
        await svc.clear_backflush_backlog(
            db, ring_log.id, ClearBacklogRequest(business_date=today, idempotency_key='P4-CLR-0001')
        )
        # Recover offcut & consume remaining WIP to zero
        await svc.recover_offcut(
            db,
            RecoverOffcutRequest(
                org_id=org_id, business_date=today, work_order_no='WO-P4-001',
                material_code='RM-ALU-COIL', material_name='铝材冲压边角料(kg)',
                offcut_location_id=locs['WH-OFFCUT'].id, quantity=Decimal('3'),
                unit_cost=Decimal('12'), lot_no='LOT-ALU-2026A', idempotency_key='P4-531-0001',
            ),
        )
        wip_items = (await svc.list_wip_summary(db, org_id))[0].items
        for idx, item in enumerate(wip_items):
            await svc.consume_wip_for_completion(
                db,
                PostMovementRequest(
                    org_id=org_id, business_date=today, movement_type_code='109',
                    material_code=item.material_code, material_name=item.material_name,
                    valuation_class='RAW', from_location_id=wip_loc.id,
                    to_location_id=locs['VIRT-TRANSFORM'].id, quantity=item.quantity,
                    lot_no=item.lot_no, work_order_no='WO-P4-001', idempotency_key=f'P4-109-000{idx}',
                ),
            )
        # Settle WO with labor/overhead and price variance
        settled = await svc.settle_work_order(
            db,
            SettleWorkOrderRequest(
                org_id=org_id, business_date=today, work_order_no='WO-P4-001',
                product_code='FG-TOPCOVER', planned_qty=Decimal('100'),
                good_qty=Decimal('100'), scrap_qty=Decimal('2'),
                labor_overhead_cost=Decimal('350'), price_variance=Decimal('15'),
                idempotency_key='P4-STL-0001',
            ),
        )
        # Ship 60 covers (COGS 6401) & issue AR invoice (Revenue 6001)
        await svc.post_movement(
            db,
            PostMovementRequest(
                org_id=org_id, business_date=today, movement_type_code='601',
                material_code='FG-TOPCOVER', material_name='电池顶盖', valuation_class='FG',
                from_location_id=locs['WH-FG'].id, to_location_id=locs['VIRT-CUSTOMER'].id,
                quantity=Decimal('60'), partner_code='CUS-P4', partner_name='测试客户',
                idempotency_key='P4-601-0001',
            ),
        )
        await recon_svc.create_invoice(
            db,
            CreateInvoiceRequest(
                org_id=org_id, direction=InvoiceDirection.AR,
                party_code='CUS-P4', party_name='测试客户',
                invoice_date=today, due_date=today, tax_rate=Decimal('0.13'),
                lines=[CreateInvoiceLineInput(
                    material_code='FG-TOPCOVER', material_name='电池顶盖',
                    quantity=Decimal('60'), invoice_unit_price=Decimal('25'),
                )],
                idempotency_key='P4-AR-0001',
            ),
        )
        # Post AP invoice with price variance (+2/kg on 10 kg = +20 PPV in 5202)
        interim = await recon_svc.stock_interim_report(db, org_id)
        alu_rcv = next(r for r in interim.items if r.material_code == 'RM-ALU-COIL')
        await recon_svc.create_invoice(
            db,
            CreateInvoiceRequest(
                org_id=org_id, direction=InvoiceDirection.AP,
                party_code='SUP-P4', party_name='测试供应商',
                invoice_date=today, due_date=today, tax_rate=Decimal('0.13'),
                lines=[CreateInvoiceLineInput(
                    material_code=alu_rcv.material_code, material_name=alu_rcv.material_name,
                    quantity=Decimal('10'), invoice_unit_price=alu_rcv.unit_cost + Decimal('2'),
                    source_ledger_id=alu_rcv.ledger_id,
                )],
                idempotency_key='P4-AP-0001',
            ),
        )
        # Create a draft statement to verify WARNING severity (does not block close)
        await recon_svc.generate_statement(
            db,
            GenerateStatementRequest(
                org_id=org_id, party_type=PartyType.CUSTOMER,
                party_code='CUS-P4', party_name='测试客户',
                period_start=date(today.year, today.month, 1), period_end=today,
            ),
        )

        # Pre-close check: PASS blocking, WARNING on draft statement
        check_ready = await svc.period_close_check(db, period_id)
        assert check_ready.can_close is True
        assert check_ready.blocking_count == 0
        assert check_ready.warning_count >= 1
        assert len(check_ready.items) == 5

        # Pre-close Income Statement & Balance Sheet
        inc_before = await svc.income_statement(db, org_id, period_id)
        assert inc_before.revenue == Decimal('1500.000000')
        assert inc_before.purchase_price_variance == Decimal('35.000000')  # 15 (WO) + 20 (AP)
        assert inc_before.gross_profit == inc_before.revenue - inc_before.cost_of_goods_sold - inc_before.production_variance - inc_before.purchase_price_variance
        assert inc_before.net_profit == inc_before.gross_profit

        bs_before = await svc.balance_sheet(db, org_id, period_id)
        assert bs_before.balanced is True and bs_before.difference == Decimal('0')
        assert bs_before.posted_equity == Decimal('0')
        assert bs_before.unclosed_net_profit == inc_before.net_profit

        # Work Order Variance report
        wov = await svc.work_order_variance_report(db, org_id, period_id)
        assert wov.settled_count == 1
        row = wov.rows[0]
        assert row.work_order_no == 'WO-P4-001'
        assert row.yield_pct == Decimal('98.04')
        assert row.actual_net_cost == settled.act_material_cost - settled.offcut_credit_amount + settled.labor_overhead_cost
        assert row.total_variance == settled.usage_variance + settled.price_variance

        # Close period with automatic P&L carry-forward to 4103
        closed = await svc.close_period(db, period_id, carry_forward_pnl=True)
        assert closed.status == 'CLOSED'
        clo_lines = list(
            session.scalars(
                select(KernelUniversalJournal).where(
                    KernelUniversalJournal.org_id == org_id,
                    KernelUniversalJournal.period_id == period_id,
                    KernelUniversalJournal.voucher_no.startswith('CLO-'),
                )
            ).all()
        )
        assert len(clo_lines) >= 2
        assert any(ln.account_code == '4103' for ln in clo_lines)

        # Trial balance stays strictly balanced
        tb_after = await svc.trial_balance(db, org_id, period_id)
        assert tb_after.balanced is True and tb_after.difference == Decimal('0')

        # Income statement AFTER close still shows the real period profit (CLO-* excluded)
        inc_after = await svc.income_statement(db, org_id, period_id)
        assert inc_after.revenue == inc_before.revenue
        assert inc_after.cost_of_goods_sold == inc_before.cost_of_goods_sold
        assert inc_after.net_profit == inc_before.net_profit

        # Balance sheet AFTER close: unclosed profit moves cleanly to 4103 equity!
        bs_after = await svc.balance_sheet(db, org_id, period_id)
        assert bs_after.balanced is True and bs_after.difference == Decimal('0')
        assert bs_after.unclosed_net_profit == Decimal('0')
        assert bs_after.posted_equity == inc_before.net_profit

        # Re-closing is idempotent and does not duplicate CLO-* entries
        closed2 = await svc.close_period(db, period_id, carry_forward_pnl=True)
        assert closed2.status == 'CLOSED'
        clo_lines_2 = list(
            session.scalars(
                select(KernelUniversalJournal).where(
                    KernelUniversalJournal.org_id == org_id,
                    KernelUniversalJournal.period_id == period_id,
                    KernelUniversalJournal.voucher_no.startswith('CLO-'),
                )
            ).all()
        )
        assert len(clo_lines_2) == len(clo_lines)

    asyncio.run(run())
