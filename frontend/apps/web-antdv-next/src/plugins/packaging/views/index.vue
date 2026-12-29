<script lang="ts" setup>
import type { HandlingUnit, PackagingDashboard, PackagingSpecification, PackagingTask, PackagingLabelDocument, PackagingHistoryKind, PackagingHistoryItem } from '../api';

import { computed, nextTick, onMounted, reactive, ref } from 'vue';

import { Page } from '@vben/common-ui';
import { message, QRCode } from 'antdv-next';

import { $t } from '#/locales';
import { getConfigurableTip } from '#/utils/dict';
import { generateUuid } from '#/utils/uuid';

import {
  createHandlingUnitApi,
  createPackagingSpecificationApi,
  createPackagingTaskApi,
  getPackagingDashboardApi,
  getPackagingHuByCodeApi,
  getPackagingSpecificationsApi,
  getPackagingTasksApi,
  getPackagingTaskApi,
  getPackagingLabelDocumentApi,
  getPackagingHistoryApi,
  inspectHandlingUnitApi,
  printPackagingLabelApi,
  recordPackagingWeightApi,
  releasePackagingTaskApi,
  releasePackagingToStockApi,
  scanPackagingItemApi,
  sealHandlingUnitApi,
  startPackagingTaskApi,
  startPackagingReworkApi,
} from '../api';

const loading = ref(false);
const saving = ref(false);
const activeTab = ref('workbench');
const dashboard = ref<PackagingDashboard>();
const specifications = ref<PackagingSpecification[]>([]);
const tasks = ref<PackagingTask[]>([]);
const selectedTaskId = ref<number>();
const selectedHuId = ref<number>();
const specModalOpen = ref(false);
const taskModalOpen = ref(false);
const taskPage = ref(1);
const taskSize = ref(20);
const taskTotal = ref(0);
const taskDetail = ref<PackagingTask>();
let taskDetailRequest = 0;
const lookupCode = ref('');
const lookupBusy = ref(false);

async function locateHu() {
  if (lookupBusy.value || pendingScan.value) return;
  const code = lookupCode.value.trim();
  if (!code || code.length > 120) return message.warning(tip('required'));
  const request = ++taskDetailRequest;
  lookupBusy.value = true;
  selectedTaskId.value = undefined;
  selectedHuId.value = undefined;
  taskDetail.value = undefined;
  try {
    const hu = await getPackagingHuByCodeApi(code);
    if (request !== taskDetailRequest) return;
    const task = await getPackagingTaskApi(hu.task_id);
    if (request !== taskDetailRequest) return;
    if (!task.handling_units.some(item => item.id === hu.id)) {
      message.warning($t('packaging.lookup.changed'));
      return;
    }
    taskDetail.value = task;
    selectedTaskId.value = task.id;
    selectedHuId.value = hu.id;
    inspectionNotes.value = '';
    scanForm.code = '';
    weightForm.gross_weight = undefined;
    weightForm.tare_weight = 0;
    activeTab.value = 'workbench';
    message.success($t('packaging.lookup.found'));
  } finally { lookupBusy.value = false; }
}
const labelOpen = ref(false);
const labelDocument = ref<PackagingLabelDocument>();
const labelElement = ref<HTMLElement>();
const labelHuId = ref<number>();
const printing = ref(false);
const printRequestKey = ref('');
const printReason = ref('');
const scanBusy = ref(false);
const pendingScan = ref<{ huId: number; body: { code: string; quantity: number; idempotency_key: string } }>();
const historyOpen = ref(false);
const historyLoading = ref(false);
const historyHu = ref<HandlingUnit>();
const historyKind = ref<PackagingHistoryKind>('WEIGHT');
const historyPage = ref(1);
const historyTotal = ref(0);
const historyRows = ref<PackagingHistoryItem[]>([]);
let historyRequest = 0;
const inspectionNotes = ref('');
const reworkOpen = ref(false);
const reworkSaving = ref(false);
const reworkHuId = ref<number>();
const reworkForm = reactive({ reason: '', instructions: '', idempotency_key: '' });

function openRework(hu: HandlingUnit) {
  reworkHuId.value = hu.id;
  Object.assign(reworkForm, { reason: '', instructions: '', idempotency_key: idempotencyKey('REWORK') });
  reworkOpen.value = true;
}

async function submitRework() {
  if (reworkSaving.value || !reworkHuId.value) return;
  if (reworkForm.reason.trim().length < 3 || reworkForm.instructions.trim().length < 3) return message.warning(tip('required'));
  reworkSaving.value = true;
  try {
    await startPackagingReworkApi(reworkHuId.value, { ...reworkForm });
    reworkOpen.value = false;
    inspectionNotes.value = '';
    message.success(tip('reworkStarted'));
    await load();
  } finally { reworkSaving.value = false; }
}

const specForm = reactive({
  label_template_code: 'FG-CARTON-V1',
  material_id: undefined as number | undefined,
  require_quality_release: true,
  require_weight_check: false,
  spec_code: '',
  spec_name: '',
  target_gross_weight: undefined as number | undefined,
  units_per_carton: 1,
  version: 'V1',
  weight_tolerance: undefined as number | undefined,
});
const taskForm = reactive({
  planned_quantity: 1,
  production_report_id: undefined as number | undefined,
  specification_id: undefined as number | undefined,
});
const scanForm = reactive({ code: '', quantity: 1 });
const weightForm = reactive({ gross_weight: undefined as number | undefined, tare_weight: 0 });

const currentTask = computed(() => taskDetail.value);
const currentHu = computed(() => currentTask.value?.handling_units.find((item) => item.id === selectedHuId.value));
const activeSpecs = computed(() => specifications.value.filter((item) => item.status === 'ACTIVE'));
const tip = (key: string) => getConfigurableTip(`packaging.${key}`, `packaging.tips.${key}`);
const statusText = (kind: string, value?: string) => value ? getConfigurableTip(`packaging.${kind}.${value}`, `packaging.${kind}.${value}`) : '-';
const idempotencyKey = (prefix: string) => `${prefix}:${Date.now()}:${generateUuid()}`;
const actionBusy = ref(false);

async function load() {
  loading.value = true;
  try {
    const [nextDashboard, nextSpecs, page] = await Promise.all([
      getPackagingDashboardApi(),
      getPackagingSpecificationsApi(),
      getPackagingTasksApi({ page: taskPage.value, size: taskSize.value }),
    ]);
    dashboard.value = nextDashboard;
    specifications.value = nextSpecs;
    tasks.value = page.items;
    taskTotal.value = page.total;
    if (selectedTaskId.value) {
      const selection = taskDetailRequest;
      const id = selectedTaskId.value;
      const detail = await getPackagingTaskApi(id);
      if (selection === taskDetailRequest && id === selectedTaskId.value) taskDetail.value = detail;
    }
    if (selectedHuId.value && !currentTask.value?.handling_units.some((item) => item.id === selectedHuId.value)) selectedHuId.value = undefined;
  } finally {
    loading.value = false;
  }
}

async function selectTask(task: PackagingTask) {
  const request = ++taskDetailRequest;
  selectedTaskId.value = task.id;
  selectedHuId.value = undefined;
  taskDetail.value = undefined;
  task = await getPackagingTaskApi(task.id);
  if (request !== taskDetailRequest) return;
  taskDetail.value = task;
  selectedTaskId.value = task.id;
  selectedHuId.value = task.handling_units.find((item) => item.status === 'OPEN')?.id ?? task.handling_units[0]?.id;
  activeTab.value = 'workbench';
}

async function createSpec() {
  if (!specForm.spec_code || !specForm.spec_name || !specForm.material_id || !specForm.units_per_carton) return message.warning($t('packaging.tips.required'));
  saving.value = true;
  try {
    await createPackagingSpecificationApi(specForm);
    message.success(tip('specCreated'));
    specModalOpen.value = false;
    await load();
  } finally { saving.value = false; }
}

async function createTask() {
  if (!taskForm.production_report_id || !taskForm.specification_id || !taskForm.planned_quantity) return message.warning($t('packaging.tips.required'));
  saving.value = true;
  try {
    const task = await createPackagingTaskApi({ ...taskForm, idempotency_key: idempotencyKey('TASK') });
    message.success(tip('taskCreated'));
    taskModalOpen.value = false;
    selectedTaskId.value = task.id;
    await load();
  } finally { saving.value = false; }
}

async function releaseTask(task: PackagingTask) {
  await releasePackagingTaskApi(task.id); message.success(tip('taskReleased')); await load();
}

async function startTask(task: PackagingTask) {
  await startPackagingTaskApi(task.id); await load();
}

async function createHu() {
  if (!currentTask.value) return message.warning($t('packaging.placeholder.selectTask'));
  const hu = await createHandlingUnitApi(currentTask.value.id, { hu_type: 'CARTON' });
  selectedHuId.value = hu.id;
  message.success(tip('huCreated'));
  await load();
}

async function scan() {
  if (scanBusy.value) return;
  if (!pendingScan.value) {
    if (!currentHu.value || !scanForm.code.trim()) return message.warning($t('packaging.tips.required'));
    pendingScan.value = { huId: currentHu.value.id, body: {
      code: scanForm.code.trim(), quantity: scanForm.quantity, idempotency_key: idempotencyKey('SCAN'),
    } };
  }
  const request = pendingScan.value;
  scanBusy.value = true;
  try {
    await scanPackagingItemApi(request.huId, request.body);
    pendingScan.value = undefined;
    scanForm.code = '';
    message.success(tip('scanAccepted'));
    await load();
  } catch (error) {
    const failure = error as { code?: number; response?: { status?: number; data?: { code?: number } } };
    const code = Number(failure.response?.data?.code ?? failure.response?.status ?? failure.code);
    // Only a definitive client/business rejection clears the request. Timeouts
    // and server errors keep the original key/payload for an explicit retry.
    if ([400, 401, 403, 404, 409, 422].includes(code)) pendingScan.value = undefined;
    throw error;
  } finally { scanBusy.value = false; }
}

const historyColumns = computed(() => {
  const columns = [{ title: $t('packaging.history.time'), dataIndex: 'created_time' }];
  if (historyKind.value === 'SCAN') return [...columns,
    { title: $t('packaging.history.scannedCode'), dataIndex: 'scanned_code' },
    { title: $t('packaging.history.scanType'), dataIndex: 'scan_type',
      customRender: ({ text }: { text: string }) => statusText('scanType', text) },
    { title: $t('packaging.history.quantity'), dataIndex: 'quantity' },
    { title: $t('packaging.history.operator'), dataIndex: 'scanned_by',
      customRender: ({ text }: { text?: number | null }) => text ?? '-' }];
  if (historyKind.value === 'REWORK') return [...columns,
    { title: $t('packaging.rework.reason'), dataIndex: 'reason' },
    { title: $t('packaging.rework.instructions'), dataIndex: 'instructions' },
    { title: $t('packaging.rework.source'), dataIndex: 'failed_inspection_id' },
    { title: $t('packaging.rework.reinspection'), dataIndex: 'reinspection_id' }];
  if (historyKind.value === 'LABEL') return [...columns,
    { title: $t('packaging.field.labelTemplate'), dataIndex: 'template_code' },
    { title: $t('packaging.history.copies'), dataIndex: 'copies' },
    { title: $t('packaging.history.reason'), dataIndex: 'reason' }];
  return [...columns, { title: historyKind.value === 'WEIGHT' ? $t('packaging.field.weightResult') : $t('packaging.field.status'), dataIndex: 'result',
    customRender: ({ text }: { text: string }) => historyKind.value === 'WEIGHT' ? statusText('weightStatus', text) : statusText('inspectionStatus', text) },
    ...(historyKind.value === 'WEIGHT'
      ? [{ title: $t('packaging.field.grossWeight'), dataIndex: 'gross_weight' }, { title: $t('packaging.history.netWeight'), dataIndex: 'net_weight' }]
      : [{ title: $t('packaging.history.notes'), dataIndex: 'notes' }])];
});

async function loadHistory() {
  if (!historyHu.value) return;
  const request = ++historyRequest;
  historyRows.value = [];
  historyTotal.value = 0;
  historyLoading.value = true;
  try {
    const data = await getPackagingHistoryApi(historyHu.value.id, { kind: historyKind.value, page: historyPage.value, size: 20 });
    if (request === historyRequest) { historyRows.value = data.items; historyTotal.value = data.total; }
  } finally { if (request === historyRequest) historyLoading.value = false; }
}

async function openHistory(hu: HandlingUnit) {
  historyHu.value = hu;
  historyPage.value = 1;
  historyRows.value = [];
  historyTotal.value = 0;
  historyOpen.value = true;
  await loadHistory();
}

async function weigh() {
  if (actionBusy.value || !currentHu.value || !weightForm.gross_weight) return message.warning($t('packaging.tips.required'));
  actionBusy.value = true;
  try {
    await recordPackagingWeightApi(currentHu.value.id, {
      gross_weight: weightForm.gross_weight,
      tare_weight: weightForm.tare_weight ?? 0,
      idempotency_key: idempotencyKey('WEIGHT'),
    });
    message.success(tip('weightRecorded'));
    await load();
  } finally { actionBusy.value = false; }
}

async function seal() {
  if (actionBusy.value || !currentHu.value) return;
  actionBusy.value = true;
  try {
    await sealHandlingUnitApi(currentHu.value.id, {});
    message.success(tip('huSealed'));
    await load();
  } finally { actionBusy.value = false; }
}

async function inspect(result: 'FAIL' | 'PASS') {
  if (actionBusy.value || !currentHu.value) return;
  if (result === 'FAIL' && !inspectionNotes.value.trim()) return message.warning(tip('inspectionNotesRequired'));
  actionBusy.value = true;
  try {
    await inspectHandlingUnitApi(currentHu.value.id, {
      notes: inspectionNotes.value.trim() || undefined,
      appearance_passed: result === 'PASS',
      idempotency_key: idempotencyKey('INSPECTION'),
      label_passed: result === 'PASS',
      quantity_passed: result === 'PASS',
      result,
    });
    message.success(tip('inspectionCompleted'));
    await load();
  } finally { actionBusy.value = false; }
}

async function printLabel(hu: HandlingUnit) {
  labelDocument.value = await getPackagingLabelDocumentApi(hu.id);
  labelHuId.value = hu.id;
  printRequestKey.value = idempotencyKey('LABEL');
  printReason.value = '';
  labelOpen.value = true;
}

async function confirmPrint() {
  if (printing.value || !labelHuId.value || !labelElement.value) return;
  // Clone label markup before awaiting the audit request so closing/rerendering cannot invalidate it.
  const clonedLabel = labelElement.value.cloneNode(true);
  const templateCode = labelDocument.value?.template_code || 'FG-CARTON-V1';
  // Open during the user gesture, before awaiting the audit request.
  const popup = window.open('', '_blank', 'width=700,height=700');
  if (!popup) return message.warning(tip('popupBlocked'));
  popup.opener = null;
  printing.value = true;
  try {
    await printPackagingLabelApi(labelHuId.value, {
      copies: 1, idempotency_key: printRequestKey.value, template_code: templateCode,
      expected_version: labelDocument.value?.version,
      reason: printReason.value || undefined,
    });
    await nextTick();
    const style = popup.document.createElement('style');
    style.textContent = '@page{size:A6;margin:8mm}body{font:14px sans-serif;color:#000}h2{font-size:18px}p{margin:6px 0;overflow-wrap:anywhere}svg{display:block}';
    popup.document.head.append(style);
    popup.document.body.append(clonedLabel);
    await popup.document.fonts.ready;
    popup.focus();
    popup.print();
    message.info(tip('printRequested'));
    labelOpen.value = false;
  } catch (error) {
    popup.close();
    throw error;
  } finally { printing.value = false; }
}

async function changeTaskPage(pagination: { current?: number; pageSize?: number }) {
  taskPage.value = pagination.current || 1;
  taskSize.value = pagination.pageSize || 20;
  await load();
}

async function releaseToStock() {
  if (!currentTask.value) return;
  await releasePackagingToStockApi(currentTask.value.id);
  message.success(tip('releasedToStock'));
  await load();
}

onMounted(load);
</script>

<template>
  <Page :title="$t('packaging.title')" :description="$t('packaging.subtitle')" auto-content-height>
    <a-alert v-if="pendingScan" type="warning" class="mb-3" :message="tip('scanPending')" :description="`${pendingScan.body.code} × ${pendingScan.body.quantity} · HU ID: ${pendingScan.huId}`">
      <template #action><a-button :loading="scanBusy" @click="scan">{{ $t('packaging.action.retryScan') }}</a-button></template>
    </a-alert>
    <div class="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <a-card size="small"><a-statistic :title="$t('packaging.dashboard.draft')" :value="dashboard?.draft_tasks || 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('packaging.dashboard.active')" :value="dashboard?.active_tasks || 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('packaging.dashboard.packed')" :value="dashboard?.packed_tasks || 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('packaging.dashboard.released')" :value="dashboard?.released_tasks || 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('packaging.dashboard.openHu')" :value="dashboard?.open_handling_units || 0" /></a-card>
      <a-card size="small"><a-statistic :title="$t('packaging.dashboard.heldHu')" :value="dashboard?.held_handling_units || 0" /></a-card>
    </div>

    <a-card class="mb-3" size="small">
      <div class="flex flex-wrap items-center gap-3">
        <strong>{{ $t('packaging.lookup.title') }}</strong>
        <a-input v-model:value="lookupCode" class="min-w-64 flex-1" :maxlength="120" :placeholder="$t('packaging.lookup.placeholder')" :disabled="lookupBusy || !!pendingScan" @press-enter="locateHu" />
        <a-button :loading="lookupBusy" :disabled="!!pendingScan" @click="locateHu">{{ $t('packaging.lookup.action') }}</a-button>
      </div>
    </a-card>
    <a-tabs v-model:active-key="activeTab">
      <template #rightExtra><a-button :loading="loading" @click="load">{{ $t('packaging.action.refresh') }}</a-button></template>
      <a-tab-pane key="workbench" :tab="$t('packaging.tab.workbench')">
        <a-empty v-if="!currentTask" :description="$t('packaging.placeholder.selectTask')" />
        <template v-else>
          <a-card class="mb-3" size="small">
            <div class="flex flex-wrap items-center gap-3">
              <strong>{{ currentTask.task_no }}</strong><a-tag>{{ statusText('taskStatus', currentTask.status) }}</a-tag>
              <span>{{ $t('packaging.field.packedQuantity') }}: {{ currentTask.packed_quantity }} / {{ currentTask.planned_quantity }}</span>
              <span>{{ $t('packaging.field.lotId') }}: {{ currentTask.lot_id || '-' }}</span>
              <a-button type="primary" :disabled="!['RELEASED', 'IN_PROGRESS'].includes(currentTask.status)" @click="createHu">{{ $t('packaging.action.createHu') }}</a-button>
              <a-button type="primary" ghost :disabled="currentTask.status !== 'PACKED'" @click="releaseToStock">{{ $t('packaging.action.stock') }}</a-button>
            </div>
          </a-card>
          <div class="grid gap-3 xl:grid-cols-[320px_1fr]">
            <a-card :title="$t('packaging.field.huCode')" size="small">
              <a-list :data-source="currentTask.handling_units" bordered>
                <template #renderItem="{ item }">
                  <a-list-item class="cursor-pointer" :class="{ 'bg-primary/10': selectedHuId === item.id }" @click="selectedHuId = item.id">
                    <a-list-item-meta :title="item.hu_code" :description="`${item.quantity} / ${item.capacity}`" />
                    <a-tag>{{ statusText('huStatus', item.status) }}</a-tag>
                  </a-list-item>
                </template>
              </a-list>
            </a-card>
            <a-card v-if="currentHu" :title="currentHu.hu_code" size="small">
              <a-alert v-if="currentHu.hu_type === 'PALLET'" class="mb-3" type="info" :message="$t('sales.pallet.packagingTip')" />
              <div class="mb-4 flex flex-wrap gap-2">
                <a-input v-model:value="scanForm.code" class="min-w-64 flex-1" autofocus :placeholder="$t('packaging.placeholder.scan')" :disabled="currentHu.status !== 'OPEN' || !!pendingScan" @press-enter="scan" />
                <a-input-number v-model:value="scanForm.quantity" :min="0.000001" :disabled="currentHu.status !== 'OPEN' || !!pendingScan" />
                <a-button type="primary" :loading="scanBusy" :disabled="currentHu.status !== 'OPEN' || !!pendingScan" @click="scan">{{ $t('packaging.action.scan') }}</a-button>
              </div>
              <div class="mb-4 flex flex-wrap items-center gap-2">
                <span>{{ $t('packaging.field.grossWeight') }}</span><a-input-number v-model:value="weightForm.gross_weight" :min="0.000001" />
                <span>{{ $t('packaging.field.tareWeight') }}</span><a-input-number v-model:value="weightForm.tare_weight" :min="0" />
                <a-button :disabled="currentHu.status !== 'OPEN' || actionBusy" :loading="actionBusy" @click="weigh">{{ $t('packaging.action.weight') }}</a-button>
                <a-button type="primary" :disabled="currentHu.status !== 'OPEN' || actionBusy" :loading="actionBusy" @click="seal">{{ $t('packaging.action.seal') }}</a-button>
                <a-button type="primary" :disabled="currentHu.status !== 'SEALED' || actionBusy" :loading="actionBusy" @click="inspect('PASS')">{{ $t('packaging.action.inspectPass') }}</a-button>
                <a-button danger :disabled="currentHu.status !== 'SEALED' || actionBusy" :loading="actionBusy" @click="inspect('FAIL')">{{ $t('packaging.action.inspectFail') }}</a-button>
                <a-button :disabled="currentHu.hu_type === 'PALLET' || !['SEALED', 'RELEASED', 'STORED'].includes(currentHu.status)" @click="printLabel(currentHu)">{{ $t('packaging.action.print') }}</a-button>
              </div>
              <a-input v-model:value="inspectionNotes" :maxlength="2000" class="mb-3" :placeholder="$t('packaging.rework.inspectionNotes')" />
              <a-button v-if="currentHu.status === 'QUALITY_HOLD'" class="mb-3 mr-2" @click="openRework(currentHu)">{{ $t('packaging.rework.start') }}</a-button>
              <a-button class="mb-3" @click="openHistory(currentHu)">{{ $t('packaging.history.title') }}</a-button>
              <a-descriptions class="mb-3" bordered size="small" :column="3">
                <a-descriptions-item :label="$t('packaging.field.status')">{{ statusText('huStatus', currentHu.status) }}</a-descriptions-item>
                <a-descriptions-item :label="$t('packaging.field.quantity')">{{ currentHu.quantity }} / {{ currentHu.capacity }}</a-descriptions-item>
                <a-descriptions-item :label="$t('packaging.field.weightResult')">{{ statusText('weightStatus', currentHu.weight_result) }}</a-descriptions-item>
              </a-descriptions>
              <a-table :data-source="currentHu.contents" row-key="id" size="small" :pagination="false">
                <a-table-column :title="$t('packaging.field.scanCode')" data-index="scanned_code" />
                <a-table-column :title="$t('packaging.field.status')" data-index="scan_type" :custom-render="({ text }: { text: string }) => statusText('scanType', text)" />
                <a-table-column :title="$t('packaging.field.quantity')" data-index="quantity" />
                <a-table-column :title="$t('packaging.field.lotId')" data-index="lot_id" />
              </a-table>
            </a-card>
          </div>
        </template>
      </a-tab-pane>

      <a-tab-pane key="task" :tab="$t('packaging.tab.task')">
        <a-card :loading="loading"><template #extra><a-button type="primary" @click="taskModalOpen = true">{{ $t('packaging.action.createTask') }}</a-button></template>
          <a-table :data-source="tasks" row-key="id" :pagination="{ current: taskPage, pageSize: taskSize, total: taskTotal, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100] }" @change="changeTaskPage">
            <template #bodyCell="{ column, record }"><template v-if="column.key === 'status'"><a-tag>{{ statusText('taskStatus', record.status) }}</a-tag></template><template v-else-if="column.key === 'quantity'">{{ record.packed_quantity }} / {{ record.planned_quantity }}</template><template v-else-if="column.key === 'action'"><a-space><a-button v-if="record.status === 'DRAFT'" type="link" @click="releaseTask(record)">{{ $t('packaging.action.release') }}</a-button><a-button v-if="record.status === 'RELEASED'" type="link" @click="startTask(record)">{{ $t('packaging.action.start') }}</a-button><a-button type="link" @click="selectTask(record)">{{ $t('packaging.action.select') }}</a-button></a-space></template></template>
            <a-table-column :title="$t('packaging.field.taskNo')" data-index="task_no" /><a-table-column :title="$t('packaging.field.reportId')" data-index="production_report_id" /><a-table-column :title="$t('packaging.field.materialId')" data-index="material_id" /><a-table-column :title="$t('packaging.field.packedQuantity')" key="quantity" /><a-table-column :title="$t('packaging.field.status')" key="status" /><a-table-column :title="$t('packaging.action.select')" key="action" />
          </a-table>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="spec" :tab="$t('packaging.tab.spec')">
        <a-card :loading="loading"><template #extra><a-button type="primary" @click="specModalOpen = true">{{ $t('packaging.action.createSpec') }}</a-button></template>
          <a-table :data-source="specifications" row-key="id"><a-table-column :title="$t('packaging.field.specCode')" data-index="spec_code" /><a-table-column :title="$t('packaging.field.specName')" data-index="spec_name" /><a-table-column :title="$t('packaging.field.materialId')" data-index="material_id" /><a-table-column :title="$t('packaging.field.unitsPerCarton')" data-index="units_per_carton" /><a-table-column :title="$t('packaging.field.version')" data-index="version" /><a-table-column :title="$t('packaging.field.status')" data-index="status" :custom-render="({ text }: { text: string }) => statusText('specStatus', text)" /></a-table>
        </a-card>
      </a-tab-pane>
    </a-tabs>

    <a-modal v-model:open="reworkOpen" :title="$t('packaging.rework.start')" :confirm-loading="reworkSaving" @ok="submitRework">
      <a-alert class="mb-3" type="warning" :message="$t('packaging.rework.scope')" />
      <a-form layout="vertical">
        <a-form-item :label="$t('packaging.rework.reason')" required><a-textarea v-model:value="reworkForm.reason" :maxlength="500" /></a-form-item>
        <a-form-item :label="$t('packaging.rework.instructions')" required><a-textarea v-model:value="reworkForm.instructions" :maxlength="2000" /></a-form-item>
      </a-form>
    </a-modal>
    <a-modal v-model:open="historyOpen" :title="`${$t('packaging.history.title')} · ${historyHu?.hu_code || ''}`" :footer="null" width="850px">
      <a-select v-model:value="historyKind" class="mb-3 w-48" :options="(['SCAN', 'WEIGHT', 'INSPECTION', 'LABEL', 'REWORK'] as const).map(value => ({ value, label: $t(`packaging.history.${value}`) }))" @change="historyPage = 1; loadHistory()" />
      <a-alert v-if="historyKind === 'LABEL'" class="mb-3" type="info" :message="tip('printRequested')" />
      <a-table :data-source="historyRows" :columns="historyColumns" :loading="historyLoading" row-key="id" :pagination="{ current: historyPage, pageSize: 20, total: historyTotal, showSizeChanger: false }" @change="(p: { current?: number }) => { historyPage = p.current || 1; loadHistory(); }" />
    </a-modal>
    <a-modal v-model:open="labelOpen" :title="$t('packaging.action.print')" :confirm-loading="printing" :closable="!printing" :mask-closable="!printing" :cancel-button-props="{ disabled: printing }" @ok="confirmPrint">
      <a-alert type="info" :message="tip('printRequested')" class="mb-3" />
      <div v-if="labelDocument" ref="labelElement">
        <h2>{{ labelDocument.material_code }} · {{ labelDocument.material_name }}</h2>
        <QRCode :value="labelDocument.hu_code" color="#000000" bg-color="#ffffff" type="svg" :size="160" :bordered="false" />
        <p>{{ $t('packaging.field.huCode') }}: {{ labelDocument.hu_code }}</p>
        <p>{{ $t('packaging.field.quantity') }}: {{ labelDocument.quantity }} {{ labelDocument.unit }}</p>
        <p>{{ $t('packaging.field.workOrder') }}: {{ labelDocument.work_order_no }}</p>
        <p v-for="item in labelDocument.contents" :key="item.id">{{ item.scanned_code }} × {{ item.quantity }}</p>
        <div v-for="lot in labelDocument.lots" :key="lot.lot_no">
          <p>{{ lot.lot_no }}</p>
          <p>{{ $t('packaging.field.productionDate') }}: {{ lot.production_date || '-' }}</p>
          <p>{{ $t('packaging.field.expiryDate') }}: {{ lot.expiry_date || '-' }}</p>
        </div>
        <p>{{ labelDocument.template_code }}</p>
      </div>
      <a-input v-model:value="printReason" :placeholder="$t('packaging.field.printReason')" :maxlength="500" class="mt-3" />
    </a-modal>
    <a-modal v-model:open="specModalOpen" :title="$t('packaging.action.createSpec')" :confirm-loading="saving" @ok="createSpec"><a-form layout="vertical"><a-form-item :label="$t('packaging.field.specCode')" required><a-input v-model:value="specForm.spec_code" /></a-form-item><a-form-item :label="$t('packaging.field.specName')" required><a-input v-model:value="specForm.spec_name" /></a-form-item><a-form-item :label="$t('packaging.field.materialId')" required><a-input-number v-model:value="specForm.material_id" :min="1" class="w-full" /></a-form-item><a-form-item :label="$t('packaging.field.unitsPerCarton')" required><a-input-number v-model:value="specForm.units_per_carton" :min="0.000001" class="w-full" /></a-form-item><a-form-item :label="$t('packaging.field.version')"><a-input v-model:value="specForm.version" /></a-form-item><a-form-item :label="$t('packaging.field.labelTemplate')"><a-input v-model:value="specForm.label_template_code" /></a-form-item><a-form-item :label="$t('packaging.field.weightRequired')"><a-switch v-model:checked="specForm.require_weight_check" /></a-form-item><template v-if="specForm.require_weight_check"><a-form-item :label="$t('packaging.field.targetWeight')" required><a-input-number v-model:value="specForm.target_gross_weight" :min="0.000001" class="w-full" /></a-form-item><a-form-item :label="$t('packaging.field.tolerance')" required><a-input-number v-model:value="specForm.weight_tolerance" :min="0" class="w-full" /></a-form-item></template></a-form></a-modal>
    <a-modal v-model:open="taskModalOpen" :title="$t('packaging.action.createTask')" :confirm-loading="saving" @ok="createTask"><a-form layout="vertical"><a-form-item :label="$t('packaging.field.reportId')" required><a-input-number v-model:value="taskForm.production_report_id" :min="1" class="w-full" /></a-form-item><a-form-item :label="$t('packaging.field.specification')" required><a-select v-model:value="taskForm.specification_id" :options="activeSpecs.map(item => ({ label: `${item.spec_code} · ${item.spec_name} · ${item.units_per_carton}`, value: item.id }))" /></a-form-item><a-form-item :label="$t('packaging.field.plannedQuantity')" required><a-input-number v-model:value="taskForm.planned_quantity" :min="0.000001" class="w-full" /></a-form-item></a-form></a-modal>
  </Page>
</template>
