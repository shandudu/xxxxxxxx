from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend.common.enums import RoleDataRuleExpressionType
from backend.common.exception import errors
from backend.plugin.finance.enums import BankDirection, FinancePeriodStatus, FixedAssetStatus
from backend.plugin.finance.schema.finance import BankReconcileRequest
from backend.plugin.finance.service.finance_service import FinanceService
from backend.plugin.inventory.enums import StockTransactionType
from backend.plugin.inventory.service.shelf_life_service import ShelfLifeService
from backend.plugin.production.packaging_enums import HandlingUnitStatus, PackagingTaskStatus
from backend.plugin.production.schema.packaging import ScanPackagingItem
from backend.plugin.production.service.engineering_service import EngineeringService
from backend.plugin.production.service.packaging_service import PackagingService
from backend.plugin.sales.service.hu_shipping_service import HuShippingService
from backend.plugin.trace.enums import LotStatus, QualityStatus


def test_fixed_asset_book_depreciation_uses_straight_line_formula() -> None:
    period = SimpleNamespace(id=1, status=FinancePeriodStatus.OPEN, end_date=date(2026, 12, 31))
    asset = SimpleNamespace(
        id=10,
        asset_name='CNC冲床',
        status=FixedAssetStatus.ACTIVE,
        acquisition_date=date(2026, 1, 1),
        original_value=Decimal('12000'),
        residual_value=Decimal('0'),
        useful_life_months=12,
        accumulated_depreciation=Decimal('2000'),
        net_value=Decimal('10000'),
    )
    voucher = SimpleNamespace(id=99)

    def fake_add(obj):
        if getattr(obj, 'id', None) is None:
            obj.id = 1

    db = SimpleNamespace(
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [asset])),
        scalar=AsyncMock(return_value=None),
        add=Mock(side_effect=fake_add),
        flush=AsyncMock(),
    )

    orig_period = FinanceService._period
    orig_voucher = FinanceService._fixed_asset_voucher
    FinanceService._period = AsyncMock(return_value=period)
    FinanceService._fixed_asset_voucher = AsyncMock(return_value=voucher)
    try:
        summary = asyncio.run(FinanceService.run_fixed_asset_depreciation(db, 1))
    finally:
        FinanceService._period = orig_period
        FinanceService._fixed_asset_voucher = orig_voucher

    # Straight-line monthly depreciation: (12000 - 0) / 12 = 1000 (NOT remaining / 12 = 833.333333)
    assert summary.total_depreciation == Decimal('1000.000000')
    assert asset.accumulated_depreciation == Decimal('3000.000000')
    assert asset.net_value == Decimal('9000.000000')


def test_inventory_valuation_includes_adjustment_transactions() -> None:
    now = datetime(2026, 12, 10, tzinfo=dt_timezone.utc)
    period = SimpleNamespace(id=1, status=FinancePeriodStatus.OPEN, start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))
    material = SimpleNamespace(id=5, material_code='RM-01', material_name='铝卷')
    txs = [
        SimpleNamespace(id=1, material_id=5, transaction_type=StockTransactionType.RECEIPT, quantity_delta=Decimal('10'), occurred_at=now, reference_type='PO', reference_id=1),
        SimpleNamespace(id=2, material_id=5, transaction_type=StockTransactionType.ADJUSTMENT, quantity_delta=Decimal('5'), occurred_at=now, reference_type='ADJ', reference_id=2),
        SimpleNamespace(id=3, material_id=5, transaction_type=StockTransactionType.ADJUSTMENT, quantity_delta=Decimal('-3'), occurred_at=now, reference_type='ADJ', reference_id=3),
    ]
    def fake_add(obj):
        if getattr(obj, 'id', None) is None:
            obj.id = 1

    db = SimpleNamespace(
        scalars=AsyncMock(side_effect=[
            SimpleNamespace(all=lambda: [5]),  # material_ids
            SimpleNamespace(all=lambda: []),  # WorkOrderCost
            SimpleNamespace(all=lambda: txs),  # txs
        ]),
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(1, Decimal('10'))])),
        scalar=AsyncMock(side_effect=[material, None]),
        add=Mock(side_effect=fake_add),
        flush=AsyncMock(),
    )
    orig_period = FinanceService._period
    FinanceService._period = AsyncMock(return_value=period)
    try:
        rows = asyncio.run(FinanceService.calculate_inventory_valuation(db, 1))
    finally:
        FinanceService._period = orig_period

    assert len(rows) == 1
    assert rows[0].receipt_quantity == Decimal('15.000000')
    assert rows[0].issue_quantity == Decimal('3.000000')
    assert rows[0].closing_quantity == Decimal('12.000000')
    assert rows[0].closing_value == Decimal('120.000000')


def test_reconcile_bank_blocks_double_reconciliation_across_statements() -> None:
    statement = SimpleNamespace(id=2, direction=BankDirection.IN, amount=Decimal('100'))
    target = SimpleNamespace(id=77, amount=Decimal('100'))
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[
            statement,  # BankStatement
            target,  # ARReceipt
            None,  # no duplicate on statement #2
            Decimal('100'),  # already matched 100 across other statements!
        ]),
        add=Mock(),
        flush=AsyncMock(),
    )
    with pytest.raises(errors.RequestError, match='BANK_RECONCILIATION_EXCEEDS_TARGET'):
        asyncio.run(
            FinanceService.reconcile_bank(
                db, BankReconcileRequest(statement_id=2, target_type='AR_RECEIPT', target_id=77, amount=Decimal('100'))
            )
        )


def test_revoke_token_deletes_refresh_token_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.common.security import jwt as jwt_mod

    deleted_keys: list[str] = []

    async def fake_delete(key: str):
        deleted_keys.append(key)

    monkeypatch.setattr(jwt_mod, 'redis_client', SimpleNamespace(delete=fake_delete))
    asyncio.run(jwt_mod.revoke_token(42, 'sess-abc'))

    assert any('refresh' in k.lower() for k in deleted_keys)
    assert len(deleted_keys) == 3


def test_data_permission_resolves_now_template_to_datetime() -> None:
    from dataclasses import dataclass
    import sqlalchemy as sa
    from backend.common.security import permission as perm_mod

    @dataclass(frozen=True)
    class FakeRule:
        model: str
        column: str
        expression: RoleDataRuleExpressionType
        value: str
        operator: int

    meta = sa.MetaData()
    tbl = sa.Table(
        'test_perm_tbl',
        meta,
        sa.Column('id', sa.Integer),
        sa.Column('occurred_at', sa.DateTime(timezone=True)),
    )
    rule = FakeRule(
        model='__ALL__',
        column='occurred_at',
        expression=RoleDataRuleExpressionType.le,
        value='${now}',
        operator=0,
    )
    user = SimpleNamespace(
        id=1,
        dept_id=2,
        is_superuser=False,
        roles=[SimpleNamespace(status=1, is_filter_scopes=True, scopes=[SimpleNamespace(status=1, rules=[rule])])],
    )
    request = SimpleNamespace(user=user)
    clause = perm_mod.filter_data_permission(request, tbl)
    compiled = clause.compile()
    bound_values = list(compiled.params.values())
    assert len(bound_values) == 1
    assert isinstance(bound_values[0], datetime)


def test_hu_shipping_post_rejects_different_idempotency_key_when_posted(monkeypatch: pytest.MonkeyPatch) -> None:
    pick = SimpleNamespace(id=1, status='POSTED', post_key='KEY-ORIGINAL')
    monkeypatch.setattr(HuShippingService, 'locked_pick', AsyncMock(return_value=(pick, [], SimpleNamespace(), SimpleNamespace())))
    monkeypatch.setattr(HuShippingService, 'detail', AsyncMock(return_value=pick))
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))

    with pytest.raises(errors.ConflictError, match='HU_PICK_ALREADY_POSTED'):
        asyncio.run(HuShippingService.post(db, 1, SimpleNamespace(idempotency_key='KEY-DIFFERENT')))


def test_packaging_scan_rejects_lotless_serial_on_lot_bound_task(monkeypatch: pytest.MonkeyPatch) -> None:
    hu = SimpleNamespace(
        id=1, task_id=2, status=HandlingUnitStatus.OPEN, quantity=Decimal('0'), capacity=Decimal('10'), version=1
    )
    task = SimpleNamespace(
        id=2, specification_id=6, status=PackagingTaskStatus.IN_PROGRESS, material_id=3, lot_id=4, planned_quantity=Decimal('10'), packed_quantity=Decimal('0')
    )
    spec = SimpleNamespace(require_quality_release=False, require_weight_check=False, allow_partial_carton=True)
    serial = SimpleNamespace(id=9, material_id=3, lot_id=None, status='ACTIVE', quality_status='PASS')

    monkeypatch.setattr(PackagingService, '_lock_hu_task', AsyncMock(return_value=(hu, task)))
    monkeypatch.setattr(PackagingService, '_spec', AsyncMock(return_value=spec))
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[None, None, serial, None]), flush=AsyncMock(), add=Mock())

    with pytest.raises(errors.ConflictError, match='PACKAGING_LOT_NOT_FROM_REPORT'):
        asyncio.run(PackagingService.scan_item(db, 1, ScanPackagingItem(code='SN-NOLOT', idempotency_key='SCAN:123456789')))


def test_packaging_release_to_stock_rejects_open_rework(monkeypatch: pytest.MonkeyPatch) -> None:
    task = SimpleNamespace(
        id=2,
        material_id=3,
        specification_id=6,
        status=PackagingTaskStatus.PACKED,
        packed_quantity=Decimal('10'),
        planned_quantity=Decimal('10'),
        stock_transaction_id=100,
    )
    hu = SimpleNamespace(id=1, status=HandlingUnitStatus.SEALED)
    spec = SimpleNamespace(require_quality_release=False)

    monkeypatch.setattr(PackagingService, '_task', AsyncMock(return_value=task))
    monkeypatch.setattr(PackagingService, '_spec', AsyncMock(return_value=spec))
    from backend.plugin.inventory.service import hu_stock_guard
    monkeypatch.setattr(hu_stock_guard.HuStockGuard, 'lock_materials', AsyncMock())

    db = SimpleNamespace(
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [hu])),
        scalar=AsyncMock(return_value=55),  # open PackagingRework.id
    )

    with pytest.raises(errors.ConflictError, match='PACKAGING_REWORK_REINSPECTION_REQUIRED'):
        asyncio.run(PackagingService.release_to_stock(db, 2))


def test_engineering_approve_blocks_creator_self_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    change = SimpleNamespace(
        id=1,
        product_material_id=10,
        status='SUBMITTED',
        version=2,
        created_by=7,
        submitted_by=8,
        snapshot_hash='abc',
    )
    monkeypatch.setattr(EngineeringService, 'actor', lambda: 7)
    monkeypatch.setattr(EngineeringService, 'replay', AsyncMock(return_value=None))
    monkeypatch.setattr(EngineeringService, 'model', AsyncMock(return_value=change))
    monkeypatch.setattr(EngineeringService, 'require_policy', AsyncMock())
    monkeypatch.setattr(EngineeringService, 'documents', AsyncMock(return_value=(None, None, None, None)))
    monkeypatch.setattr(EngineeringService, 'current_source', AsyncMock())
    monkeypatch.setattr(EngineeringService, 'snapshot', AsyncMock(return_value={}))
    monkeypatch.setattr(EngineeringService, 'digest', lambda _s: 'abc')
    monkeypatch.setattr(EngineeringService, 'validate_targets', AsyncMock())

    obj = SimpleNamespace(
        expected_version=2,
        reason='approve test',
        idempotency_key='ECO-APP-123456',
        model_dump=lambda mode='json': {'expected_version': 2, 'reason': 'approve test', 'idempotency_key': 'ECO-APP-123456'},
    )
    with pytest.raises(errors.ForbiddenError, match='ECO_SELF_APPROVAL_FORBIDDEN'):
        asyncio.run(EngineeringService.action(None, 1, 'approve', obj))


def test_shelf_life_accepts_naive_new_expiry_date(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.plugin.inventory.enums import LotHoldReason, LotHoldStatus
    from backend.plugin.quality.enums import InspectionResult, InspectionStatus

    hold = SimpleNamespace(
        id=1,
        lot_id=2,
        inspection_id=3,
        reason=LotHoldReason.EXPIRED,
        status=LotHoldStatus.AWAITING_RETEST,
        new_expiry_date=None,
        decided_at=None,
        decided_by=None,
        decision_reason=None,
    )
    inspection = SimpleNamespace(id=3, status=InspectionStatus.COMPLETED, result=InspectionResult.PASS)
    lot = SimpleNamespace(id=2, expiry_date=None, status=LotStatus.HOLD, quality_status=QualityStatus.PASS)
    naive_future = (datetime.now() + timedelta(days=30)).replace(tzinfo=None)

    monkeypatch.setattr(ShelfLifeService, '_operator_id', lambda: 1)
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[hold, inspection, lot, None]),
        flush=AsyncMock(),
    )
    obj = SimpleNamespace(new_expiry_date=naive_future, decision_reason='retest ok')
    # Should not raise TypeError comparing naive vs aware datetime
    res = None
    try:
        res = asyncio.run(ShelfLifeService.release_hold(db, 1, obj))
    except TypeError as exc:
        pytest.fail(f'Unexpected naive/aware TypeError: {exc}')
    except Exception:
        # Pydantic validation on stubbed hold is okay; we already passed the comparison & lot update
        pass
    assert lot.expiry_date is not None and lot.expiry_date.tzinfo is not None
    assert res is not None or hold.status == LotHoldStatus.RELEASED


def test_data_permission_dept_none_and_date_now_fail_closed() -> None:
    from dataclasses import dataclass
    import sqlalchemy as sa
    from backend.common.security import permission as perm_mod

    @dataclass(frozen=True)
    class FakeRule:
        model: str
        column: str
        expression: RoleDataRuleExpressionType
        value: str
        operator: int

    meta = sa.MetaData()
    tbl = sa.Table(
        'test_perm_hard',
        meta,
        sa.Column('dept_id', sa.Integer),
        sa.Column('biz_date', sa.Date),
    )

    def mk_req(dept_id, rule):
        user = SimpleNamespace(
            id=1,
            dept_id=dept_id,
            is_superuser=False,
            roles=[SimpleNamespace(status=1, is_filter_scopes=True, scopes=[SimpleNamespace(status=1, rules=[rule])])],
        )
        return SimpleNamespace(user=user)

    for expr in (
        RoleDataRuleExpressionType.gt,
        RoleDataRuleExpressionType.eq,
        RoleDataRuleExpressionType.ne,
        RoleDataRuleExpressionType.not_in,
    ):
        clause = perm_mod.filter_data_permission(
            mk_req(None, FakeRule('__ALL__', 'dept_id', expr, '${dept_id}', 0)), tbl
        )
        sql = str(clause.compile()).upper()
        assert 'IS NULL' not in sql and 'IS NOT NULL' not in sql

    c_date = perm_mod.filter_data_permission(
        mk_req(1, FakeRule('__ALL__', 'biz_date', RoleDataRuleExpressionType.le, '${now}', 0)), tbl
    )
    val = list(c_date.compile().params.values())[0]
    assert type(val) is date


def test_finance_match_three_way_multi_line_different_prices() -> None:
    from backend.plugin.finance.enums import ThreeWayMatchStatus
    from backend.plugin.finance.schema.finance import ThreeWayMatchRequest

    po_l1 = SimpleNamespace(id=1, ordered_quantity=Decimal('10'), received_quantity=Decimal('10'), unit_price=Decimal('100'))
    po_l2 = SimpleNamespace(id=2, ordered_quantity=Decimal('10'), received_quantity=Decimal('10'), unit_price=Decimal('200'))
    rc_l1 = SimpleNamespace(id=11, supplier_receipt_id=50, purchase_order_line_id=1, quantity=Decimal('10'))
    rc_l2 = SimpleNamespace(id=12, supplier_receipt_id=50, purchase_order_line_id=2, quantity=Decimal('10'))
    inv = SimpleNamespace(id=90, supplier_id=7, source_type='SUPPLIER_RECEIPT', source_id=50, net_amount=Decimal('3000'))

    def fake_add(obj):
        if getattr(obj, 'id', None) is None:
            obj.id = 1

    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[po_l1, rc_l1, inv, 7, None]),
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(rc_l1, po_l1), (rc_l2, po_l2)])),
        add=Mock(side_effect=fake_add),
        flush=AsyncMock(),
    )
    res = asyncio.run(
        FinanceService.match_three_way(
            db, ThreeWayMatchRequest(purchase_order_line_id=1, supplier_receipt_line_id=11, ap_invoice_id=90)
        )
    )
    assert res.status == ThreeWayMatchStatus.MATCHED
    assert res.invoiced_unit_price == Decimal('100.000000')
    assert res.price_variance == Decimal('0.000000')


def test_finance_auto_reconcile_ignores_null_ref_and_skips_matched() -> None:
    st_null = SimpleNamespace(id=1, direction=BankDirection.IN, reference_no=None, amount=Decimal('100'))
    db_null = SimpleNamespace(scalar=AsyncMock(return_value=st_null), scalars=AsyncMock())
    res_null = asyncio.run(FinanceService.auto_reconcile_bank(db_null, 1))
    assert res_null is st_null
    db_null.scalars.assert_not_awaited()

    st_dup = SimpleNamespace(id=2, direction=BankDirection.IN, reference_no='REF-1', amount=Decimal('100'))
    cand1 = SimpleNamespace(id=10, amount=Decimal('100'))
    cand2 = SimpleNamespace(id=11, amount=Decimal('100'))
    db_dup = SimpleNamespace(
        scalar=AsyncMock(side_effect=[st_dup, Decimal('100'), Decimal('0')]),
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [cand1, cand2])),
    )
    orig_rec = FinanceService.reconcile_bank
    FinanceService.reconcile_bank = AsyncMock(return_value=st_dup)
    try:
        asyncio.run(FinanceService.auto_reconcile_bank(db_dup, 2))
        called_req = FinanceService.reconcile_bank.await_args.args[1]
        assert called_req.target_id == 11
    finally:
        FinanceService.reconcile_bank = orig_rec


def test_packaging_scan_rejects_lot_on_lotless_task(monkeypatch: pytest.MonkeyPatch) -> None:
    hu = SimpleNamespace(
        id=1, task_id=2, status=HandlingUnitStatus.OPEN, quantity=Decimal('0'), capacity=Decimal('10'), version=1
    )
    task = SimpleNamespace(
        id=2, specification_id=6, status=PackagingTaskStatus.IN_PROGRESS, material_id=3, lot_id=None,
        planned_quantity=Decimal('10'), packed_quantity=Decimal('0'),
    )
    spec = SimpleNamespace(require_quality_release=False, require_weight_check=False, allow_partial_carton=True)
    lot = SimpleNamespace(id=99, material_id=3, status=LotStatus.ACTIVE, quality_status=QualityStatus.PASS, expiry_date=None)

    monkeypatch.setattr(PackagingService, '_lock_hu_task', AsyncMock(return_value=(hu, task)))
    monkeypatch.setattr(PackagingService, '_spec', AsyncMock(return_value=spec))
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[None, None, None, lot]), flush=AsyncMock(), add=Mock())

    with pytest.raises(errors.ConflictError, match='PACKAGING_LOT_NOT_FROM_REPORT'):
        asyncio.run(PackagingService.scan_item(db, 1, ScanPackagingItem(code='LOT-99', quantity=Decimal('1'), idempotency_key='SCAN:987654321')))


def test_pg_sqlstate_conflict_decorators() -> None:
    from sqlalchemy.exc import IntegrityError, OperationalError
    from backend.plugin.production.service.engineering_service import engineering_conflicts as eco_conflicts
    from backend.plugin.sales.service.hu_shipping_service import transaction_conflicts as hu_conflicts

    class PgExc(Exception):
        def __init__(self, sqlstate: str) -> None:
            self.sqlstate = sqlstate
            self.args = ('pg error',)

    @hu_conflicts
    async def hu_dup():
        raise IntegrityError('SQL', {}, PgExc('23505'))

    @eco_conflicts
    async def eco_dl():
        raise OperationalError('SQL', {}, PgExc('40P01'))

    with pytest.raises(errors.ConflictError, match='HU_PICK_IDEMPOTENCY_CONFLICT'):
        asyncio.run(hu_dup())
    with pytest.raises(errors.ConflictError, match='ECO_CONCURRENT_RETRY'):
        asyncio.run(eco_dl())


def test_auth_logout_calls_revoke_token_without_refresh_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.admin.service import auth_service as auth_mod

    mock_revoke = AsyncMock()
    monkeypatch.setattr(auth_mod, 'get_token', lambda _req: 'tok')
    monkeypatch.setattr(auth_mod, 'jwt_decode', lambda _tok: SimpleNamespace(user_id=7, session_uuid='s-1'))
    monkeypatch.setattr(auth_mod, 'revoke_token', mock_revoke)

    req = SimpleNamespace(cookies={})
    resp = SimpleNamespace(delete_cookie=Mock())
    asyncio.run(auth_mod.AuthService.logout(request=req, response=resp))
    mock_revoke.assert_awaited_once_with(7, 's-1')
