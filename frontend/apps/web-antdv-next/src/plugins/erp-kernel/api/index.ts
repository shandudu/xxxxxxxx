import { requestClient } from '#/api/request';

const base = '/api/v1/erp/kernel';

export type LocationKind =
  | 'CUSTOMER_EXTERNAL'
  | 'LINE_SIDE'
  | 'OFFCUT'
  | 'PRODUCTION_TRANSFORM'
  | 'SCRAP'
  | 'STORAGE'
  | 'SUPPLIER_EXTERNAL'
  | 'WIP_ORDER';

export type IssueMode = 'BACKFLUSH_COMPLETE' | 'BACKFLUSH_OP' | 'DIRECT' | 'OVERHEAD_EXPENSE';
export type ShortagePolicy = 'BACKLOG' | 'STRICT';

export interface KernelOrg {
  id: number;
  company_code: string;
  company_name: string;
  plant_code: string;
  plant_name: string;
  currency: string;
  status: string;
}

export interface KernelPeriod {
  id: number;
  org_id: number;
  period_code: string;
  start_date: string;
  end_date: string;
  status: 'CLOSED' | 'OPEN';
  closed_at: string | null;
  closed_by: number | null;
}

export interface KernelLocation {
  id: number;
  org_id: number;
  code: string;
  name: string;
  location_kind: LocationKind;
  work_order_no: string | null;
  allow_negative: boolean;
  status: string;
}

export interface KernelMovementType {
  id: number;
  code: string;
  name: string;
  reverse_code: string;
  from_kind: string;
  to_kind: string;
  requires_work_order: boolean;
  generates_accounting: boolean;
  is_reversal: boolean;
}

export interface KernelGlAccount {
  id: number;
  org_id: number;
  code: string;
  name: string;
  category: string;
  normal_direction: string;
  parent_code: string | null;
  is_leaf: boolean;
  status: string;
}

export interface KernelBackflushProfile {
  id: number;
  org_id: number;
  product_code: string;
  product_name: string;
  component_code: string;
  component_name: string;
  issue_mode: IssueMode;
  qty_per_unit: number | string;
  valuation_class: string;
  standard_unit_cost: number | string;
  scrap_rate: number | string;
  backflush_on_scrap: boolean;
  shortage_policy: ShortagePolicy;
  line_side_location_id: number | null;
  operation_code: string | null;
  require_lot_binding: boolean;
  status: string;
}

export interface KernelBalance {
  id: number;
  org_id: number;
  location_id: number;
  material_code: string;
  material_name: string;
  lot_no: string;
  quantity: number | string;
  unit_cost: number | string;
  version: number;
  location_code: string;
  location_name: string;
  location_kind: string;
  work_order_no: string | null;
}

export interface KernelLedger {
  id: number;
  doc_no: string;
  org_id: number;
  period_id: number;
  business_date: string;
  movement_type_code: string;
  material_code: string;
  material_name: string;
  valuation_class: string;
  from_location_id: number;
  to_location_id: number;
  quantity: number | string;
  unit_cost: number | string;
  amount: number | string;
  lot_no: string;
  work_order_no: string | null;
  operation_code: string | null;
  reason_code: string | null;
  reversal_of_id: number | null;
  created_time: string;
  from_location_code: string;
  to_location_code: string;
  is_reversed: boolean;
}

export interface KernelJournal {
  id: number;
  voucher_no: string;
  line_no: number;
  org_id: number;
  period_id: number;
  posting_date: string;
  account_id: number;
  account_code: string;
  account_name: string;
  debit_amount: number | string;
  credit_amount: number | string;
  quantity: number | string;
  material_code: string | null;
  work_order_no: string | null;
  source_ledger_id: number | null;
  reversal_of_voucher_no: string | null;
  summary: string;
  created_time: string;
}

export interface KernelBackflushLog {
  id: number;
  org_id: number;
  report_no: string;
  work_order_no: string;
  product_code: string;
  component_code: string;
  line_side_location_id: number;
  required_qty: number | string;
  flushed_qty: number | string;
  shortage_qty: number | string;
  lot_no: string;
  operation_code: string | null;
  stock_ledger_id: number | null;
  status: 'CLEARED' | 'PARTIAL_BACKLOG' | 'POSTED' | 'REVERSED';
  created_time: string;
}

export interface KernelSettlement {
  id: number;
  org_id: number;
  period_id: number;
  work_order_no: string;
  product_code: string;
  wip_location_id: number;
  planned_qty: number | string;
  good_qty: number | string;
  scrap_qty: number | string;
  offcut_recovered_qty: number | string;
  std_material_cost: number | string;
  act_material_cost: number | string;
  offcut_credit_amount: number | string;
  labor_overhead_cost: number | string;
  output_std_cost: number | string;
  usage_variance: number | string;
  price_variance: number | string;
  wip_remaining_qty: number | string;
  settlement_voucher_no: string | null;
  status: string;
  settled_at: string | null;
}

export interface WipSummaryRow {
  work_order_no: string;
  wip_location_id: number;
  wip_location_code: string;
  total_qty: number | string;
  item_count: number;
  open_backlog_count: number;
  can_settle: boolean;
  items: KernelBalance[];
  status: 'OPEN' | 'READY_TO_SETTLE' | 'SETTLED';
}

export interface TrialBalanceRow {
  account_id: number;
  account_code: string;
  account_name: string;
  category: string;
  debit_total: number | string;
  credit_total: number | string;
  net_balance: number | string;
}

export interface TrialBalanceReport {
  org_id: number;
  period_id: number | null;
  total_debit: number | string;
  total_credit: number | string;
  difference: number | string;
  balanced: boolean;
  rows: TrialBalanceRow[];
}

export interface KernelDashboard {
  org_count: number;
  open_period_count: number;
  active_wip_orders: number;
  open_backflush_backlogs: number;
  ledger_count: number;
  journal_line_count: number;
  trial_balance_diff: number | string;
  trial_balanced: boolean;
  settled_order_count: number;
}

export interface PageResult<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
}

export const getKernelDashboardApi = (org_id?: number) =>
  requestClient.get<KernelDashboard>(`${base}/dashboard`, { params: { org_id } });

export const bootstrapKernelDemoApi = (data: { seed_initial_stock: boolean }) =>
  requestClient.post(`${base}/bootstrap-demo`, data);

export const getKernelOrgsApi = () => requestClient.get<KernelOrg[]>(`${base}/orgs`);

export const getKernelPeriodsApi = (org_id?: number) =>
  requestClient.get<KernelPeriod[]>(`${base}/periods`, { params: { org_id } });

export const closeKernelPeriodApi = (periodId: number, carry_forward_pnl = true) =>
  requestClient.post<KernelPeriod>(`${base}/periods/${periodId}/close`, { carry_forward_pnl });

export const getKernelLocationsApi = (org_id?: number) =>
  requestClient.get<KernelLocation[]>(`${base}/locations`, { params: { org_id } });

export const ensureKernelWipLocationApi = (org_id: number, work_order_no: string) =>
  requestClient.post<KernelLocation>(`${base}/wip-locations/ensure`, undefined, {
    params: { org_id, work_order_no },
  });

export const getKernelMovementTypesApi = () =>
  requestClient.get<KernelMovementType[]>(`${base}/movement-types`);

export const getKernelAccountsApi = (org_id?: number) =>
  requestClient.get<KernelGlAccount[]>(`${base}/accounts`, { params: { org_id } });

export const getKernelBackflushProfilesApi = (org_id?: number) =>
  requestClient.get<KernelBackflushProfile[]>(`${base}/backflush-profiles`, { params: { org_id } });

export const getKernelBalancesApi = (org_id?: number) =>
  requestClient.get<KernelBalance[]>(`${base}/balances`, { params: { org_id } });

export const getKernelWipSummaryApi = (org_id?: number) =>
  requestClient.get<WipSummaryRow[]>(`${base}/wip-summary`, { params: { org_id } });

export const getKernelLedgerApi = (params: { org_id?: number; page: number; size: number; work_order_no?: string }) =>
  requestClient.get<PageResult<KernelLedger>>(`${base}/ledger`, { params });

export const postKernelMovementApi = (data: Record<string, unknown>) =>
  requestClient.post<KernelLedger>(`${base}/movements`, data);

export const reverseKernelMovementApi = (
  ledgerId: number,
  data: { business_date: string; idempotency_key: string; reason_code: string },
) => requestClient.post<KernelLedger>(`${base}/ledger/${ledgerId}/reverse`, data);

export const reportKernelBackflushApi = (data: Record<string, unknown>) =>
  requestClient.post(`${base}/backflush/report`, data);

export const getKernelBackflushLogsApi = (org_id?: number) =>
  requestClient.get<KernelBackflushLog[]>(`${base}/backflush/logs`, { params: { org_id } });

export const clearKernelBacklogApi = (
  backlogId: number,
  data: { business_date: string; idempotency_key: string; lot_no?: string },
) => requestClient.post<KernelBackflushLog>(`${base}/backflush/backlogs/${backlogId}/clear`, data);

export const recoverKernelOffcutApi = (data: Record<string, unknown>) =>
  requestClient.post<KernelLedger>(`${base}/offcuts/recover`, data);

export const getKernelSettlementsApi = (org_id?: number) =>
  requestClient.get<KernelSettlement[]>(`${base}/settlements`, { params: { org_id } });

export const settleKernelWorkOrderApi = (data: Record<string, unknown>) =>
  requestClient.post<KernelSettlement>(`${base}/settlements`, data);

export const getKernelJournalApi = (params: {
  org_id?: number;
  page: number;
  period_id?: number;
  size: number;
  work_order_no?: string;
}) => requestClient.get<PageResult<KernelJournal>>(`${base}/journal`, { params });

export const getKernelTrialBalanceApi = (org_id: number, period_id?: number) =>
  requestClient.get<TrialBalanceReport>(`${base}/trial-balance`, { params: { org_id, period_id } });

// ---------------- Phase 2: Reconciliation, 3-Way Match, Stock Interim, Multi-to-Multi Allocation ----------------

export interface ReconLine {
  id: number;
  statement_id: number;
  line_type: string;
  material_code: string;
  material_name: string;
  quantity: number | string;
  unit_price: number | string;
  amount: number | string;
  ledger_id: number | null;
  remark: string | null;
}

export interface ReconStatement {
  id: number;
  statement_no: string;
  org_id: number;
  period_id: number;
  party_type: 'CUSTOMER' | 'SUPPLIER';
  party_code: string;
  party_name: string;
  period_start: string;
  period_end: string;
  subtotal_amount: number | string;
  adjustment_amount: number | string;
  total_amount: number | string;
  status: 'CANCELLED' | 'CONFIRMED' | 'DRAFT' | 'INVOICED';
  confirmed_at: string | null;
  remark: string | null;
  lines: ReconLine[];
}

export interface PartnerInvoiceLine {
  id: number;
  line_no: number;
  material_code: string;
  material_name: string;
  quantity: number | string;
  reference_unit_price: number | string;
  invoice_unit_price: number | string;
  net_amount: number | string;
  tax_amount: number | string;
  source_ledger_id: number | null;
  price_variance: number | string;
  qty_variance: number | string;
}

export interface PartnerInvoice {
  id: number;
  invoice_no: string;
  direction: 'AP' | 'AR';
  party_code: string;
  party_name: string;
  invoice_date: string;
  due_date: string;
  net_amount: number | string;
  tax_rate: number | string;
  tax_amount: number | string;
  gross_amount: number | string;
  settled_amount: number | string;
  remaining_amount: number | string;
  three_way_status: string;
  price_variance_amount: number | string;
  voucher_no: string | null;
  statement_id: number | null;
  status: string;
  lines: PartnerInvoiceLine[];
}

export interface PaymentSettlement {
  id: number;
  payment_no: string;
  direction: 'AP_PAYMENT' | 'AR_RECEIPT';
  party_code: string;
  party_name: string;
  payment_date: string;
  amount: number | string;
  allocated_amount: number | string;
  unallocated_amount: number | string;
  bank_ref: string | null;
  voucher_no: string | null;
  status: string;
}

export interface SettlementAllocation {
  id: number;
  payment_id: number;
  invoice_id: number;
  allocated_amount: number | string;
  status: string;
  allocated_at: string | null;
}

export interface StockInterimRow {
  ledger_id: number;
  doc_no: string;
  business_date: string;
  material_code: string;
  material_name: string;
  receipt_qty: number | string;
  invoiced_qty: number | string;
  open_qty: number | string;
  unit_cost: number | string;
  open_provisional_amount: number | string;
}

export interface StockInterimReport {
  org_id: number;
  total_open_amount: number | string;
  items: StockInterimRow[];
}

export interface AgingBucketRow {
  party_code: string;
  party_name: string;
  not_due: number | string;
  days_1_30: number | string;
  days_31_60: number | string;
  days_61_90: number | string;
  over_90: number | string;
  total_remaining: number | string;
}

export interface AgingReport {
  org_id: number;
  direction: string;
  as_of_date: string;
  total_remaining: number | string;
  rows: AgingBucketRow[];
}

export const getReconStatementsApi = (org_id?: number) =>
  requestClient.get<ReconStatement[]>(`${base}/recon/statements`, { params: { org_id } });

export const generateReconStatementApi = (data: Record<string, unknown>) =>
  requestClient.post<ReconStatement>(`${base}/recon/statements/generate`, data);

export const confirmReconStatementApi = (id: number) =>
  requestClient.post<ReconStatement>(`${base}/recon/statements/${id}/confirm`);

export const cancelReconStatementApi = (id: number) =>
  requestClient.post<ReconStatement>(`${base}/recon/statements/${id}/cancel`);

export const getReconInvoicesApi = (org_id?: number) =>
  requestClient.get<PartnerInvoice[]>(`${base}/recon/invoices`, { params: { org_id } });

export const createReconInvoiceApi = (data: Record<string, unknown>) =>
  requestClient.post<PartnerInvoice>(`${base}/recon/invoices`, data);

export const getReconPaymentsApi = (org_id?: number) =>
  requestClient.get<PaymentSettlement[]>(`${base}/recon/payments`, { params: { org_id } });

export const recordReconPaymentApi = (data: Record<string, unknown>) =>
  requestClient.post<PaymentSettlement>(`${base}/recon/payments`, data);

export const allocateReconPaymentApi = (data: Record<string, unknown>) =>
  requestClient.post<SettlementAllocation>(`${base}/recon/allocations`, data);

export const getStockInterimApi = (org_id: number) =>
  requestClient.get<StockInterimReport>(`${base}/recon/stock-interim`, { params: { org_id } });

export const getAgingReportApi = (org_id: number, direction: 'AP' | 'AR') =>
  requestClient.get<AgingReport>(`${base}/recon/aging`, { params: { org_id, direction } });

export interface BridgeSyncResult {
  source_type: string;
  source_id: number;
  source_no: string;
  created_count: number;
  reused_count: number;
  ledger_ids: number[];
  backflush_backlog_count: number;
  message: string;
}

export const bridgePurchaseReceiptApi = (data: {
  business_date?: string;
  default_unit_cost?: number;
  org_id: number;
  receipt_id: number;
  target_location_code?: string;
}) => requestClient.post<BridgeSyncResult>(`${base}/bridge/purchase-receipts`, data);

export const bridgeSalesShipmentApi = (data: {
  business_date?: string;
  default_unit_cost?: number;
  org_id: number;
  shipment_id: number;
  source_location_code?: string;
}) => requestClient.post<BridgeSyncResult>(`${base}/bridge/sales-shipments`, data);

export const bridgeProductionReportApi = (data: {
  business_date?: string;
  default_raw_unit_cost?: number;
  fg_location_code?: string;
  fg_unit_cost?: number;
  include_material_issues?: boolean;
  org_id: number;
  report_id: number;
  source_location_code?: string;
}) => requestClient.post<BridgeSyncResult>(`${base}/bridge/production-reports`, data);

export const bridgeOpeningBalancesApi = (data: {
  default_unit_cost?: number;
  org_id: number;
}) => requestClient.post<BridgeSyncResult>(`${base}/bridge/sync-opening-balances`, data);

// ---------------- Phase 4: Financial Reports, WO Variance & Close Pre-Check ----------------

export interface FinancialStatementLine {
  account_id: number;
  account_code: string;
  account_name: string;
  category: string;
  amount: number | string;
}

export interface IncomeStatementReport {
  org_id: number;
  period_id: number | null;
  period_code: string | null;
  revenue: number | string;
  cost_of_goods_sold: number | string;
  production_variance: number | string;
  purchase_price_variance: number | string;
  gross_profit: number | string;
  gross_margin_pct: number | string;
  net_profit: number | string;
  lines: FinancialStatementLine[];
}

export interface BalanceSheetReport {
  org_id: number;
  period_id: number | null;
  as_of_date: string | null;
  assets: FinancialStatementLine[];
  liabilities: FinancialStatementLine[];
  equity: FinancialStatementLine[];
  total_assets: number | string;
  total_liabilities: number | string;
  posted_equity: number | string;
  unclosed_net_profit: number | string;
  total_equity: number | string;
  total_liabilities_and_equity: number | string;
  difference: number | string;
  balanced: boolean;
}

export interface WorkOrderVarianceRow {
  settlement_id: number;
  period_id: number;
  work_order_no: string;
  product_code: string;
  planned_qty: number | string;
  good_qty: number | string;
  scrap_qty: number | string;
  yield_pct: number | string;
  std_material_cost: number | string;
  act_material_cost: number | string;
  offcut_credit_amount: number | string;
  labor_overhead_cost: number | string;
  actual_net_cost: number | string;
  output_std_cost: number | string;
  usage_variance: number | string;
  price_variance: number | string;
  total_variance: number | string;
  variance_rate_pct: number | string;
  settlement_voucher_no: string | null;
  settled_at: string | null;
}

export interface WorkOrderVarianceReport {
  org_id: number;
  period_id: number | null;
  settled_count: number;
  total_output_std_cost: number | string;
  total_actual_net_cost: number | string;
  total_usage_variance: number | string;
  total_price_variance: number | string;
  total_variance: number | string;
  rows: WorkOrderVarianceRow[];
}

export interface PeriodCloseCheckItem {
  code: string;
  name: string;
  severity: 'BLOCKING' | 'INFO' | 'WARNING';
  passed: boolean;
  detail: string;
}

export interface PeriodCloseCheckReport {
  org_id: number;
  period_id: number;
  period_code: string;
  status: string;
  can_close: boolean;
  blocking_count: number;
  warning_count: number;
  wip_open_order_count: number;
  wip_book_value: number | string;
  inventory_subledger_value: number | string;
  inventory_gl_value: number | string;
  items: PeriodCloseCheckItem[];
}

export const getIncomeStatementApi = (org_id: number, period_id?: number) =>
  requestClient.get<IncomeStatementReport>(`${base}/reports/income-statement`, { params: { org_id, period_id } });

export const getBalanceSheetApi = (org_id: number, period_id?: number) =>
  requestClient.get<BalanceSheetReport>(`${base}/reports/balance-sheet`, { params: { org_id, period_id } });

export const getWorkOrderVarianceApi = (org_id: number, period_id?: number) =>
  requestClient.get<WorkOrderVarianceReport>(`${base}/reports/work-order-variance`, { params: { org_id, period_id } });

export const getPeriodCloseCheckApi = (periodId: number) =>
  requestClient.get<PeriodCloseCheckReport>(`${base}/periods/${periodId}/close-check`);
