from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.erp_kernel.schema.bridge import (
    BridgeOpeningBalanceRequest,
    BridgeProductionReportRequest,
    BridgeReceiptRequest,
    BridgeShipmentRequest,
    BridgeSyncResult,
)
from backend.plugin.erp_kernel.schema.erp_kernel import (
    BalanceSheetReport,
    BootstrapDemoResult,
    BootstrapDiscreteDemoRequest,
    ClearBacklogRequest,
    ClosePeriodRequest,
    CreateBackflushProfileRequest,
    CreatePeriodRequest,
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
    KernelWorkOrderSettlementDetail,
    PeriodCloseCheckReport,
    PostMovementRequest,
    RecoverOffcutRequest,
    ReportBackflushRequest,
    ReportBackflushResult,
    ReverseMovementRequest,
    SettleWorkOrderRequest,
    TrialBalanceReport,
    WipSummaryRow,
    WorkOrderVarianceReport,
)
from backend.plugin.erp_kernel.schema.reconciliation import (
    AgingReport,
    AllocatePaymentRequest,
    CreateInvoiceRequest,
    GenerateStatementRequest,
    PartnerInvoiceDetail,
    PaymentSettlementDetail,
    ReconStatementDetail,
    RecordPaymentRequest,
    SettlementAllocationDetail,
    StockInterimReport,
)
from backend.plugin.erp_kernel.service import erp_kernel_service as service
from backend.plugin.erp_kernel.service import kernel_auto_sync
from backend.plugin.erp_kernel.service import kernel_bridge_service as bridge_service
from backend.plugin.erp_kernel.service import kernel_recon_service as recon_service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'erp:kernel:{action}')), DependsRBAC]


@router.get('/dashboard', dependencies=_perm('view'))
async def dashboard(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[KernelDashboard]:
    return response_base.success(data=await service.dashboard(db, org_id))


@router.post('/bootstrap-demo', dependencies=_perm('manage'))
async def bootstrap_demo(
    db: CurrentSessionTransaction, obj: BootstrapDiscreteDemoRequest
) -> ResponseSchemaModel[BootstrapDemoResult]:
    return response_base.success(data=await service.bootstrap_discrete_demo(db, obj))


@router.get('/orgs', dependencies=_perm('view'))
async def list_orgs(db: CurrentSession) -> ResponseSchemaModel[list[KernelOrgDetail]]:
    return response_base.success(data=await service.list_orgs(db))


@router.get('/periods', dependencies=_perm('view'))
async def list_periods(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[KernelPeriodDetail]]:
    return response_base.success(data=await service.list_periods(db, org_id))


@router.post('/periods', dependencies=_perm('manage'))
async def create_period(
    db: CurrentSessionTransaction, obj: CreatePeriodRequest
) -> ResponseSchemaModel[KernelPeriodDetail]:
    return response_base.success(data=await service.create_period(db, obj))


@router.get('/periods/{period_id}/close-check', dependencies=_perm('view'))
async def period_close_check(
    db: CurrentSession, period_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[PeriodCloseCheckReport]:
    return response_base.success(data=await service.period_close_check(db, period_id))


@router.post('/periods/{period_id}/close', dependencies=_perm('close'))
async def close_period(
    db: CurrentSessionTransaction,
    period_id: Annotated[int, Path(ge=1)],
    obj: ClosePeriodRequest | None = None,
) -> ResponseSchemaModel[KernelPeriodDetail]:
    carry_forward = obj.carry_forward_pnl if obj is not None else True
    return response_base.success(data=await service.close_period(db, period_id, carry_forward_pnl=carry_forward))


@router.get('/locations', dependencies=_perm('view'))
async def list_locations(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[KernelLocationDetail]]:
    return response_base.success(data=await service.list_locations(db, org_id))


@router.post('/wip-locations/ensure', dependencies=_perm('post'))
async def ensure_wip_location(
    db: CurrentSessionTransaction,
    org_id: Annotated[int, Query(ge=1)],
    work_order_no: Annotated[str, Query(min_length=1, max_length=100)],
) -> ResponseSchemaModel[KernelLocationDetail]:
    loc = await service.ensure_wip_location(db, org_id, work_order_no)
    return response_base.success(data=KernelLocationDetail.model_validate(loc))


@router.get('/movement-types', dependencies=_perm('view'))
async def list_movement_types(db: CurrentSession) -> ResponseSchemaModel[list[KernelMovementTypeDetail]]:
    return response_base.success(data=await service.list_movement_types(db))


@router.get('/accounts', dependencies=_perm('view'))
async def list_accounts(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[KernelGlAccountDetail]]:
    return response_base.success(data=await service.list_accounts(db, org_id))


@router.get('/account-rules', dependencies=_perm('view'))
async def list_account_rules(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[KernelAccountRuleDetail]]:
    return response_base.success(data=await service.list_account_rules(db, org_id))


@router.get('/backflush-profiles', dependencies=_perm('view'))
async def list_backflush_profiles(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    product_code: Annotated[str | None, Query(max_length=80)] = None,
) -> ResponseSchemaModel[list[KernelBackflushProfileDetail]]:
    return response_base.success(data=await service.list_backflush_profiles(db, org_id, product_code))


@router.put('/backflush-profiles', dependencies=_perm('manage'))
async def upsert_backflush_profile(
    db: CurrentSessionTransaction, obj: CreateBackflushProfileRequest
) -> ResponseSchemaModel[KernelBackflushProfileDetail]:
    return response_base.success(data=await service.upsert_backflush_profile(db, obj))


@router.get('/balances', dependencies=_perm('view'))
async def list_balances(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    location_kind: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[KernelStockWipBalanceDetail]]:
    return response_base.success(data=await service.list_balances(db, org_id, location_kind))


@router.get('/wip-summary', dependencies=_perm('view'))
async def list_wip_summary(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[WipSummaryRow]]:
    return response_base.success(data=await service.list_wip_summary(db, org_id))


@router.get('/ledger', dependencies=_perm('view'))
async def list_ledger(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    work_order_no: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ResponseSchemaModel[KernelLedgerPage]:
    return response_base.success(data=await service.list_ledger(db, org_id, work_order_no, page, size))


@router.post('/movements', dependencies=_perm('post'))
async def post_movement(
    db: CurrentSessionTransaction, obj: PostMovementRequest
) -> ResponseSchemaModel[KernelStockWipLedgerDetail]:
    return response_base.success(data=await service.post_movement(db, obj))


@router.post('/ledger/{ledger_id}/reverse', dependencies=_perm('post'))
async def reverse_movement(
    db: CurrentSessionTransaction,
    ledger_id: Annotated[int, Path(ge=1)],
    obj: ReverseMovementRequest,
) -> ResponseSchemaModel[KernelStockWipLedgerDetail]:
    return response_base.success(data=await service.reverse_movement(db, ledger_id, obj))


@router.post('/backflush/report', dependencies=_perm('post'))
async def report_and_backflush(
    db: CurrentSessionTransaction, obj: ReportBackflushRequest
) -> ResponseSchemaModel[ReportBackflushResult]:
    return response_base.success(data=await service.report_and_backflush(db, obj))


@router.get('/backflush/logs', dependencies=_perm('view'))
async def list_backflush_logs(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[KernelBackflushLogDetail]]:
    return response_base.success(data=await service.list_backflush_logs(db, org_id, status))


@router.post('/backflush/backlogs/{backlog_id}/clear', dependencies=_perm('post'))
async def clear_backflush_backlog(
    db: CurrentSessionTransaction,
    backlog_id: Annotated[int, Path(ge=1)],
    obj: ClearBacklogRequest,
) -> ResponseSchemaModel[KernelBackflushLogDetail]:
    return response_base.success(data=await service.clear_backflush_backlog(db, backlog_id, obj))


@router.post('/offcuts/recover', dependencies=_perm('post'))
async def recover_offcut(
    db: CurrentSessionTransaction, obj: RecoverOffcutRequest
) -> ResponseSchemaModel[KernelStockWipLedgerDetail]:
    return response_base.success(data=await service.recover_offcut(db, obj))


@router.post('/wip/consume', dependencies=_perm('post'))
async def consume_wip(
    db: CurrentSessionTransaction, obj: PostMovementRequest
) -> ResponseSchemaModel[KernelStockWipLedgerDetail]:
    return response_base.success(data=await service.consume_wip_for_completion(db, obj))


@router.get('/settlements', dependencies=_perm('view'))
async def list_settlements(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[KernelWorkOrderSettlementDetail]]:
    return response_base.success(data=await service.list_settlements(db, org_id))


@router.post('/settlements', dependencies=_perm('settle'))
async def settle_work_order(
    db: CurrentSessionTransaction, obj: SettleWorkOrderRequest
) -> ResponseSchemaModel[KernelWorkOrderSettlementDetail]:
    return response_base.success(data=await service.settle_work_order(db, obj))


@router.get('/journal', dependencies=_perm('view'))
async def list_journal(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    period_id: Annotated[int | None, Query(ge=1)] = None,
    work_order_no: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ResponseSchemaModel[KernelJournalPage]:
    return response_base.success(data=await service.list_journal(db, org_id, period_id, work_order_no, page, size))


@router.get('/trial-balance', dependencies=_perm('view'))
async def trial_balance(
    db: CurrentSession,
    org_id: Annotated[int, Query(ge=1)],
    period_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[TrialBalanceReport]:
    return response_base.success(data=await service.trial_balance(db, org_id, period_id))


@router.get('/reports/income-statement', dependencies=_perm('view'))
async def income_statement(
    db: CurrentSession,
    org_id: Annotated[int, Query(ge=1)],
    period_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[IncomeStatementReport]:
    return response_base.success(data=await service.income_statement(db, org_id, period_id))


@router.get('/reports/balance-sheet', dependencies=_perm('view'))
async def balance_sheet(
    db: CurrentSession,
    org_id: Annotated[int, Query(ge=1)],
    period_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[BalanceSheetReport]:
    return response_base.success(data=await service.balance_sheet(db, org_id, period_id))


@router.get('/reports/work-order-variance', dependencies=_perm('view'))
async def work_order_variance_report(
    db: CurrentSession,
    org_id: Annotated[int, Query(ge=1)],
    period_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[WorkOrderVarianceReport]:
    return response_base.success(data=await service.work_order_variance_report(db, org_id, period_id))


# ---------------- Phase 2: Statements, 3-Way Match, Stock Interim, Multi-to-Multi Allocation ----------------


@router.get('/recon/statements', dependencies=_perm('view'))
async def list_statements(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    party_type: Annotated[str | None, Query(max_length=20)] = None,
) -> ResponseSchemaModel[list[ReconStatementDetail]]:
    return response_base.success(data=await recon_service.list_statements(db, org_id, party_type))


@router.post('/recon/statements/generate', dependencies=_perm('post'))
async def generate_statement(
    db: CurrentSessionTransaction, obj: GenerateStatementRequest
) -> ResponseSchemaModel[ReconStatementDetail]:
    return response_base.success(data=await recon_service.generate_statement(db, obj))


@router.post('/recon/statements/{statement_id}/confirm', dependencies=_perm('settle'))
async def confirm_statement(
    db: CurrentSessionTransaction, statement_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[ReconStatementDetail]:
    return response_base.success(data=await recon_service.confirm_statement(db, statement_id))


@router.post('/recon/statements/{statement_id}/cancel', dependencies=_perm('post'))
async def cancel_statement(
    db: CurrentSessionTransaction, statement_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[ReconStatementDetail]:
    return response_base.success(data=await recon_service.cancel_statement(db, statement_id))


@router.get('/recon/invoices', dependencies=_perm('view'))
async def list_invoices(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    direction: Annotated[str | None, Query(max_length=10)] = None,
) -> ResponseSchemaModel[list[PartnerInvoiceDetail]]:
    return response_base.success(data=await recon_service.list_invoices(db, org_id, direction))


@router.post('/recon/invoices', dependencies=_perm('post'))
async def create_invoice(
    db: CurrentSessionTransaction, obj: CreateInvoiceRequest
) -> ResponseSchemaModel[PartnerInvoiceDetail]:
    return response_base.success(data=await recon_service.create_invoice(db, obj))


@router.get('/recon/payments', dependencies=_perm('view'))
async def list_payments(
    db: CurrentSession,
    org_id: Annotated[int | None, Query(ge=1)] = None,
    direction: Annotated[str | None, Query(max_length=20)] = None,
) -> ResponseSchemaModel[list[PaymentSettlementDetail]]:
    return response_base.success(data=await recon_service.list_payments(db, org_id, direction))


@router.post('/recon/payments', dependencies=_perm('post'))
async def record_payment(
    db: CurrentSessionTransaction, obj: RecordPaymentRequest
) -> ResponseSchemaModel[PaymentSettlementDetail]:
    return response_base.success(data=await recon_service.record_payment(db, obj))


@router.get('/recon/allocations', dependencies=_perm('view'))
async def list_allocations(
    db: CurrentSession, org_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[SettlementAllocationDetail]]:
    return response_base.success(data=await recon_service.list_allocations(db, org_id))


@router.post('/recon/allocations', dependencies=_perm('settle'))
async def allocate_payment(
    db: CurrentSessionTransaction, obj: AllocatePaymentRequest
) -> ResponseSchemaModel[SettlementAllocationDetail]:
    return response_base.success(data=await recon_service.allocate_payment(db, obj))


@router.get('/recon/aging', dependencies=_perm('view'))
async def aging_report(
    db: CurrentSession,
    org_id: Annotated[int, Query(ge=1)],
    direction: Annotated[str, Query(max_length=10)] = 'AR',
    as_of_date: date | None = None,
) -> ResponseSchemaModel[AgingReport]:
    return response_base.success(data=await recon_service.aging_report(db, org_id, direction, as_of_date))


@router.get('/recon/stock-interim', dependencies=_perm('view'))
async def stock_interim_report(
    db: CurrentSession, org_id: Annotated[int, Query(ge=1)]
) -> ResponseSchemaModel[StockInterimReport]:
    return response_base.success(data=await recon_service.stock_interim_report(db, org_id))


# ---------------- Bridge: Legacy ERP/MES -> Unified Kernel ----------------


@router.post('/bridge/purchase-receipts', dependencies=_perm('post'))
async def bridge_purchase_receipt(
    db: CurrentSessionTransaction, obj: BridgeReceiptRequest
) -> ResponseSchemaModel[BridgeSyncResult]:
    return response_base.success(data=await bridge_service.sync_purchase_receipt(db, obj))


@router.post('/bridge/sales-shipments', dependencies=_perm('post'))
async def bridge_sales_shipment(
    db: CurrentSessionTransaction, obj: BridgeShipmentRequest
) -> ResponseSchemaModel[BridgeSyncResult]:
    return response_base.success(data=await bridge_service.sync_sales_shipment(db, obj))


@router.post('/bridge/production-reports', dependencies=_perm('post'))
async def bridge_production_report(
    db: CurrentSessionTransaction, obj: BridgeProductionReportRequest
) -> ResponseSchemaModel[BridgeSyncResult]:
    return response_base.success(data=await bridge_service.sync_production_report(db, obj))


@router.post('/bridge/sync-opening-balances', dependencies=_perm('manage'))
async def bridge_opening_balances(
    db: CurrentSessionTransaction, obj: BridgeOpeningBalanceRequest
) -> ResponseSchemaModel[BridgeSyncResult]:
    return response_base.success(
        data=await kernel_auto_sync.sync_opening_balances(db, obj.org_id, obj.default_unit_cost)
    )
