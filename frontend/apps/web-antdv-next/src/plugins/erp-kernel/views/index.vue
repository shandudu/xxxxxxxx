<script lang="ts" setup>
import type {
  AgingReport,
  BalanceSheetReport,
  IncomeStatementReport,
  KernelBackflushLog,
  KernelBackflushProfile,
  KernelBalance,
  KernelDashboard,
  KernelJournal,
  KernelLedger,
  KernelLocation,
  KernelMovementType,
  KernelOrg,
  KernelPeriod,
  KernelSettlement,
  PageResult,
  PartnerInvoice,
  PaymentSettlement,
  PeriodCloseCheckReport,
  ReconStatement,
  StockInterimReport,
  TrialBalanceReport,
  WipSummaryRow,
  WorkOrderVarianceReport,
} from '../api';

import { computed, onMounted, reactive, ref } from 'vue';

import { Page } from '@vben/common-ui';
import { message, Modal } from 'antdv-next';

import { $t } from '#/locales';
import { generateUuid } from '#/utils/uuid';

import {
  allocateReconPaymentApi,
  bootstrapKernelDemoApi,
  bridgeOpeningBalancesApi,
  bridgeProductionReportApi,
  bridgePurchaseReceiptApi,
  bridgeSalesShipmentApi,
  cancelReconStatementApi,
  clearKernelBacklogApi,
  closeKernelPeriodApi,
  confirmReconStatementApi,
  createReconInvoiceApi,
  ensureKernelWipLocationApi,
  generateReconStatementApi,
  getAgingReportApi,
  getBalanceSheetApi,
  getIncomeStatementApi,
  getKernelBackflushLogsApi,
  getKernelBackflushProfilesApi,
  getKernelBalancesApi,
  getKernelDashboardApi,
  getKernelJournalApi,
  getKernelLedgerApi,
  getKernelLocationsApi,
  getKernelMovementTypesApi,
  getKernelOrgsApi,
  getKernelPeriodsApi,
  getKernelSettlementsApi,
  getKernelTrialBalanceApi,
  getKernelWipSummaryApi,
  getPeriodCloseCheckApi,
  getReconInvoicesApi,
  getReconPaymentsApi,
  getReconStatementsApi,
  getStockInterimApi,
  getWorkOrderVarianceApi,
  postKernelMovementApi,
  recordReconPaymentApi,
  recoverKernelOffcutApi,
  reportKernelBackflushApi,
  reverseKernelMovementApi,
  settleKernelWorkOrderApi,
} from '../api';

const generateKey = (prefix: string) => generateUuid(prefix);

const todayStr = () => new Date().toISOString().slice(0, 10);

const activeTab = ref('overview');
const loading = ref(false);
const busy = ref(false);

const orgs = ref<KernelOrg[]>([]);
const selectedOrgId = ref<number>();
const dashboard = ref<KernelDashboard>();
const periods = ref<KernelPeriod[]>([]);
const locations = ref<KernelLocation[]>([]);
const movementTypes = ref<KernelMovementType[]>([]);
const profiles = ref<KernelBackflushProfile[]>([]);
const balances = ref<KernelBalance[]>([]);
const wipSummary = ref<WipSummaryRow[]>([]);
const backflushLogs = ref<KernelBackflushLog[]>([]);
const settlements = ref<KernelSettlement[]>([]);
const ledgerPage = ref<PageResult<KernelLedger>>({ items: [], total: 0, page: 1, size: 20 });
const journalPage = ref<PageResult<KernelJournal>>({ items: [], total: 0, page: 1, size: 20 });
const trialBalance = ref<TrialBalanceReport>();

// Phase 2: Reconciliation state
const statements = ref<ReconStatement[]>([]);
const invoices = ref<PartnerInvoice[]>([]);
const payments = ref<PaymentSettlement[]>([]);
const stockInterim = ref<StockInterimReport>();
const apAging = ref<AgingReport>();
const arAging = ref<AgingReport>();

// Phase 4: Financial statements, WO variance & month-end close checklist
const selectedReportPeriodId = ref<number>();
const incomeStatement = ref<IncomeStatementReport>();
const balanceSheet = ref<BalanceSheetReport>();
const woVariance = ref<WorkOrderVarianceReport>();
const closeCheck = ref<PeriodCloseCheckReport>();

const stmtForm = reactive({
  party_type: 'SUPPLIER' as 'CUSTOMER' | 'SUPPLIER',
  party_code: 'SUP-001',
  party_name: '华东硅钢铝业',
  period_start: `${new Date().toISOString().slice(0, 7)}-01`,
  period_end: todayStr(),
  remark: '',
});

const invForm = reactive({
  direction: 'AP' as 'AP' | 'AR',
  party_code: 'SUP-001',
  party_name: '华东硅钢铝业',
  invoice_date: todayStr(),
  due_date: todayStr(),
  tax_rate: 0.13,
  statement_id: undefined as number | undefined,
  material_code: 'RM-ALU-COIL',
  material_name: '铝卷主材(kg)',
  quantity: 100,
  invoice_unit_price: 22.5,
  source_ledger_id: undefined as number | undefined,
});

const payForm = reactive({
  direction: 'AP_PAYMENT' as 'AP_PAYMENT' | 'AR_RECEIPT',
  party_code: 'SUP-001',
  party_name: '华东硅钢铝业',
  payment_date: todayStr(),
  amount: 1000,
  bank_ref: '',
});

const allocForm = reactive({
  payment_id: undefined as number | undefined,
  invoice_id: undefined as number | undefined,
  allocated_amount: 1000,
});

const moveForm = reactive({
  business_date: todayStr(),
  movement_type_code: '311',
  material_code: 'CMP-SEAL-RING',
  material_name: '密封圈',
  valuation_class: 'RAW',
  from_location_id: undefined as number | undefined,
  to_location_id: undefined as number | undefined,
  quantity: 200,
  unit_cost: undefined as number | undefined,
  lot_no: '',
  work_order_no: '',
  partner_code: '',
  reason_code: '',
});

const bfForm = reactive({
  business_date: todayStr(),
  report_no: 'RPT-TC-001',
  work_order_no: 'WO-TC-001',
  product_code: 'FG-TOPCOVER',
  product_name: '电池顶盖',
  good_qty: 100,
  scrap_qty: 2,
  operation_code: '',
  valve_lot_no: 'LOT-VALVE-01',
  post_finished_receipt: true,
});

const offcutForm = reactive({
  business_date: todayStr(),
  work_order_no: 'WO-TC-001',
  material_code: 'RM-ALU-COIL',
  material_name: '铝材冲压边角料(kg)',
  offcut_location_id: undefined as number | undefined,
  quantity: 3,
  unit_cost: 12,
  lot_no: 'LOT-ALU-2026A',
});

const settleForm = reactive({
  business_date: todayStr(),
  work_order_no: 'WO-TC-001',
  product_code: 'FG-TOPCOVER',
  planned_qty: 100,
  good_qty: 100,
  scrap_qty: 2,
  labor_overhead_cost: 350,
  price_variance: 0,
});

const locationOptions = computed(() =>
  locations.value.map((loc) => ({
    value: loc.id,
    label: `${loc.code} · ${loc.name} (${loc.location_kind})`,
  })),
);

const offcutLocationOptions = computed(() =>
  locations.value
    .filter((loc) => loc.location_kind === 'OFFCUT')
    .map((loc) => ({ value: loc.id, label: `${loc.code} · ${loc.name}` })),
);

const movementTypeOptions = computed(() =>
  movementTypes.value.map((mt) => ({
    value: mt.code,
    label: `${mt.code} · ${mt.name}`,
  })),
);

const issueModeTag = (mode: string) => {
  if (mode === 'DIRECT') return 'blue';
  if (mode === 'BACKFLUSH_OP') return 'orange';
  if (mode === 'BACKFLUSH_COMPLETE') return 'green';
  return 'default';
};

async function loadAll() {
  loading.value = true;
  try {
    const orgsRes = await Promise.allSettled([getKernelOrgsApi(), getKernelMovementTypesApi()]);
    if (orgsRes[0].status === 'fulfilled') {
      orgs.value = orgsRes[0].value;
      if (!selectedOrgId.value && orgs.value.length > 0) {
        selectedOrgId.value = orgs.value[0]!.id;
      }
    }
    if (orgsRes[1].status === 'fulfilled') {
      movementTypes.value = orgsRes[1].value;
    }

    const oid = selectedOrgId.value;
    const results = await Promise.allSettled([
      getKernelDashboardApi(oid),
      getKernelPeriodsApi(oid),
      getKernelLocationsApi(oid),
      getKernelBackflushProfilesApi(oid),
      getKernelBalancesApi(oid),
      getKernelWipSummaryApi(oid),
      getKernelBackflushLogsApi(oid),
      getKernelSettlementsApi(oid),
      getKernelLedgerApi({ org_id: oid, page: ledgerPage.value.page, size: ledgerPage.value.size }),
      getKernelJournalApi({ org_id: oid, page: journalPage.value.page, size: journalPage.value.size }),
      oid ? getKernelTrialBalanceApi(oid) : Promise.resolve(undefined),
      getReconStatementsApi(oid),
      getReconInvoicesApi(oid),
      getReconPaymentsApi(oid),
      oid ? getStockInterimApi(oid) : Promise.resolve(undefined),
      oid ? getAgingReportApi(oid, 'AP') : Promise.resolve(undefined),
      oid ? getAgingReportApi(oid, 'AR') : Promise.resolve(undefined),
      oid ? getIncomeStatementApi(oid, selectedReportPeriodId.value) : Promise.resolve(undefined),
      oid ? getBalanceSheetApi(oid, selectedReportPeriodId.value) : Promise.resolve(undefined),
      oid ? getWorkOrderVarianceApi(oid, selectedReportPeriodId.value) : Promise.resolve(undefined),
    ]);

    if (results[0]?.status === 'fulfilled') dashboard.value = results[0].value as KernelDashboard;
    if (results[1]?.status === 'fulfilled') periods.value = results[1].value as KernelPeriod[];
    if (results[2]?.status === 'fulfilled') {
      locations.value = results[2].value as KernelLocation[];
      if (!locations.value.some((l) => l.id === moveForm.from_location_id)) {
        moveForm.from_location_id = locations.value.find((l) => l.code === 'WH-RAW')?.id;
      }
      if (!locations.value.some((l) => l.id === moveForm.to_location_id)) {
        moveForm.to_location_id = locations.value.find((l) => l.code === 'LS-STAMP-01')?.id;
      }
      if (!locations.value.some((l) => l.id === offcutForm.offcut_location_id)) {
        offcutForm.offcut_location_id = locations.value.find((l) => l.location_kind === 'OFFCUT')?.id;
      }
    }
    if (results[3]?.status === 'fulfilled') profiles.value = results[3].value as KernelBackflushProfile[];
    if (results[4]?.status === 'fulfilled') balances.value = results[4].value as KernelBalance[];
    if (results[5]?.status === 'fulfilled') wipSummary.value = results[5].value as WipSummaryRow[];
    if (results[6]?.status === 'fulfilled') backflushLogs.value = results[6].value as KernelBackflushLog[];
    if (results[7]?.status === 'fulfilled') settlements.value = results[7].value as KernelSettlement[];
    if (results[8]?.status === 'fulfilled') ledgerPage.value = results[8].value as PageResult<KernelLedger>;
    if (results[9]?.status === 'fulfilled') journalPage.value = results[9].value as PageResult<KernelJournal>;
    if (results[10]?.status === 'fulfilled') trialBalance.value = results[10].value as TrialBalanceReport | undefined;
    if (results[11]?.status === 'fulfilled') statements.value = results[11].value as ReconStatement[];
    if (results[12]?.status === 'fulfilled') invoices.value = results[12].value as PartnerInvoice[];
    if (results[13]?.status === 'fulfilled') payments.value = results[13].value as PaymentSettlement[];
    if (results[14]?.status === 'fulfilled') stockInterim.value = results[14].value as StockInterimReport | undefined;
    if (results[15]?.status === 'fulfilled') apAging.value = results[15].value as AgingReport | undefined;
    if (results[16]?.status === 'fulfilled') arAging.value = results[16].value as AgingReport | undefined;
    if (results[17]?.status === 'fulfilled') incomeStatement.value = results[17].value as IncomeStatementReport | undefined;
    if (results[18]?.status === 'fulfilled') balanceSheet.value = results[18].value as BalanceSheetReport | undefined;
    if (results[19]?.status === 'fulfilled') woVariance.value = results[19].value as WorkOrderVarianceReport | undefined;
    if (!selectedReportPeriodId.value && periods.value.length > 0) {
      selectedReportPeriodId.value = periods.value[0]!.id;
    }
  } finally {
    loading.value = false;
  }
}

async function onOrgChange() {
  moveForm.from_location_id = undefined;
  moveForm.to_location_id = undefined;
  offcutForm.offcut_location_id = undefined;
  allocForm.payment_id = undefined;
  allocForm.invoice_id = undefined;
  invForm.statement_id = undefined;
  invForm.source_ledger_id = undefined;
  selectedReportPeriodId.value = undefined;
  incomeStatement.value = undefined;
  balanceSheet.value = undefined;
  woVariance.value = undefined;
  closeCheck.value = undefined;
  ledgerPage.value.page = 1;
  journalPage.value.page = 1;
  await loadAll();
}

async function handleReportPeriodChange() {
  closeCheck.value = undefined;
  await loadAll();
}

async function handleRunCloseCheck(periodId?: number) {
  const pid = periodId ?? selectedReportPeriodId.value;
  if (busy.value || !pid) {
    return message.warning('请先选择会计期间');
  }
  busy.value = true;
  try {
    closeCheck.value = await getPeriodCloseCheckApi(pid);
    if (closeCheck.value.can_close) {
      message.success(`期间 ${closeCheck.value.period_code} 月结体检通过，可执行关账`);
    } else {
      message.warning(`期间 ${closeCheck.value.period_code} 存在 ${closeCheck.value.blocking_count} 项阻断或已关账`);
    }
  } finally {
    busy.value = false;
  }
}

function onInvoiceDirectionChange(dir: 'AP' | 'AR') {
  if (dir === 'AR' && invForm.party_code === 'SUP-001') {
    invForm.party_code = 'CUS-001';
    invForm.party_name = '示例客户';
    invForm.material_code = 'FG-TOPCOVER';
    invForm.material_name = '电池顶盖';
    invForm.source_ledger_id = undefined;
  } else if (dir === 'AP' && invForm.party_code === 'CUS-001') {
    invForm.party_code = 'SUP-001';
    invForm.party_name = '华东硅钢铝业';
    invForm.material_code = 'RM-ALU-COIL';
    invForm.material_name = '铝卷主材(kg)';
  }
}

async function handleBootstrap() {
  if (busy.value) return;
  busy.value = true;
  try {
    await bootstrapKernelDemoApi({ seed_initial_stock: true });
    message.success($t('erpKernel.tips.bootstrapped'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleEnsureWip() {
  if (busy.value || !selectedOrgId.value || !moveForm.work_order_no.trim()) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    const loc = await ensureKernelWipLocationApi(selectedOrgId.value, moveForm.work_order_no.trim());
    message.success(`${loc.code}`);
    await loadAll();
    moveForm.to_location_id = loc.id;
  } finally {
    busy.value = false;
  }
}

async function handlePostMovement() {
  if (busy.value || !selectedOrgId.value) return;
  if (!moveForm.from_location_id || !moveForm.to_location_id || !moveForm.material_code.trim() || moveForm.quantity <= 0) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await postKernelMovementApi({
      org_id: selectedOrgId.value,
      business_date: moveForm.business_date,
      movement_type_code: moveForm.movement_type_code,
      material_code: moveForm.material_code.trim(),
      material_name: moveForm.material_name.trim() || moveForm.material_code.trim(),
      valuation_class: moveForm.valuation_class,
      from_location_id: moveForm.from_location_id,
      to_location_id: moveForm.to_location_id,
      quantity: moveForm.quantity,
      unit_cost: moveForm.unit_cost ?? undefined,
      lot_no: moveForm.lot_no.trim(),
      work_order_no: moveForm.work_order_no.trim() || undefined,
      partner_code: moveForm.partner_code.trim() || undefined,
      reason_code: moveForm.reason_code.trim() || undefined,
      idempotency_key: generateKey('MOV'),
    });
    message.success($t('erpKernel.tips.posted'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

function handleReverse(row: KernelLedger) {
  if (busy.value || row.is_reversed || row.reversal_of_id !== null) return;
  Modal.confirm({
    title: `${$t('erpKernel.action.reverse')} ${row.doc_no}`,
    async onOk() {
      busy.value = true;
      try {
        await reverseKernelMovementApi(row.id, {
          business_date: todayStr(),
          reason_code: 'MANUAL_REVERSAL',
          idempotency_key: generateKey('REV'),
        });
        message.success($t('erpKernel.tips.reversed'));
        await loadAll();
      } finally {
        busy.value = false;
      }
    },
  });
}

async function handleReportBackflush() {
  if (busy.value || !selectedOrgId.value) return;
  if (!bfForm.report_no.trim() || !bfForm.work_order_no.trim() || !bfForm.product_code.trim()) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await reportKernelBackflushApi({
      org_id: selectedOrgId.value,
      business_date: bfForm.business_date,
      report_no: bfForm.report_no.trim(),
      work_order_no: bfForm.work_order_no.trim(),
      product_code: bfForm.product_code.trim(),
      product_name: bfForm.product_name.trim(),
      good_qty: bfForm.good_qty,
      scrap_qty: bfForm.scrap_qty,
      operation_code: bfForm.operation_code.trim() || undefined,
      component_lots: bfForm.valve_lot_no.trim() ? { 'CMP-VENT-VALVE': bfForm.valve_lot_no.trim() } : {},
      post_finished_receipt: bfForm.post_finished_receipt,
      idempotency_key: generateKey('BF'),
    });
    message.success($t('erpKernel.tips.backflushed'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleClearBacklog(row: KernelBackflushLog) {
  if (busy.value || row.status !== 'PARTIAL_BACKLOG') return;
  busy.value = true;
  try {
    await clearKernelBacklogApi(row.id, {
      business_date: todayStr(),
      lot_no: row.lot_no || undefined,
      idempotency_key: generateKey('CLR'),
    });
    message.success($t('erpKernel.tips.backlogCleared'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleRecoverOffcut() {
  if (busy.value || !selectedOrgId.value || !offcutForm.offcut_location_id || offcutForm.quantity <= 0) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await recoverKernelOffcutApi({
      org_id: selectedOrgId.value,
      business_date: offcutForm.business_date,
      work_order_no: offcutForm.work_order_no.trim(),
      material_code: offcutForm.material_code.trim(),
      material_name: offcutForm.material_name.trim(),
      offcut_location_id: offcutForm.offcut_location_id,
      quantity: offcutForm.quantity,
      unit_cost: offcutForm.unit_cost,
      lot_no: offcutForm.lot_no.trim(),
      idempotency_key: generateKey('OFF'),
    });
    message.success($t('erpKernel.tips.offcutRecovered'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleSettle() {
  if (busy.value || !selectedOrgId.value || !settleForm.work_order_no.trim()) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await settleKernelWorkOrderApi({
      org_id: selectedOrgId.value,
      business_date: settleForm.business_date,
      work_order_no: settleForm.work_order_no.trim(),
      product_code: settleForm.product_code.trim(),
      planned_qty: settleForm.planned_qty,
      good_qty: settleForm.good_qty,
      scrap_qty: settleForm.scrap_qty,
      labor_overhead_cost: settleForm.labor_overhead_cost,
      price_variance: settleForm.price_variance,
      idempotency_key: generateKey('STL'),
    });
    message.success($t('erpKernel.tips.settled'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

function handleClosePeriod(period: KernelPeriod) {
  if (busy.value || period.status === 'CLOSED') return;
  Modal.confirm({
    title: `${$t('erpKernel.action.closePeriod')} ${period.period_code}`,
    content: '将自动结转本期损益及差异科目至 4103 本年利润，并锁定该账期禁止再过账。',
    async onOk() {
      busy.value = true;
      try {
        await closeKernelPeriodApi(period.id, true);
        message.success($t('erpKernel.tips.periodClosed'));
        closeCheck.value = undefined;
        await loadAll();
      } finally {
        busy.value = false;
      }
    },
  });
}

async function onLedgerPageChange(page: number, size: number) {
  ledgerPage.value.page = page;
  ledgerPage.value.size = size;
  await loadAll();
}

async function onJournalPageChange(page: number, size: number) {
  journalPage.value.page = page;
  journalPage.value.size = size;
  await loadAll();
}

// Phase 2 reconciliation actions
async function handleGenerateStatement() {
  if (busy.value || !selectedOrgId.value || !stmtForm.party_code.trim()) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await generateReconStatementApi({
      org_id: selectedOrgId.value,
      party_type: stmtForm.party_type,
      party_code: stmtForm.party_code.trim(),
      party_name: stmtForm.party_name.trim() || stmtForm.party_code.trim(),
      period_start: stmtForm.period_start,
      period_end: stmtForm.period_end,
      remark: stmtForm.remark.trim() || undefined,
    });
    message.success('对账单已生成');
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleConfirmStatement(id: number) {
  if (busy.value) return;
  busy.value = true;
  try {
    await confirmReconStatementApi(id);
    message.success('对账单已确认');
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleCancelStatement(id: number) {
  if (busy.value) return;
  busy.value = true;
  try {
    await cancelReconStatementApi(id);
    message.success('对账单已作废并释放流水');
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleCreateInvoice() {
  if (busy.value || !selectedOrgId.value || !invForm.party_code.trim() || invForm.quantity <= 0) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await createReconInvoiceApi({
      org_id: selectedOrgId.value,
      direction: invForm.direction,
      party_code: invForm.party_code.trim(),
      party_name: invForm.party_name.trim() || invForm.party_code.trim(),
      invoice_date: invForm.invoice_date,
      due_date: invForm.due_date,
      tax_rate: invForm.tax_rate,
      statement_id: invForm.statement_id || undefined,
      lines: [
        {
          material_code: invForm.material_code.trim(),
          material_name: invForm.material_name.trim() || invForm.material_code.trim(),
          quantity: invForm.quantity,
          invoice_unit_price: invForm.invoice_unit_price,
          source_ledger_id: invForm.direction === 'AP' ? invForm.source_ledger_id || undefined : undefined,
        },
      ],
      idempotency_key: generateKey('INV'),
    });
    message.success('发票已立账并生成自动分录');
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleRecordPayment() {
  if (busy.value || !selectedOrgId.value || payForm.amount <= 0) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await recordReconPaymentApi({
      org_id: selectedOrgId.value,
      direction: payForm.direction,
      party_code: payForm.party_code.trim(),
      party_name: payForm.party_name.trim() || payForm.party_code.trim(),
      payment_date: payForm.payment_date,
      amount: payForm.amount,
      bank_ref: payForm.bank_ref.trim() || undefined,
      idempotency_key: generateKey('PAY'),
    });
    message.success('收付款已入账');
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleAllocatePayment() {
  if (busy.value || !allocForm.payment_id || !allocForm.invoice_id || allocForm.allocated_amount <= 0) {
    return message.warning($t('erpKernel.tips.required'));
  }
  busy.value = true;
  try {
    await allocateReconPaymentApi({
      payment_id: allocForm.payment_id,
      invoice_id: allocForm.invoice_id,
      allocated_amount: allocForm.allocated_amount,
      idempotency_key: generateKey('ALC'),
    });
    message.success('核销成功');
    await loadAll();
  } finally {
    busy.value = false;
  }
}

// Track 1: Legacy ERP/MES -> Unified Kernel bridge
const bridgeForm = reactive({
  receipt_id: undefined as number | undefined,
  shipment_id: undefined as number | undefined,
  report_id: undefined as number | undefined,
});

async function handleBridge(kind: 'PR' | 'RPT' | 'SHP') {
  if (busy.value || !selectedOrgId.value) return;
  const id = kind === 'PR' ? bridgeForm.receipt_id : kind === 'SHP' ? bridgeForm.shipment_id : bridgeForm.report_id;
  if (!id) {
    return message.warning('请输入对应单据 ID');
  }
  busy.value = true;
  try {
    const res =
      kind === 'PR'
        ? await bridgePurchaseReceiptApi({ org_id: selectedOrgId.value, receipt_id: id })
        : kind === 'SHP'
          ? await bridgeSalesShipmentApi({ org_id: selectedOrgId.value, shipment_id: id })
          : await bridgeProductionReportApi({ org_id: selectedOrgId.value, report_id: id });
    message.success(res.message || `桥接完成：新增 ${res.created_count}，复用 ${res.reused_count}`);
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleSyncOpeningBalances() {
  if (busy.value || !selectedOrgId.value) return;
  busy.value = true;
  try {
    const res = await bridgeOpeningBalancesApi({ org_id: selectedOrgId.value });
    message.success(res.message);
    await loadAll();
  } finally {
    busy.value = false;
  }
}

onMounted(loadAll);
</script>

<template>
  <Page :title="$t('erpKernel.title')" :description="$t('erpKernel.subtitle')" auto-content-height>
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <a-button type="primary" :loading="busy" :disabled="busy" @click="handleBootstrap">
          {{ $t('erpKernel.bootstrap') }}
        </a-button>
        <a-button :loading="loading" :disabled="busy" @click="loadAll">
          {{ $t('erpKernel.refresh') }}
        </a-button>
      </div>
      <a-select
        v-if="orgs.length"
        v-model:value="selectedOrgId"
        class="w-72"
        show-search
        option-filter-prop="label"
        :options="orgs.map((o) => ({ value: o.id, label: `${o.company_code}/${o.plant_code} · ${o.plant_name}` }))"
        @change="onOrgChange"
      />
    </div>

    <div class="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.openPeriods')" :value="dashboard?.open_period_count ?? 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.activeWip')" :value="dashboard?.active_wip_orders ?? 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.openBacklogs')" :value="dashboard?.open_backflush_backlogs ?? 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.ledgerDocs')" :value="dashboard?.ledger_count ?? 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.journalLines')" :value="dashboard?.journal_line_count ?? 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.trialDiff')" :value="dashboard?.trial_balance_diff ?? 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('erpKernel.kpi.settledOrders')" :value="dashboard?.settled_order_count ?? 0" /></a-card>
    </div>

    <a-tabs v-model:active-key="activeTab">
      <a-tab-pane key="overview" :tab="$t('erpKernel.tabs.overview')">
        <a-card size="small" title="业财单账本同事务直写与历史补录" class="mb-3">
          <a-alert
            type="success"
            show-icon
            class="mb-3"
            message="已启用同事务直写闭环：只要存在启用中的内核组织，现有采购收货(101)、工单下达建WIP位、生产领料(261)/退料(262)/报工(109+101+倒冲)、库间调拨(311)、报废/调整(551/101)与销售发货(601)均在同一数据库事务内直写本账本——要么一起成功，要么一起回滚，无需手工桥接。"
          />
          <div class="flex flex-wrap items-center gap-3">
            <a-button type="primary" :loading="busy" :disabled="busy || !selectedOrgId" @click="handleSyncOpeningBalances">
              期初库存一键对齐
            </a-button>
            <div class="flex items-center gap-1">
              <a-input-number v-model:value="bridgeForm.receipt_id" :min="1" placeholder="采购收货单 ID" class="w-40" />
              <a-button :loading="busy" :disabled="busy || !selectedOrgId" @click="handleBridge('PR')">补录收货 (101)</a-button>
            </div>
            <div class="flex items-center gap-1">
              <a-input-number v-model:value="bridgeForm.report_id" :min="1" placeholder="生产报工单 ID" class="w-40" />
              <a-button :loading="busy" :disabled="busy || !selectedOrgId" @click="handleBridge('RPT')">补录报工 (261+101)</a-button>
            </div>
            <div class="flex items-center gap-1">
              <a-input-number v-model:value="bridgeForm.shipment_id" :min="1" placeholder="销售发货单 ID" class="w-40" />
              <a-button :loading="busy" :disabled="busy || !selectedOrgId" @click="handleBridge('SHP')">补录发货 (601)</a-button>
            </div>
          </div>
        </a-card>

        <a-card size="small" title="铁芯 / 顶盖混合领料策略（正领 + 倒冲 + 费用分摊）" class="mb-3">
          <a-table :data-source="profiles" row-key="id" size="small" :pagination="false" :scroll="{ x: 960 }">
            <template #bodyCell="{ column, record }">
              <template v-if="column.dataIndex === 'issue_mode'">
                <a-tag :color="issueModeTag(record.issue_mode)">{{ record.issue_mode }}</a-tag>
              </template>
              <template v-else-if="column.dataIndex === 'require_lot_binding'">
                <a-tag :color="record.require_lot_binding ? 'red' : 'default'">{{ record.require_lot_binding ? '必扫批' : '免批' }}</a-tag>
              </template>
            </template>
            <a-table-column title="产品" data-index="product_name" />
            <a-table-column title="子件编码" data-index="component_code" />
            <a-table-column title="子件名称" data-index="component_name" />
            <a-table-column title="发料模式" data-index="issue_mode" />
            <a-table-column title="单耗" data-index="qty_per_unit" />
            <a-table-column title="标准单价" data-index="standard_unit_cost" />
            <a-table-column title="缺料策略" data-index="shortage_policy" />
            <a-table-column title="关键件批次" data-index="require_lot_binding" />
          </a-table>
        </a-card>

        <a-card size="small" title="全库位实时余额（物理仓 + 线边仓 + 工单 WIP + 废料库）">
          <a-table :data-source="balances" row-key="id" size="small" :pagination="{ pageSize: 20 }" :scroll="{ x: 900 }">
            <a-table-column title="库位编码" data-index="location_code" />
            <a-table-column title="库位类型" data-index="location_kind" />
            <a-table-column title="物料编码" data-index="material_code" />
            <a-table-column title="物料名称" data-index="material_name" />
            <a-table-column title="批次" data-index="lot_no" />
            <a-table-column title="数量" data-index="quantity" />
            <a-table-column title="移动均价" data-index="unit_cost" />
          </a-table>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="movement" :tab="$t('erpKernel.tabs.movement')">
        <a-card size="small" title="统一移动引擎（311调线边仓 / 261正领 / 262退料 / 551报废 / 101入库）" class="mb-3">
          <a-form layout="vertical">
            <div class="grid gap-3 md:grid-cols-4">
              <a-form-item label="业务日期"><a-input v-model:value="moveForm.business_date" placeholder="YYYY-MM-DD" /></a-form-item>
              <a-form-item label="移动类型">
                <a-select v-model:value="moveForm.movement_type_code" show-search option-filter-prop="label" :options="movementTypeOptions" />
              </a-form-item>
              <a-form-item label="来源库位">
                <a-select v-model:value="moveForm.from_location_id" show-search option-filter-prop="label" :options="locationOptions" />
              </a-form-item>
              <a-form-item label="目标库位">
                <a-select v-model:value="moveForm.to_location_id" show-search option-filter-prop="label" :options="locationOptions" />
              </a-form-item>
              <a-form-item label="物料编码"><a-input v-model:value="moveForm.material_code" /></a-form-item>
              <a-form-item label="物料名称"><a-input v-model:value="moveForm.material_name" /></a-form-item>
              <a-form-item label="数量"><a-input-number v-model:value="moveForm.quantity" class="w-full" :min="0.000001" /></a-form-item>
              <a-form-item label="批次号"><a-input v-model:value="moveForm.lot_no" /></a-form-item>
              <a-form-item label="工单号（261/262/531必填）"><a-input v-model:value="moveForm.work_order_no" placeholder="WO-TC-001" /></a-form-item>
              <a-form-item label="往来方编码（101/601对账）"><a-input v-model:value="moveForm.partner_code" placeholder="SUP-001 / CUS-001" /></a-form-item>
              <a-form-item label="评估类"><a-select v-model:value="moveForm.valuation_class" :options="['RAW', 'FG', 'OFFCUT'].map((v) => ({ value: v, label: v }))" /></a-form-item>
              <a-form-item label="单价（可空取均价）"><a-input-number v-model:value="moveForm.unit_cost" class="w-full" :min="0" /></a-form-item>
              <a-form-item label="原因码"><a-input v-model:value="moveForm.reason_code" /></a-form-item>
            </div>
            <div class="flex flex-wrap gap-2">
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handlePostMovement">{{ $t('erpKernel.action.postMovement') }}</a-button>
              <a-button :loading="busy" :disabled="busy" @click="handleEnsureWip">{{ $t('erpKernel.action.ensureWip') }}</a-button>
            </div>
          </a-form>
        </a-card>

        <a-card size="small" title="不可变物流与在制总账（支持成对红冲）">
          <a-table :data-source="ledgerPage.items" row-key="id" size="small" :pagination="false" :scroll="{ x: 1100 }">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'action'">
                <a-button v-if="!record.is_reversed && record.reversal_of_id === null" size="small" danger :disabled="busy" @click="handleReverse(record)">
                  {{ $t('erpKernel.action.reverse') }}
                </a-button>
                <a-tag v-else-if="record.is_reversed">已红冲</a-tag>
                <a-tag v-else color="red">红字</a-tag>
              </template>
            </template>
            <a-table-column title="凭证号" data-index="doc_no" />
            <a-table-column title="日期" data-index="business_date" />
            <a-table-column title="移动类型" data-index="movement_type_code" />
            <a-table-column title="物料" data-index="material_code" />
            <a-table-column title="来源" data-index="from_location_code" />
            <a-table-column title="去向" data-index="to_location_code" />
            <a-table-column title="数量" data-index="quantity" />
            <a-table-column title="金额" data-index="amount" />
            <a-table-column title="工单" data-index="work_order_no" />
            <a-table-column title="操作" key="action" />
          </a-table>
          <a-pagination class="mt-3" :current="ledgerPage.page" :page-size="ledgerPage.size" :total="ledgerPage.total" @change="onLedgerPageChange" />
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="backflush" :tab="$t('erpKernel.tabs.backflush')">
        <a-card size="small" title="生产报工自动触发倒冲（BACKLOG 欠料队列 + 关键件批次绑定）" class="mb-3">
          <a-form layout="vertical">
            <div class="grid gap-3 md:grid-cols-4">
              <a-form-item label="报工日期"><a-input v-model:value="bfForm.business_date" /></a-form-item>
              <a-form-item label="报工单号"><a-input v-model:value="bfForm.report_no" /></a-form-item>
              <a-form-item label="工单号"><a-input v-model:value="bfForm.work_order_no" /></a-form-item>
              <a-form-item label="产品编码"><a-input v-model:value="bfForm.product_code" /></a-form-item>
              <a-form-item label="良品数"><a-input-number v-model:value="bfForm.good_qty" class="w-full" :min="0" /></a-form-item>
              <a-form-item label="报废数（同步倒冲）"><a-input-number v-model:value="bfForm.scrap_qty" class="w-full" :min="0" /></a-form-item>
              <a-form-item label="工序码（空=完工倒冲）"><a-input v-model:value="bfForm.operation_code" placeholder="OP-ASM" /></a-form-item>
              <a-form-item label="防爆阀上料批次"><a-input v-model:value="bfForm.valve_lot_no" /></a-form-item>
            </div>
            <div class="flex items-center gap-3">
              <a-switch v-model:checked="bfForm.post_finished_receipt" />
              <span>同时执行完工入库 (101)</span>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleReportBackflush">{{ $t('erpKernel.action.reportBackflush') }}</a-button>
            </div>
          </a-form>
        </a-card>

        <a-card size="small" title="倒冲记录与待补冲欠料队列">
          <a-table :data-source="backflushLogs" row-key="id" size="small" :pagination="{ pageSize: 20 }" :scroll="{ x: 960 }">
            <template #bodyCell="{ column, record }">
              <template v-if="column.dataIndex === 'status'">
                <a-tag :color="record.status === 'PARTIAL_BACKLOG' ? 'red' : 'green'">{{ record.status }}</a-tag>
              </template>
              <template v-else-if="column.key === 'action'">
                <a-button v-if="record.status === 'PARTIAL_BACKLOG'" type="primary" size="small" :disabled="busy" @click="handleClearBacklog(record)">
                  {{ $t('erpKernel.action.clearBacklog') }}
                </a-button>
              </template>
            </template>
            <a-table-column title="报工单" data-index="report_no" />
            <a-table-column title="工单号" data-index="work_order_no" />
            <a-table-column title="子件" data-index="component_code" />
            <a-table-column title="应冲" data-index="required_qty" />
            <a-table-column title="已冲" data-index="flushed_qty" />
            <a-table-column title="欠料" data-index="shortage_qty" />
            <a-table-column title="批次" data-index="lot_no" />
            <a-table-column title="状态" data-index="status" />
            <a-table-column title="操作" key="action" />
          </a-table>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="wip" :tab="$t('erpKernel.tabs.wip')">
        <div class="mb-3 grid gap-3 lg:grid-cols-2">
          <a-card size="small" title="边角废料过磅回收 (531 · 冲减在制与成本)">
            <a-form layout="vertical">
              <div class="grid gap-3 md:grid-cols-2">
                <a-form-item label="工单号"><a-input v-model:value="offcutForm.work_order_no" /></a-form-item>
                <a-form-item label="边角料库"><a-select v-model:value="offcutForm.offcut_location_id" :options="offcutLocationOptions" /></a-form-item>
                <a-form-item label="废料编码"><a-input v-model:value="offcutForm.material_code" /></a-form-item>
                <a-form-item label="废料名称"><a-input v-model:value="offcutForm.material_name" /></a-form-item>
                <a-form-item label="在制批次号"><a-input v-model:value="offcutForm.lot_no" placeholder="LOT-ALU-2026A" /></a-form-item>
                <a-form-item label="过磅重量(kg)"><a-input-number v-model:value="offcutForm.quantity" class="w-full" :min="0.000001" /></a-form-item>
                <a-form-item label="回收单价"><a-input-number v-model:value="offcutForm.unit_cost" class="w-full" :min="0" /></a-form-item>
              </div>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleRecoverOffcut">{{ $t('erpKernel.action.recoverOffcut') }}</a-button>
            </a-form>
          </a-card>

          <a-card size="small" title="工单零在制结案（强制校验 WIP=0 且无倒冲欠料）">
            <a-form layout="vertical">
              <div class="grid gap-3 md:grid-cols-2">
                <a-form-item label="工单号"><a-input v-model:value="settleForm.work_order_no" /></a-form-item>
                <a-form-item label="产品编码"><a-input v-model:value="settleForm.product_code" /></a-form-item>
                <a-form-item label="计划数"><a-input-number v-model:value="settleForm.planned_qty" class="w-full" :min="0.000001" /></a-form-item>
                <a-form-item label="良品数"><a-input-number v-model:value="settleForm.good_qty" class="w-full" :min="0" /></a-form-item>
                <a-form-item label="人工及制造费用"><a-input-number v-model:value="settleForm.labor_overhead_cost" class="w-full" :min="0" /></a-form-item>
                <a-form-item label="采购价差"><a-input-number v-model:value="settleForm.price_variance" class="w-full" /></a-form-item>
              </div>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleSettle">{{ $t('erpKernel.action.settle') }}</a-button>
            </a-form>
          </a-card>
        </div>

        <a-card size="small" title="工单虚拟 WIP 位实时监控" class="mb-3">
          <a-table :data-source="wipSummary" row-key="wip_location_id" size="small" :pagination="false">
            <template #bodyCell="{ column, record }">
              <template v-if="column.dataIndex === 'status'">
                <a-tag :color="record.status === 'SETTLED' ? 'blue' : record.status === 'READY_TO_SETTLE' ? 'green' : 'orange'">{{ record.status }}</a-tag>
              </template>
            </template>
            <a-table-column title="工单号" data-index="work_order_no" />
            <a-table-column title="WIP 库位" data-index="wip_location_code" />
            <a-table-column title="在制物料行数" data-index="item_count" />
            <a-table-column title="在制合计数量" data-index="total_qty" />
            <a-table-column title="未清欠料" data-index="open_backlog_count" />
            <a-table-column title="状态" data-index="status" />
          </a-table>
        </a-card>

        <a-card size="small" title="已结案工单成本与差异">
          <a-table :data-source="settlements" row-key="id" size="small" :pagination="false" :scroll="{ x: 960 }">
            <a-table-column title="工单号" data-index="work_order_no" />
            <a-table-column title="产品" data-index="product_code" />
            <a-table-column title="实际材料" data-index="act_material_cost" />
            <a-table-column title="废料回收冲减" data-index="offcut_credit_amount" />
            <a-table-column title="人工制造费" data-index="labor_overhead_cost" />
            <a-table-column title="产出标准成本" data-index="output_std_cost" />
            <a-table-column title="用量差异" data-index="usage_variance" />
            <a-table-column title="结算凭证" data-index="settlement_voucher_no" />
          </a-table>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="recon" :tab="$t('erpKernel.tabs.recon')">
        <a-card
          v-if="stockInterim"
          size="small"
          :title="`暂估未开票明细（2202 应付暂估待核销合计: ${stockInterim.total_open_amount}）`"
          class="mb-3"
        >
          <a-table :data-source="stockInterim.items" row-key="ledger_id" size="small" :pagination="{ pageSize: 10 }" :scroll="{ x: 900 }">
            <a-table-column title="入库流水ID" data-index="ledger_id" />
            <a-table-column title="凭证号" data-index="doc_no" />
            <a-table-column title="日期" data-index="business_date" />
            <a-table-column title="物料" data-index="material_code" />
            <a-table-column title="收货数" data-index="receipt_qty" />
            <a-table-column title="已开票" data-index="invoiced_qty" />
            <a-table-column title="待开票" data-index="open_qty" />
            <a-table-column title="暂估单价" data-index="unit_cost" />
            <a-table-column title="待核销金额" data-index="open_provisional_amount" />
          </a-table>
        </a-card>

        <div class="mb-3 grid gap-3 lg:grid-cols-2">
          <a-card size="small" title="生成月结对账单（自动拉取未对账入/出库）">
            <a-form layout="vertical">
              <div class="grid gap-3 md:grid-cols-2">
                <a-form-item label="往来类型">
                  <a-select v-model:value="stmtForm.party_type" :options="[{ value: 'SUPPLIER', label: '供应商(AP)' }, { value: 'CUSTOMER', label: '客户(AR)' }]" />
                </a-form-item>
                <a-form-item label="往来编码"><a-input v-model:value="stmtForm.party_code" /></a-form-item>
                <a-form-item label="往来名称"><a-input v-model:value="stmtForm.party_name" /></a-form-item>
                <a-form-item label="备注"><a-input v-model:value="stmtForm.remark" /></a-form-item>
                <a-form-item label="开始日期"><a-input v-model:value="stmtForm.period_start" /></a-form-item>
                <a-form-item label="结束日期"><a-input v-model:value="stmtForm.period_end" /></a-form-item>
              </div>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleGenerateStatement">生成对账单</a-button>
            </a-form>
          </a-card>

          <a-card size="small" title="登记发票与三单匹配（AP自动冲暂估+记价差）">
            <a-form layout="vertical">
              <div class="grid gap-3 md:grid-cols-3">
                <a-form-item label="方向"><a-select v-model:value="invForm.direction" :options="[{ value: 'AP', label: '应付发票(AP)' }, { value: 'AR', label: '应收发票(AR)' }]" @change="(v: any) => onInvoiceDirectionChange(v)" /></a-form-item>
                <a-form-item label="往来编码"><a-input v-model:value="invForm.party_code" /></a-form-item>
                <a-form-item label="往来名称"><a-input v-model:value="invForm.party_name" /></a-form-item>
                <a-form-item label="物料编码"><a-input v-model:value="invForm.material_code" /></a-form-item>
                <a-form-item label="物料名称"><a-input v-model:value="invForm.material_name" /></a-form-item>
                <a-form-item label="税率"><a-input-number v-model:value="invForm.tax_rate" class="w-full" :min="0" :max="1" :step="0.01" /></a-form-item>
                <a-form-item label="数量"><a-input-number v-model:value="invForm.quantity" class="w-full" :min="0.000001" /></a-form-item>
                <a-form-item label="发票未税单价"><a-input-number v-model:value="invForm.invoice_unit_price" class="w-full" :min="0" /></a-form-item>
                <a-form-item label="来源入库流水ID"><a-input-number v-model:value="invForm.source_ledger_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="关联对账单ID"><a-input-number v-model:value="invForm.statement_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="发票日期"><a-input v-model:value="invForm.invoice_date" /></a-form-item>
                <a-form-item label="到期日"><a-input v-model:value="invForm.due_date" /></a-form-item>
              </div>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleCreateInvoice">发票立账</a-button>
            </a-form>
          </a-card>
        </div>

        <a-card size="small" title="月结对账单列表" class="mb-3">
          <a-table :data-source="statements" row-key="id" size="small" :pagination="false" :scroll="{ x: 960 }">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'action'">
                <a-space v-if="record.status === 'DRAFT'">
                  <a-button size="small" type="primary" :disabled="busy" @click="handleConfirmStatement(record.id)">确认</a-button>
                  <a-button size="small" danger :disabled="busy" @click="handleCancelStatement(record.id)">作废</a-button>
                </a-space>
                <a-tag v-else>{{ record.status }}</a-tag>
              </template>
            </template>
            <a-table-column title="单号" data-index="statement_no" />
            <a-table-column title="类型" data-index="party_type" />
            <a-table-column title="往来方" data-index="party_name" />
            <a-table-column title="小计" data-index="subtotal_amount" />
            <a-table-column title="调差" data-index="adjustment_amount" />
            <a-table-column title="总额" data-index="total_amount" />
            <a-table-column title="状态" data-index="status" />
            <a-table-column title="操作" key="action" />
          </a-table>
        </a-card>

        <div class="mb-3 grid gap-3 lg:grid-cols-2">
          <a-card size="small" title="收付款登记">
            <a-form layout="vertical">
              <div class="grid gap-3 md:grid-cols-2">
                <a-form-item label="方向"><a-select v-model:value="payForm.direction" :options="[{ value: 'AP_PAYMENT', label: '付款(AP)' }, { value: 'AR_RECEIPT', label: '收款(AR)' }]" /></a-form-item>
                <a-form-item label="金额"><a-input-number v-model:value="payForm.amount" class="w-full" :min="0.000001" /></a-form-item>
                <a-form-item label="往来编码"><a-input v-model:value="payForm.party_code" /></a-form-item>
                <a-form-item label="往来名称"><a-input v-model:value="payForm.party_name" /></a-form-item>
                <a-form-item label="日期"><a-input v-model:value="payForm.payment_date" /></a-form-item>
                <a-form-item label="银行流水号"><a-input v-model:value="payForm.bank_ref" /></a-form-item>
              </div>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleRecordPayment">收付款过账</a-button>
            </a-form>
          </a-card>

          <a-card size="small" title="多对多核销（部分/完全核销）">
            <a-form layout="vertical">
              <div class="grid gap-3 md:grid-cols-3">
                <a-form-item label="收付款单">
                  <a-select v-model:value="allocForm.payment_id" show-search option-filter-prop="label" :options="payments.map((p) => ({ value: p.id, label: `${p.payment_no} (未核${p.unallocated_amount})` }))" />
                </a-form-item>
                <a-form-item label="目标发票">
                  <a-select v-model:value="allocForm.invoice_id" show-search option-filter-prop="label" :options="invoices.map((i) => ({ value: i.id, label: `${i.invoice_no} (未结${i.remaining_amount})` }))" />
                </a-form-item>
                <a-form-item label="本次核销金额"><a-input-number v-model:value="allocForm.allocated_amount" class="w-full" :min="0.000001" /></a-form-item>
              </div>
              <a-button type="primary" :loading="busy" :disabled="busy" @click="handleAllocatePayment">执行核销</a-button>
            </a-form>
          </a-card>
        </div>

        <a-card size="small" title="往来发票与三单匹配状态" class="mb-3">
          <a-table :data-source="invoices" row-key="id" size="small" :pagination="{ pageSize: 10 }" :scroll="{ x: 1050 }">
            <a-table-column title="发票号" data-index="invoice_no" />
            <a-table-column title="方向" data-index="direction" />
            <a-table-column title="往来方" data-index="party_name" />
            <a-table-column title="未税" data-index="net_amount" />
            <a-table-column title="税额" data-index="tax_amount" />
            <a-table-column title="价税合计" data-index="gross_amount" />
            <a-table-column title="已核销" data-index="settled_amount" />
            <a-table-column title="未结余额" data-index="remaining_amount" />
            <a-table-column title="三单匹配" data-index="three_way_status" />
            <a-table-column title="采购价差" data-index="price_variance_amount" />
            <a-table-column title="状态" data-index="status" />
          </a-table>
        </a-card>

        <div class="grid gap-3 lg:grid-cols-2">
          <a-card v-if="apAging" size="small" :title="`应付账龄 (合计 ${apAging.total_remaining})`">
            <a-table :data-source="apAging.rows" row-key="party_code" size="small" :pagination="false">
              <a-table-column title="供应商" data-index="party_name" />
              <a-table-column title="未到期" data-index="not_due" />
              <a-table-column title="1-30天" data-index="days_1_30" />
              <a-table-column title="31-60天" data-index="days_31_60" />
              <a-table-column title="61-90天" data-index="days_61_90" />
              <a-table-column title=">90天" data-index="over_90" />
              <a-table-column title="合计" data-index="total_remaining" />
            </a-table>
          </a-card>
          <a-card v-if="arAging" size="small" :title="`应收账龄 (合计 ${arAging.total_remaining})`">
            <a-table :data-source="arAging.rows" row-key="party_code" size="small" :pagination="false">
              <a-table-column title="客户" data-index="party_name" />
              <a-table-column title="未到期" data-index="not_due" />
              <a-table-column title="1-30天" data-index="days_1_30" />
              <a-table-column title="31-60天" data-index="days_31_60" />
              <a-table-column title="61-90天" data-index="days_61_90" />
              <a-table-column title=">90天" data-index="over_90" />
              <a-table-column title="合计" data-index="total_remaining" />
            </a-table>
          </a-card>
        </div>
      </a-tab-pane>

      <a-tab-pane key="journal" :tab="$t('erpKernel.tabs.journal')">
        <a-card size="small" title="会计期间与月结关账" class="mb-3">
          <a-table :data-source="periods" row-key="id" size="small" :pagination="false">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'action'">
                <a-button v-if="record.status === 'OPEN'" size="small" danger :disabled="busy" @click="handleClosePeriod(record)">
                  {{ $t('erpKernel.action.closePeriod') }}
                </a-button>
                <a-tag v-else color="blue">已关账</a-tag>
              </template>
            </template>
            <a-table-column title="期间" data-index="period_code" />
            <a-table-column title="开始" data-index="start_date" />
            <a-table-column title="结束" data-index="end_date" />
            <a-table-column title="状态" data-index="status" />
            <a-table-column title="操作" key="action" />
          </a-table>
        </a-card>

        <a-card v-if="trialBalance" size="small" :title="`试算平衡表（借方 ${trialBalance.total_debit} / 贷方 ${trialBalance.total_credit} / ${trialBalance.balanced ? '平衡' : '不平'}）`" class="mb-3">
          <a-table :data-source="trialBalance.rows" row-key="account_id" size="small" :pagination="false">
            <a-table-column title="科目编码" data-index="account_code" />
            <a-table-column title="科目名称" data-index="account_name" />
            <a-table-column title="类别" data-index="category" />
            <a-table-column title="借方合计" data-index="debit_total" />
            <a-table-column title="贷方合计" data-index="credit_total" />
            <a-table-column title="净余额" data-index="net_balance" />
          </a-table>
        </a-card>

        <a-card size="small" title="统一日记账明细 (Mini-ACDOCA)">
          <a-table :data-source="journalPage.items" row-key="id" size="small" :pagination="false" :scroll="{ x: 1000 }">
            <a-table-column title="凭证号" data-index="voucher_no" />
            <a-table-column title="日期" data-index="posting_date" />
            <a-table-column title="科目编码" data-index="account_code" />
            <a-table-column title="科目名称" data-index="account_name" />
            <a-table-column title="借方" data-index="debit_amount" />
            <a-table-column title="贷方" data-index="credit_amount" />
            <a-table-column title="工单" data-index="work_order_no" />
            <a-table-column title="摘要" data-index="summary" />
          </a-table>
          <a-pagination class="mt-3" :current="journalPage.page" :page-size="journalPage.size" :total="journalPage.total" @change="onJournalPageChange" />
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="reports" :tab="$t('erpKernel.tabs.reports')">
        <a-card size="small" title="月结 5 项体检与一键结转损益关账" class="mb-3">
          <div class="mb-3 flex flex-wrap items-center gap-3">
            <a-select
              v-model:value="selectedReportPeriodId"
              class="w-64"
              allow-clear
              placeholder="全部期间（选择期间可执行月结体检）"
              show-search
              option-filter-prop="label"
              :options="periods.map((p) => ({ value: p.id, label: `${p.period_code} (${p.status})` }))"
              @change="handleReportPeriodChange"
            />
            <a-button :loading="busy" :disabled="busy || !selectedReportPeriodId" @click="handleRunCloseCheck()">
              {{ $t('erpKernel.action.closeCheck') }}
            </a-button>
            <a-button
              type="primary"
              danger
              :loading="busy"
              :disabled="busy || !closeCheck?.can_close"
              @click="() => { const p = periods.find((x) => x.id === selectedReportPeriodId); if (p) handleClosePeriod(p); }"
            >
              一键结转损益(4103)并关账
            </a-button>
          </div>

          <template v-if="closeCheck">
            <div class="mb-3 grid grid-cols-2 gap-3 md:grid-cols-4">
              <a-card size="small"><a-statistic title="阻断项" :value="closeCheck.blocking_count" /></a-card>
              <a-card size="small"><a-statistic title="提醒项" :value="closeCheck.warning_count" /></a-card>
              <a-card size="small"><a-statistic title="未清在制工单" :value="closeCheck.wip_open_order_count" /></a-card>
              <a-card size="small"><a-statistic title="5001在制账面额" :value="closeCheck.wip_book_value" /></a-card>
            </div>
            <a-table :data-source="closeCheck.items" row-key="code" size="small" :pagination="false">
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'result'">
                  <a-tag :color="record.passed ? 'green' : record.severity === 'BLOCKING' ? 'red' : 'orange'">
                    {{ record.passed ? 'PASS' : record.severity }}
                  </a-tag>
                </template>
              </template>
              <a-table-column title="检查项" data-index="name" />
              <a-table-column title="级别" data-index="severity" />
              <a-table-column title="结果" key="result" />
              <a-table-column title="明细" data-index="detail" />
            </a-table>
          </template>
        </a-card>

        <div class="mb-3 grid gap-3 lg:grid-cols-2">
          <a-card v-if="incomeStatement" size="small" :title="`利润表 (Income Statement)${incomeStatement.period_code ? ' · ' + incomeStatement.period_code : ' · 累计'}`">
            <div class="mb-3 grid grid-cols-2 gap-2 md:grid-cols-3">
              <a-card size="small"><a-statistic title="主营收入" :value="incomeStatement.revenue" /></a-card>
              <a-card size="small"><a-statistic title="主营成本" :value="incomeStatement.cost_of_goods_sold" /></a-card>
              <a-card size="small"><a-statistic title="生产差异(5201)" :value="incomeStatement.production_variance" /></a-card>
              <a-card size="small"><a-statistic title="采购价差(5202)" :value="incomeStatement.purchase_price_variance" /></a-card>
              <a-card size="small"><a-statistic title="毛利 / 净利润" :value="incomeStatement.net_profit" /></a-card>
              <a-card size="small"><a-statistic title="毛利率(%)" :value="incomeStatement.gross_margin_pct" /></a-card>
            </div>
            <a-table :data-source="incomeStatement.lines" row-key="account_id" size="small" :pagination="false">
              <a-table-column title="科目编码" data-index="account_code" />
              <a-table-column title="科目名称" data-index="account_name" />
              <a-table-column title="类别" data-index="category" />
              <a-table-column title="金额" data-index="amount" />
            </a-table>
          </a-card>

          <a-card v-if="balanceSheet" size="small">
            <template #title>
              <span>资产负债表 (Balance Sheet){{ balanceSheet.as_of_date ? ` · 截止 ${balanceSheet.as_of_date}` : ' · 实时累计' }}</span>
              <a-tag :color="balanceSheet.balanced ? 'green' : 'red'" class="ml-2">
                {{ balanceSheet.balanced ? '资产 = 负债 + 权益 (平衡)' : `不平差额: ${balanceSheet.difference}` }}
              </a-tag>
            </template>
            <div class="mb-3 grid grid-cols-2 gap-2 md:grid-cols-4">
              <a-card size="small"><a-statistic title="资产合计" :value="balanceSheet.total_assets" /></a-card>
              <a-card size="small"><a-statistic title="负债合计" :value="balanceSheet.total_liabilities" /></a-card>
              <a-card size="small"><a-statistic title="已结转权益" :value="balanceSheet.posted_equity" /></a-card>
              <a-card size="small"><a-statistic title="未结转损益" :value="balanceSheet.unclosed_net_profit" /></a-card>
            </div>
            <div class="mb-2 text-xs font-medium">资产类（含 5001 在制存货）</div>
            <a-table :data-source="balanceSheet.assets" row-key="account_id" size="small" :pagination="false" class="mb-3">
              <a-table-column title="编码" data-index="account_code" />
              <a-table-column title="科目" data-index="account_name" />
              <a-table-column title="余额" data-index="amount" />
            </a-table>
            <div class="mb-2 text-xs font-medium">负债类（含 5101 已分配费用）</div>
            <a-table :data-source="balanceSheet.liabilities" row-key="account_id" size="small" :pagination="false" class="mb-3">
              <a-table-column title="编码" data-index="account_code" />
              <a-table-column title="科目" data-index="account_name" />
              <a-table-column title="余额" data-index="amount" />
            </a-table>
            <div class="mb-2 text-xs font-medium">所有者权益类（含 4103 本年利润）</div>
            <a-table :data-source="balanceSheet.equity" row-key="account_id" size="small" :pagination="false">
              <a-table-column title="编码" data-index="account_code" />
              <a-table-column title="科目" data-index="account_name" />
              <a-table-column title="余额" data-index="amount" />
            </a-table>
          </a-card>
        </div>

        <a-card
          v-if="woVariance"
          size="small"
          :title="`工单成本与差异分析表（已结案 ${woVariance.settled_count} 单 · 总标准成本 ${woVariance.total_output_std_cost} · 总差异 ${woVariance.total_variance}）`"
        >
          <a-table :data-source="woVariance.rows" row-key="settlement_id" size="small" :pagination="false" :scroll="{ x: 1120 }">
            <a-table-column title="工单号" data-index="work_order_no" />
            <a-table-column title="产品" data-index="product_code" />
            <a-table-column title="良品" data-index="good_qty" />
            <a-table-column title="报废" data-index="scrap_qty" />
            <a-table-column title="良率(%)" data-index="yield_pct" />
            <a-table-column title="净实际成本" data-index="actual_net_cost" />
            <a-table-column title="产出标准成本" data-index="output_std_cost" />
            <a-table-column title="用量差异" data-index="usage_variance" />
            <a-table-column title="价格差异" data-index="price_variance" />
            <a-table-column title="总差异" data-index="total_variance" />
            <a-table-column title="差异率(%)" data-index="variance_rate_pct" />
            <a-table-column title="结算凭证" data-index="settlement_voucher_no" />
          </a-table>
        </a-card>
      </a-tab-pane>
    </a-tabs>
  </Page>
</template>
