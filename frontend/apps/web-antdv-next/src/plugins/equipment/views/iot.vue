<script lang="ts" setup>
import type { IotEndpoint, IotOeeReconciliation, IotRawEvent } from '../api/iot';

import { onMounted, reactive, ref } from 'vue';

import { message } from 'antdv-next';

import {
  confirmOeeReconciliationApi,
  createIotEndpointApi,
  createOeeReconciliationApi,
  getIotEndpointsApi,
  getIotEventsApi,
  getOeeReconciliationsApi,
  ingestIotEventApi,
  replayIotEventApi,
} from '../api/iot';

const subTab = ref('endpoints');
const loading = ref(false);
const busy = ref(false);

const endpoints = ref<IotEndpoint[]>([]);
const events = ref<IotRawEvent[]>([]);
const reconciliations = ref<IotOeeReconciliation[]>([]);

const epVisible = ref(false);
const ingestVisible = ref(false);
const recVisible = ref(false);
const confirmVisible = ref(false);
const activeRec = ref<IotOeeReconciliation>();

const epForm = reactive({
  endpoint_name: '',
  equipment_id: undefined as number | undefined,
  device_type: 'PLC_COUNTER',
  protocol: 'HTTP_WEBHOOK',
  counter_mode: 'CUMULATIVE',
  scale_factor: 1,
  value_key: 'count',
});

const ingestForm = reactive({
  endpoint_id: undefined as number | undefined,
  source_event_id: '',
  event_type: 'COUNT',
  work_order_id: undefined as number | undefined,
  value: 100,
});

const recForm = reactive({
  equipment_id: undefined as number | undefined,
  work_order_id: undefined as number | undefined,
});

const confirmForm = reactive({
  reconciliation_reason: '',
});

const epColumns = [
  { title: '采集点编码', dataIndex: 'endpoint_code', key: 'endpoint_code', width: 170 },
  { title: '名称', dataIndex: 'endpoint_name', key: 'endpoint_name' },
  { title: '设备ID', dataIndex: 'equipment_id', key: 'equipment_id', width: 85 },
  { title: '类型', dataIndex: 'device_type', key: 'device_type', width: 145 },
  { title: '计数模式', dataIndex: 'counter_mode', key: 'counter_mode', width: 115 },
  { title: '比例因子', dataIndex: 'scale_factor', key: 'scale_factor', width: 95 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 90 },
];

const eventColumns = [
  { title: '来源事件ID', dataIndex: 'source_event_id', key: 'source_event_id', width: 165 },
  { title: '类型', dataIndex: 'event_type', key: 'event_type', width: 95 },
  { title: '设备时间', dataIndex: 'device_time', key: 'device_time', width: 165 },
  { title: '映射值 / 增量', key: 'val', width: 140 },
  { title: '异常标记', key: 'flags', width: 200 },
  { title: '重放次数', dataIndex: 'replay_count', key: 'replay_count', width: 85 },
  { title: '操作', key: 'action', width: 80 },
];

const recColumns = [
  { title: '对账单号', dataIndex: 'reconcile_no', key: 'reconcile_no', width: 165 },
  { title: '设备/工单', key: 'ref', width: 130 },
  { title: '设备原始计数', dataIndex: 'device_raw_count', key: 'device_raw_count', width: 115 },
  { title: '人工良品/不良', key: 'manual', width: 130 },
  { title: '差异量', dataIndex: 'variance_quantity', key: 'variance_quantity', width: 95 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 155 },
  { title: '差异说明', dataIndex: 'reconciliation_reason', key: 'reconciliation_reason' },
  { title: '操作', key: 'action', width: 85 },
];

async function loadAll() {
  loading.value = true;
  try {
    const res = await Promise.allSettled([
      getIotEndpointsApi(),
      getIotEventsApi(),
      getOeeReconciliationsApi(),
    ]);
    if (res[0]?.status === 'fulfilled') endpoints.value = res[0].value;
    if (res[1]?.status === 'fulfilled') events.value = res[1].value;
    if (res[2]?.status === 'fulfilled') reconciliations.value = res[2].value;
  } finally {
    loading.value = false;
  }
}

async function handleCreateEndpoint() {
  if (!epForm.endpoint_name.trim() || !epForm.equipment_id) {
    return message.warning('请填写采集点名称与设备 ID');
  }
  busy.value = true;
  try {
    await createIotEndpointApi({
      endpoint_name: epForm.endpoint_name.trim(),
      equipment_id: epForm.equipment_id,
      device_type: epForm.device_type,
      protocol: epForm.protocol,
      counter_mode: epForm.counter_mode,
      scale_factor: epForm.scale_factor,
      field_mapping: { value_key: epForm.value_key || 'value', event_type_key: 'event_type', unit_key: 'unit' },
    });
    epVisible.value = false;
    await loadAll();
    message.success('采集点映射已创建');
  } finally {
    busy.value = false;
  }
}

async function handleIngest() {
  if (!ingestForm.endpoint_id || !ingestForm.source_event_id.trim()) {
    return message.warning('请选择采集点并填写唯一来源事件 ID');
  }
  const ep = endpoints.value.find((e) => e.id === ingestForm.endpoint_id);
  const valKey = ep?.field_mapping?.value_key || 'value';
  busy.value = true;
  try {
    const res = await ingestIotEventApi({
      endpoint_id: ingestForm.endpoint_id,
      source_event_id: ingestForm.source_event_id.trim(),
      event_type: ingestForm.event_type,
      device_time: new Date().toISOString(),
      work_order_id: ingestForm.work_order_id || undefined,
      raw_payload: { [valKey]: ingestForm.value, event_type: ingestForm.event_type },
    });
    ingestVisible.value = false;
    await loadAll();
    message.success(res.duplicate_ignored ? '重复事件已幂等忽略' : '模拟设备事件已接入');
  } finally {
    busy.value = false;
  }
}

const replayingId = ref<number | null>(null);

async function handleReplay(ev: IotRawEvent) {
  if (replayingId.value !== null) return;
  replayingId.value = ev.id;
  try {
    await replayIotEventApi(ev.id);
    await loadAll();
    message.success('事件已安全重放');
  } finally {
    replayingId.value = null;
  }
}

async function handleCreateRec() {
  if (!recForm.equipment_id || !recForm.work_order_id) {
    return message.warning('请填写设备 ID 与工单 ID');
  }
  busy.value = true;
  try {
    const now = new Date();
    const start = new Date(now.getTime() - 24 * 3600 * 1000);
    await createOeeReconciliationApi({
      equipment_id: recForm.equipment_id,
      work_order_id: recForm.work_order_id,
      period_start: start.toISOString(),
      period_end: now.toISOString(),
    });
    recVisible.value = false;
    await loadAll();
    message.success('设备采集与人工报工 OEE 对账单已生成');
  } finally {
    busy.value = false;
  }
}

function openConfirm(rec: IotOeeReconciliation) {
  activeRec.value = rec;
  confirmForm.reconciliation_reason = '';
  confirmVisible.value = true;
}

async function handleConfirm() {
  if (!activeRec.value) return;
  busy.value = true;
  try {
    await confirmOeeReconciliationApi(activeRec.value.id, {
      reconciliation_reason: confirmForm.reconciliation_reason.trim() || undefined,
    });
    confirmVisible.value = false;
    await loadAll();
    message.success('OEE 对账已确认');
  } finally {
    busy.value = false;
  }
}

onMounted(loadAll);
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex gap-2">
        <a-button type="primary" @click="epVisible = true">新增采集点</a-button>
        <a-button @click="ingestVisible = true">模拟设备/电子秤上报</a-button>
        <a-button @click="recVisible = true">生成 OEE 对账单</a-button>
        <a-button @click="loadAll">刷新</a-button>
      </div>
      <a-tag color="blue">双时间戳 + 幂等重放 + 计数器重置/乱序/补发识别 · 设备计数不等同合格报工</a-tag>
    </div>

    <a-tabs v-model:active-key="subTab">
      <a-tab-pane key="endpoints" tab="采集点与字段映射">
        <a-table :loading="loading" :columns="epColumns" :data-source="endpoints" row-key="id" size="small" :pagination="{ pageSize: 10 }" />
      </a-tab-pane>

      <a-tab-pane key="events" tab="设备原始事件流（幂等/重放）">
        <a-table :loading="loading" :columns="eventColumns" :data-source="events" row-key="id" size="small" :pagination="{ pageSize: 10 }">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'val'">
              {{ record.mapped_value }} / Δ{{ record.delta_value }} {{ record.unit }}
            </template>
            <template v-else-if="column.key === 'flags'">
              <a-space size="small">
                <a-tag v-if="record.counter_reset_detected" color="purple">计数器重置</a-tag>
                <a-tag v-if="record.out_of_order" color="orange">乱序</a-tag>
                <a-tag v-if="record.late_arrival" color="blue">断线补发</a-tag>
                <a-tag v-if="!record.counter_reset_detected && !record.out_of_order && !record.late_arrival" color="green">正常</a-tag>
              </a-space>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-button size="small" type="link" :loading="replayingId === record.id" :disabled="replayingId !== null" @click="handleReplay(record as IotRawEvent)">重放</a-button>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="reconcile" tab="设备计数 vs 人工报工 OEE 对账">
        <a-table :loading="loading" :columns="recColumns" :data-source="reconciliations" row-key="id" size="small" :pagination="{ pageSize: 10 }">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'ref'">EQ#{{ record.equipment_id }} / WO#{{ record.work_order_id }}</template>
            <template v-else-if="column.key === 'manual'">{{ record.manual_good_quantity }} / {{ record.manual_scrap_quantity }}</template>
            <template v-else-if="column.key === 'status'">
              <a-tag :color="record.status === 'PENDING_REVIEW' ? 'orange' : 'green'">{{ record.status }}</a-tag>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-button v-if="record.status === 'PENDING_REVIEW'" size="small" type="link" @click="openConfirm(record as IotOeeReconciliation)">
                确认
              </a-button>
            </template>
          </template>
        </a-table>
      </a-tab-pane>
    </a-tabs>

    <a-modal v-model:open="epVisible" title="新增设备/电子秤采集点" :confirm-loading="busy" @ok="handleCreateEndpoint">
      <a-form layout="vertical">
        <a-form-item label="采集点名称" required><a-input v-model:value="epForm.endpoint_name" /></a-form-item>
        <a-form-item label="绑定设备 ID" required><a-input-number v-model:value="epForm.equipment_id" class="w-full" :min="1" /></a-form-item>
        <a-row :gutter="12">
          <a-col :span="12">
            <a-form-item label="设备类型">
              <a-select v-model:value="epForm.device_type" :options="[{ label: 'PLC计数器', value: 'PLC_COUNTER' }, { label: '电子秤', value: 'ELECTRONIC_SCALE' }, { label: '产线状态', value: 'LINE_STATUS' }]" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="计数模式">
              <a-select v-model:value="epForm.counter_mode" :options="[{ label: '累计(CUMULATIVE)', value: 'CUMULATIVE' }, { label: '增量(DELTA)', value: 'DELTA' }, { label: '快照(SNAPSHOT)', value: 'SNAPSHOT' }]" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="原始数值字段名"><a-input v-model:value="epForm.value_key" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="换算倍率"><a-input-number v-model:value="epForm.scale_factor" class="w-full" :min="0.000001" /></a-form-item></a-col>
        </a-row>
      </a-form>
    </a-modal>

    <a-modal v-model:open="ingestVisible" title="模拟设备/电子秤事件上报" :confirm-loading="busy" @ok="handleIngest">
      <a-form layout="vertical">
        <a-form-item label="采集点" required>
          <a-select v-model:value="ingestForm.endpoint_id" :options="endpoints.map((e) => ({ value: e.id, label: `${e.endpoint_code} · ${e.endpoint_name}` }))" />
        </a-form-item>
        <a-form-item label="唯一来源事件 ID（幂等键）" required><a-input v-model:value="ingestForm.source_event_id" /></a-form-item>
        <a-row :gutter="12">
          <a-col :span="12">
            <a-form-item label="事件类型">
              <a-select v-model:value="ingestForm.event_type" :options="[{ label: 'COUNT', value: 'COUNT' }, { label: 'WEIGHT', value: 'WEIGHT' }, { label: 'DOWNTIME', value: 'DOWNTIME' }]" />
            </a-form-item>
          </a-col>
          <a-col :span="12"><a-form-item label="上报数值"><a-input-number v-model:value="ingestForm.value" class="w-full" /></a-form-item></a-col>
        </a-row>
        <a-form-item label="关联工单 ID（可选）"><a-input-number v-model:value="ingestForm.work_order_id" class="w-full" :min="1" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="recVisible" title="生成设备与人工 OEE 对账单" :confirm-loading="busy" @ok="handleCreateRec">
      <a-form layout="vertical">
        <a-form-item label="设备 ID" required><a-input-number v-model:value="recForm.equipment_id" class="w-full" :min="1" /></a-form-item>
        <a-form-item label="工单 ID" required><a-input-number v-model:value="recForm.work_order_id" class="w-full" :min="1" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="confirmVisible" title="确认 OEE 对账结果" :confirm-loading="busy" @ok="handleConfirm">
      <a-form layout="vertical">
        <a-form-item label="差异说明（存在差异时必填）"><a-textarea v-model:value="confirmForm.reconciliation_reason" :rows="3" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
