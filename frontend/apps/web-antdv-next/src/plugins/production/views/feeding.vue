<script lang="ts" setup>
import type {
  FeederSlot,
  FeedingPrecheckResult,
  FeedingTransaction,
  StationFeeding,
  WorkstationFeedingBoard,
} from '../api/feeding';

import { computed, onMounted, ref } from 'vue';
import { message } from 'antdv-next';

import {
  adjustFeedingApi,
  createFeederSlotApi,
  getFeederSlotsApi,
  getFeedingTransactionsApi,
  getStationFeedingsApi,
  getWorkstationFeedingBoardApi,
  loadFeedingApi,
  precheckFeedingApi,
  spliceFeedingApi,
  transferFeedingApi,
  unloadFeedingApi,
} from '../api/feeding';

const activeSubTab = ref('terminal');
const loading = ref(false);
const saving = ref(false);

const slots = ref<FeederSlot[]>([]);
const feedings = ref<StationFeeding[]>([]);
const transactions = ref<FeedingTransaction[]>([]);
const board = ref<WorkstationFeedingBoard | null>(null);
const selectedWorkstationId = ref<number | undefined>(undefined);
const filterBarcode = ref('');
const filterWorkOrderId = ref<number | undefined>(undefined);

const precheckResult = ref<FeedingPrecheckResult | null>(null);
const loadForm = ref<Record<string, any>>({
  workstation_id: undefined,
  feeder_slot_id: undefined,
  work_order_id: undefined,
  work_order_operation_id: undefined,
  requirement_id: undefined,
  material_id: undefined,
  source_mode: 'ISSUE_LINE',
  loaded_quantity: 100,
  issue_line_id: undefined,
  line_side_location_id: undefined,
  lot_no: '',
  carrier_barcode: '',
  substitute_approval_id: undefined,
});

const slotModalOpen = ref(false);
const slotForm = ref<Record<string, any>>({
  workstation_id: undefined,
  slot_code: '',
  slot_name: '',
  equipment_id: undefined,
  allowed_material_id: undefined,
  allow_multiple_lots: true,
  shortage_policy: 'STRICT',
  low_stock_threshold: 0,
});

const actionModalOpen = ref(false);
const actionKind = ref<'adjust' | 'splice' | 'transfer' | 'unload'>('unload');
const activeTarget = ref<StationFeeding | null>(null);
const actionForm = ref<Record<string, any>>({});

const statusColorMap: Record<string, string> = {
  ACTIVE: 'green',
  QUEUED: 'blue',
  DEPLETED: 'default',
  UNLOADED: 'orange',
  DISABLED: 'red',
};

const slotColumns = [
  { title: '工位', dataIndex: 'workstation_code', key: 'workstation_code' },
  { title: '料槽编码', dataIndex: 'slot_code', key: 'slot_code' },
  { title: '料槽名称', dataIndex: 'slot_name', key: 'slot_name' },
  { title: '限定物料', dataIndex: 'allowed_material_code', key: 'allowed_material_code' },
  { title: '缺料策略', dataIndex: 'shortage_policy', key: 'shortage_policy' },
  { title: '低料阈值', dataIndex: 'low_stock_threshold', key: 'low_stock_threshold' },
  { title: '在机余量', dataIndex: 'active_remaining_total', key: 'active_remaining_total' },
  { title: '排队卷数', dataIndex: 'queued_count', key: 'queued_count' },
  { title: '状态', dataIndex: 'status', key: 'status' },
];

const feedingColumns = [
  { title: '挂料单号', dataIndex: 'feeding_no', key: 'feeding_no' },
  { title: '料槽', dataIndex: 'slot_code', key: 'slot_code' },
  { title: '工单 / 工序', key: 'wo_op' },
  { title: '物料', key: 'material' },
  { title: '来源', dataIndex: 'source_mode', key: 'source_mode' },
  { title: '批次 / 条码', key: 'lot_bc' },
  { title: '挂入 / 已耗 / 剩余', key: 'qty' },
  { title: '预计可产', dataIndex: 'estimated_producible_qty', key: 'estimated_producible_qty' },
  { title: '状态', dataIndex: 'status', key: 'status' },
  { title: '操作', key: 'action' },
];

const txColumns = [
  { title: '流水号', dataIndex: 'tx_no', key: 'tx_no' },
  { title: '挂料单号', dataIndex: 'feeding_no', key: 'feeding_no' },
  { title: '类型', dataIndex: 'tx_type', key: 'tx_type' },
  { title: '物料', dataIndex: 'material_code', key: 'material_code' },
  { title: '批号', dataIndex: 'lot_no', key: 'lot_no' },
  { title: '变动量', dataIndex: 'quantity_delta', key: 'quantity_delta' },
  { title: '变更前', dataIndex: 'before_remaining', key: 'before_remaining' },
  { title: '变更后', dataIndex: 'after_remaining', key: 'after_remaining' },
  { title: '原因码', dataIndex: 'reason_code', key: 'reason_code' },
  { title: '时间', dataIndex: 'occurred_at', key: 'occurred_at' },
];

const actionTitle = computed(
  () =>
    ({
      unload: '尾料卸料',
      splice: '换卷接续（SPLICE）',
      adjust: '损耗 / 余量修正',
      transfer: '跨工单余料转挂（正领料强制 262+261 双单闭环）',
    })[actionKind.value],
);

async function refreshAll() {
  loading.value = true;
  try {
    slots.value = await getFeederSlotsApi(selectedWorkstationId.value);
    feedings.value = await getStationFeedingsApi({
      workstation_id: selectedWorkstationId.value,
      work_order_id: filterWorkOrderId.value,
    });
    transactions.value = await getFeedingTransactionsApi({
      work_order_id: filterWorkOrderId.value,
      carrier_barcode: filterBarcode.value || undefined,
    });
    if (selectedWorkstationId.value) {
      board.value = await getWorkstationFeedingBoardApi(selectedWorkstationId.value);
    } else {
      board.value = null;
    }
  } finally {
    loading.value = false;
  }
}

async function runPrecheck() {
  saving.value = true;
  try {
    precheckResult.value = await precheckFeedingApi({
      ...loadForm.value,
      lot_no: loadForm.value.lot_no || undefined,
      carrier_barcode: loadForm.value.carrier_barcode || undefined,
    });
    if (precheckResult.value.passed) {
      message.success('六重扫码防错校验通过，可立即上料');
    } else {
      message.error(`防错拦截：${precheckResult.value.error_code}`);
    }
  } finally {
    saving.value = false;
  }
}

async function submitLoad() {
  saving.value = true;
  try {
    const res = await loadFeedingApi({
      ...loadForm.value,
      lot_no: loadForm.value.lot_no || undefined,
      carrier_barcode: loadForm.value.carrier_barcode || undefined,
    });
    message.success(`上料成功：${res.feeding_no} (${res.status})`);
    precheckResult.value = null;
    if (!selectedWorkstationId.value) {
      selectedWorkstationId.value = res.workstation_id;
    }
    await refreshAll();
  } finally {
    saving.value = false;
  }
}

async function submitSlot() {
  saving.value = true;
  try {
    await createFeederSlotApi(slotForm.value);
    message.success('料槽已创建');
    slotModalOpen.value = false;
    await refreshAll();
  } finally {
    saving.value = false;
  }
}

function openAction(kind: 'adjust' | 'splice' | 'transfer' | 'unload', row: StationFeeding) {
  actionKind.value = kind;
  activeTarget.value = row;
  if (kind === 'unload') {
    actionForm.value = { unload_quantity: Number(row.remaining_quantity), create_return_doc: row.source_mode === 'ISSUE_LINE', reason_code: 'MANUAL_UNLOAD' };
  } else if (kind === 'adjust') {
    actionForm.value = { quantity_delta: -1, reason_code: 'SCRAP_ADJUST', remark: '' };
  } else if (kind === 'splice') {
    actionForm.value = {
      residual_action: 'ZERO',
      create_return_doc: false,
      new_material_id: row.material_id,
      new_source_mode: row.source_mode,
      new_loaded_quantity: Number(row.loaded_quantity),
      new_issue_line_id: row.issue_line_id,
      new_line_side_location_id: row.line_side_location_id,
      new_lot_no: '',
      new_carrier_barcode: '',
    };
  } else {
    actionForm.value = {
      target_workstation_id: row.workstation_id,
      target_feeder_slot_id: row.feeder_slot_id,
      target_work_order_id: undefined,
      target_work_order_operation_id: undefined,
      target_requirement_id: undefined,
      transfer_quantity: Number(row.remaining_quantity),
      remark: '',
    };
  }
  actionModalOpen.value = true;
}

async function submitAction() {
  if (!activeTarget.value) return;
  saving.value = true;
  try {
    if (actionKind.value === 'unload') {
      await unloadFeedingApi(activeTarget.value.id, actionForm.value);
      message.success('尾料卸料已完成');
    } else if (actionKind.value === 'adjust') {
      await adjustFeedingApi(activeTarget.value.id, actionForm.value);
      message.success('在机余量已修正');
    } else if (actionKind.value === 'splice') {
      await spliceFeedingApi(activeTarget.value.id, {
        ...actionForm.value,
        new_lot_no: actionForm.value.new_lot_no || undefined,
        new_carrier_barcode: actionForm.value.new_carrier_barcode || undefined,
      });
      message.success('换卷接续已完成');
    } else {
      const res = await transferFeedingApi(activeTarget.value.id, actionForm.value);
      message.success(
        res.return_no
          ? `跨工单转挂完成：退料 ${res.return_no} / 领料 ${res.issue_no}`
          : '线边仓跨工单转挂完成',
      );
    }
    actionModalOpen.value = false;
    await refreshAll();
  } finally {
    saving.value = false;
  }
}

onMounted(refreshAll);
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center gap-2">
      <a-input-number v-model:value="selectedWorkstationId" :min="1" placeholder="工位 ID" style="width: 120px" />
      <a-input-number v-model:value="filterWorkOrderId" :min="1" placeholder="工单 ID" style="width: 120px" />
      <a-input v-model:value="filterBarcode" placeholder="料卷 / 料箱条码" style="width: 180px" />
      <a-button :loading="loading" @click="refreshAll">刷新看板</a-button>
      <a-button type="primary" @click="slotModalOpen = true">新增料槽</a-button>
    </div>

    <a-tabs v-model:activeKey="activeSubTab">
      <a-tab-pane key="terminal" tab="工位扫码上料终端">
        <div class="grid gap-4 lg:grid-cols-2">
          <a-card title="扫码防错上料（六重硬门禁）" size="small">
            <a-form layout="vertical" :model="loadForm">
              <div class="grid grid-cols-2 gap-3">
                <a-form-item label="工位 ID" required><a-input-number v-model:value="loadForm.workstation_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="料槽 ID" required><a-input-number v-model:value="loadForm.feeder_slot_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="工单 ID" required><a-input-number v-model:value="loadForm.work_order_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="工单工序 ID" required><a-input-number v-model:value="loadForm.work_order_operation_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="物料需求 ID" required><a-input-number v-model:value="loadForm.requirement_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="实际物料 ID" required><a-input-number v-model:value="loadForm.material_id" class="w-full" :min="1" /></a-form-item>
                <a-form-item label="来源模式" required>
                  <a-select
                    v-model:value="loadForm.source_mode"
                    :options="[
                      { label: '正领料行 (ISSUE_LINE)', value: 'ISSUE_LINE' },
                      { label: '线边仓 (LINE_SIDE_STOCK)', value: 'LINE_SIDE_STOCK' },
                    ]"
                  />
                </a-form-item>
                <a-form-item label="挂料数量" required><a-input-number v-model:value="loadForm.loaded_quantity" class="w-full" :min="0.000001" /></a-form-item>
                <a-form-item v-if="loadForm.source_mode === 'ISSUE_LINE'" label="领料明细 ID">
                  <a-input-number v-model:value="loadForm.issue_line_id" class="w-full" :min="1" />
                </a-form-item>
                <a-form-item v-else label="线边仓库位 ID">
                  <a-input-number v-model:value="loadForm.line_side_location_id" class="w-full" :min="1" />
                </a-form-item>
                <a-form-item label="物料批号（可选）"><a-input v-model:value="loadForm.lot_no" placeholder="扫批次码" /></a-form-item>
                <a-form-item label="料卷/料箱条码"><a-input v-model:value="loadForm.carrier_barcode" placeholder="防重复挂载" @pressEnter="runPrecheck" /></a-form-item>
                <a-form-item label="替代料审批 ID（可选）"><a-input-number v-model:value="loadForm.substitute_approval_id" class="w-full" :min="1" /></a-form-item>
              </div>
              <div class="flex gap-2">
                <a-button :loading="saving" @click="runPrecheck">预检防错</a-button>
                <a-button type="primary" :loading="saving" @click="submitLoad">确认扫码上料</a-button>
              </div>
            </a-form>
            <a-alert
              v-if="precheckResult"
              class="mt-3"
              :type="precheckResult.passed ? 'success' : 'error'"
              :message="precheckResult.passed ? '六重校验通过' : `拦截：${precheckResult.error_code}`"
              :description="
                precheckResult.passed
                  ? `来源可用余量: ${precheckResult.available_source_quantity} | 替代料: ${precheckResult.is_substitute ? '是' : '否'} | 入队状态: ${precheckResult.will_queue ? 'QUEUED' : 'ACTIVE'}`
                  : precheckResult.message
              "
              show-icon
            />
          </a-card>

          <a-card title="工位在机料槽看板" size="small">
            <div v-if="!board || board.slots.length === 0" class="py-8 text-center text-gray-400">
              请在上方输入工位 ID 并点击「刷新看板」
            </div>
            <div v-else class="space-y-3">
              <div
                v-for="item in board.slots"
                :key="item.slot.id"
                class="rounded border p-3"
                :class="item.is_low_stock ? 'border-red-500 bg-red-50' : 'border-gray-200'"
              >
                <div class="flex items-center justify-between">
                  <div class="font-medium">{{ item.slot.slot_code }} · {{ item.slot.slot_name }}</div>
                  <div class="flex items-center gap-1">
                    <a-tag v-if="item.is_low_stock" color="red">低料预警</a-tag>
                    <a-tag color="blue">排队 {{ item.queued_feedings.length }}</a-tag>
                  </div>
                </div>
                <div v-if="item.active_feeding" class="mt-2 text-xs">
                  <div>
                    当前在机：{{ item.active_feeding.material_code }} ({{ item.active_feeding.lot_no || '无批次' }}) · 剩余
                    <b>{{ item.active_feeding.remaining_quantity }}</b> / 初始 {{ item.active_feeding.loaded_quantity }}
                  </div>
                  <div class="mt-1 text-gray-600">
                    预计可产：<b>{{ item.estimated_producible_qty ?? '-' }}</b> 件
                  </div>
                  <div class="mt-2 flex gap-2">
                    <a-button size="small" @click="openAction('splice', item.active_feeding)">换卷</a-button>
                    <a-button size="small" @click="openAction('unload', item.active_feeding)">卸尾料</a-button>
                    <a-button size="small" @click="openAction('adjust', item.active_feeding)">修正</a-button>
                  </div>
                </div>
                <div v-else class="mt-2 text-xs text-gray-400">空槽待上料</div>
              </div>
            </div>
          </a-card>
        </div>
      </a-tab-pane>

      <a-tab-pane key="slots" tab="工位料槽配置">
        <a-table :columns="slotColumns" :data-source="slots" :loading="loading" row-key="id" size="small">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'status'">
              <a-tag :color="statusColorMap[record.status] || 'default'">{{ record.status }}</a-tag>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="feedings" tab="在机料位监控与转挂">
        <a-table :columns="feedingColumns" :data-source="feedings" :loading="loading" row-key="id" size="small">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'wo_op'">{{ record.work_order_no }} / {{ record.operation_code }}</template>
            <template v-else-if="column.key === 'material'">{{ record.material_code }} {{ record.material_name }}</template>
            <template v-else-if="column.key === 'lot_bc'">{{ record.lot_no || '-' }} / {{ record.carrier_barcode || '-' }}</template>
            <template v-else-if="column.key === 'qty'">
              {{ record.loaded_quantity }} / {{ record.consumed_quantity }} / <b>{{ record.remaining_quantity }}</b>
            </template>
            <template v-else-if="column.key === 'status'">
              <a-tag :color="statusColorMap[record.status] || 'default'">{{ record.status }}</a-tag>
              <a-tag v-if="record.is_low_stock" color="red">低料</a-tag>
            </template>
            <template v-else-if="column.key === 'action'">
              <div v-if="['ACTIVE', 'QUEUED'].includes(record.status)" class="flex gap-1">
                <a-button size="small" type="link" @click="openAction('splice', record)">换卷</a-button>
                <a-button size="small" type="link" @click="openAction('unload', record)">卸料</a-button>
                <a-button size="small" type="link" @click="openAction('transfer', record)">转挂</a-button>
              </div>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="transactions" tab="上下料与扣料流水">
        <a-table :columns="txColumns" :data-source="transactions" :loading="loading" row-key="id" size="small" />
      </a-tab-pane>
    </a-tabs>

    <a-modal v-model:open="slotModalOpen" title="新增工位料槽" :confirm-loading="saving" @ok="submitSlot">
      <a-form layout="vertical" :model="slotForm">
        <a-form-item label="工位 ID" required><a-input-number v-model:value="slotForm.workstation_id" class="w-full" :min="1" /></a-form-item>
        <a-form-item label="料槽编码" required><a-input v-model:value="slotForm.slot_code" /></a-form-item>
        <a-form-item label="料槽名称" required><a-input v-model:value="slotForm.slot_name" /></a-form-item>
        <a-form-item label="绑定设备 ID（可选）"><a-input-number v-model:value="slotForm.equipment_id" class="w-full" :min="1" /></a-form-item>
        <a-form-item label="专用物料 ID（可选）"><a-input-number v-model:value="slotForm.allowed_material_id" class="w-full" :min="1" /></a-form-item>
        <a-form-item label="缺料策略">
          <a-select
            v-model:value="slotForm.shortage_policy"
            :options="[
              { label: 'STRICT（硬拦截）', value: 'STRICT' },
              { label: 'BACKLOG（记欠料抛Andon）', value: 'BACKLOG' },
            ]"
          />
        </a-form-item>
        <a-form-item label="低料预警阈值"><a-input-number v-model:value="slotForm.low_stock_threshold" class="w-full" :min="0" /></a-form-item>
        <a-form-item label="允许同槽多批次排队"><a-switch v-model:checked="slotForm.allow_multiple_lots" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="actionModalOpen" :title="actionTitle" :confirm-loading="saving" @ok="submitAction">
      <a-form layout="vertical" :model="actionForm">
        <template v-if="actionKind === 'unload'">
          <a-form-item label="卸料数量" required><a-input-number v-model:value="actionForm.unload_quantity" class="w-full" :min="0.000001" /></a-form-item>
          <a-form-item label="正领料同步生成 262 退料单"><a-switch v-model:checked="actionForm.create_return_doc" /></a-form-item>
          <a-form-item label="原因码"><a-input v-model:value="actionForm.reason_code" /></a-form-item>
        </template>
        <template v-else-if="actionKind === 'adjust'">
          <a-form-item label="修正差值（正增负减）" required><a-input-number v-model:value="actionForm.quantity_delta" class="w-full" /></a-form-item>
          <a-form-item label="原因码（≥3字符）" required><a-input v-model:value="actionForm.reason_code" /></a-form-item>
          <a-form-item label="说明"><a-input v-model:value="actionForm.remark" /></a-form-item>
        </template>
        <template v-else-if="actionKind === 'splice'">
          <a-form-item label="旧卷尾料处理">
            <a-select
              v-model:value="actionForm.residual_action"
              :options="[
                { label: '归零置尽 (ZERO)', value: 'ZERO' },
                { label: '报废损耗 (SCRAP)', value: 'SCRAP' },
                { label: '尾料卸出 (UNLOAD)', value: 'UNLOAD' },
              ]"
            />
          </a-form-item>
          <a-form-item v-if="actionForm.residual_action === 'UNLOAD'" label="尾料同步生成 262 退料单">
            <a-switch v-model:checked="actionForm.create_return_doc" />
          </a-form-item>
          <a-form-item label="新卷来源模式">
            <a-select
              v-model:value="actionForm.new_source_mode"
              :options="[
                { label: '正领料行 (ISSUE_LINE)', value: 'ISSUE_LINE' },
                { label: '线边仓 (LINE_SIDE_STOCK)', value: 'LINE_SIDE_STOCK' },
              ]"
            />
          </a-form-item>
          <a-form-item v-if="actionForm.new_source_mode === 'ISSUE_LINE'" label="新卷领料明细 ID">
            <a-input-number v-model:value="actionForm.new_issue_line_id" class="w-full" :min="1" />
          </a-form-item>
          <a-form-item v-else label="新卷线边仓库位 ID">
            <a-input-number v-model:value="actionForm.new_line_side_location_id" class="w-full" :min="1" />
          </a-form-item>
          <a-form-item label="新卷物料 ID" required><a-input-number v-model:value="actionForm.new_material_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="新卷挂料数量" required><a-input-number v-model:value="actionForm.new_loaded_quantity" class="w-full" :min="0.000001" /></a-form-item>
          <a-form-item label="新卷替代料审批 ID（可选）"><a-input-number v-model:value="actionForm.new_substitute_approval_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="新卷批号"><a-input v-model:value="actionForm.new_lot_no" /></a-form-item>
          <a-form-item label="新卷条码"><a-input v-model:value="actionForm.new_carrier_barcode" /></a-form-item>
        </template>
        <template v-else>
          <a-alert class="mb-3" type="info" message="正领料转挂将自动同事务执行旧工单 262 退料 + 新工单 261 领料闭环" show-icon />
          <a-form-item label="目标工位 ID" required><a-input-number v-model:value="actionForm.target_workstation_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="目标料槽 ID" required><a-input-number v-model:value="actionForm.target_feeder_slot_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="目标工单 ID" required><a-input-number v-model:value="actionForm.target_work_order_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="目标工单工序 ID" required><a-input-number v-model:value="actionForm.target_work_order_operation_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="目标物料需求 ID" required><a-input-number v-model:value="actionForm.target_requirement_id" class="w-full" :min="1" /></a-form-item>
          <a-form-item label="转挂数量" required><a-input-number v-model:value="actionForm.transfer_quantity" class="w-full" :min="0.000001" /></a-form-item>
        </template>
      </a-form>
    </a-modal>
  </div>
</template>
