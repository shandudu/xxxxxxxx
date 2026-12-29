<script lang="ts" setup>
import type { MaterialOption } from '../../material/api';
import type {
  MrpReliefSummary,
  SubstituteRule,
  WorkOrderSubstituteTraceReport,
} from '../api/substitute';

import { onMounted, reactive, ref } from 'vue';

import { message } from 'antdv-next';

import { $t } from '#/locales';

import { getMaterialOptionsApi } from '../../material/api';
import {
  approveSubstituteRuleApi,
  createSubstituteRuleApi,
  disableSubstituteRuleApi,
  freezeWorkOrderSubstituteApi,
  getSubstituteRulesApi,
  getWorkOrderSubstituteTraceApi,
  simulateMrpSubstituteReliefApi,
  submitSubstituteRuleApi,
} from '../api/substitute';

const subTab = ref('rules');
const loading = ref(false);
const busy = ref(false);

const rules = ref<SubstituteRule[]>([]);
const materials = ref<MaterialOption[]>([]);
const mrpRelief = ref<MrpReliefSummary>();
const traceReport = ref<WorkOrderSubstituteTraceReport>();

const createVisible = ref(false);
const createForm = reactive({
  original_material_id: undefined as number | undefined,
  substitute_material_id: undefined as number | undefined,
  conversion_ratio: 1,
  priority: 10,
  product_material_id: undefined as number | undefined,
  customer_restriction_mode: 'ANY',
  customer_id: undefined as number | undefined,
  remark: '',
});

const mrpForm = reactive({
  mrp_run_id: undefined as number | undefined,
  customer_id: undefined as number | undefined,
});

const woForm = reactive({
  work_order_id: undefined as number | undefined,
  requirement_id: undefined as number | undefined,
  rule_id: undefined as number | undefined,
  approved_original_quantity: 1,
  customer_id: undefined as number | undefined,
  reason: '',
});

const ruleColumns = [
  { title: '规则编码', dataIndex: 'rule_code', key: 'rule_code', width: 170 },
  { title: '有方向替代关系（原 → 替）', key: 'direction' },
  { title: '换算比例', key: 'ratio', width: 120 },
  { title: '优先级', dataIndex: 'priority', key: 'priority', width: 75 },
  { title: '客户限制', key: 'customer', width: 140 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 140 },
  { title: '操作', key: 'action', width: 220 },
];

const reliefColumns = [
  { title: 'MRP需求行', dataIndex: 'mrp_requirement_id', key: 'mrp_requirement_id', width: 100 },
  { title: '原物料', dataIndex: 'original_code_snapshot', key: 'original_code_snapshot' },
  { title: '替代料', dataIndex: 'substitute_code_snapshot', key: 'substitute_code_snapshot' },
  { title: '比例', dataIndex: 'conversion_ratio_snapshot', key: 'conversion_ratio_snapshot', width: 90 },
  { title: '原缺口', dataIndex: 'shortage_original_quantity', key: 'shortage_original_quantity', width: 110 },
  { title: '缓解原量', dataIndex: 'relieved_original_quantity', key: 'relieved_original_quantity', width: 110 },
  { title: '扣减替代池', dataIndex: 'allocated_substitute_quantity', key: 'allocated_substitute_quantity', width: 110 },
  { title: '剩余缺口', dataIndex: 'remaining_shortage_quantity', key: 'remaining_shortage_quantity', width: 110 },
];

const statusColor = (status: string) => {
  if (status === 'APPROVED' || status === 'ACTIVE') return 'green';
  if (status === 'PENDING_APPROVAL') return 'blue';
  if (status === 'REJECTED' || status === 'CANCELLED') return 'red';
  return 'default';
};

async function loadAll() {
  loading.value = true;
  try {
    const res = await Promise.allSettled([getMaterialOptionsApi(), getSubstituteRulesApi()]);
    if (res[0]?.status === 'fulfilled') materials.value = res[0].value;
    if (res[1]?.status === 'fulfilled') rules.value = res[1].value;
  } finally {
    loading.value = false;
  }
}

async function handleCreateRule() {
  if (!createForm.original_material_id || !createForm.substitute_material_id) {
    return message.warning($t('bom.substitute.required'));
  }
  busy.value = true;
  try {
    await createSubstituteRuleApi({
      original_material_id: createForm.original_material_id,
      substitute_material_id: createForm.substitute_material_id,
      conversion_ratio: createForm.conversion_ratio,
      priority: createForm.priority,
      product_material_id: createForm.product_material_id || undefined,
      customer_restriction_mode: createForm.customer_restriction_mode,
      customer_id: createForm.customer_id || undefined,
      remark: createForm.remark || undefined,
    });
    createVisible.value = false;
    await loadAll();
    message.success($t('bom.substitute.created'));
  } finally {
    busy.value = false;
  }
}

async function handleSubmit(rule: SubstituteRule) {
  await submitSubstituteRuleApi(rule.id);
  await loadAll();
  message.success($t('bom.substitute.submitted'));
}

async function handleApprove(rule: SubstituteRule, approved: boolean) {
  await approveSubstituteRuleApi(rule.id, { approved, notes: approved ? '工程审批通过' : '工程审批驳回' });
  await loadAll();
  message.success(approved ? $t('bom.substitute.approved') : $t('bom.substitute.rejected'));
}

async function handleDisable(rule: SubstituteRule) {
  await disableSubstituteRuleApi(rule.id);
  await loadAll();
  message.success($t('bom.substitute.disabled'));
}

async function handleSimulateMrp() {
  if (!mrpForm.mrp_run_id) return message.warning('请输入 MRP 运行 ID');
  busy.value = true;
  try {
    mrpRelief.value = await simulateMrpSubstituteReliefApi(mrpForm.mrp_run_id, {
      customer_id: mrpForm.customer_id || undefined,
    });
    message.success('已完成 MRP 缺料替代测算（共享库存已去重扣减）');
  } finally {
    busy.value = false;
  }
}

async function handleLoadTrace() {
  if (!woForm.work_order_id) return message.warning('请输入工单 ID');
  busy.value = true;
  try {
    traceReport.value = await getWorkOrderSubstituteTraceApi(woForm.work_order_id);
  } finally {
    busy.value = false;
  }
}

async function handleFreezeWo() {
  if (!woForm.work_order_id || !woForm.requirement_id || !woForm.rule_id || woForm.reason.trim().length < 2) {
    return message.warning('请填写工单 ID、需求行 ID、替代规则与冻结原因');
  }
  busy.value = true;
  try {
    await freezeWorkOrderSubstituteApi(woForm.work_order_id, {
      requirement_id: woForm.requirement_id,
      rule_id: woForm.rule_id,
      approved_original_quantity: woForm.approved_original_quantity,
      customer_id: woForm.customer_id || undefined,
      reason: woForm.reason.trim(),
    });
    message.success('工单替代方案已冻结');
    await handleLoadTrace();
  } finally {
    busy.value = false;
  }
}

onMounted(loadAll);
</script>

<template>
  <div class="space-y-4">
    <a-tabs v-model:active-key="subTab">
      <a-tab-pane key="rules" tab="有方向替代关系与 SoD 审批">
        <div class="mb-3 flex items-center justify-between gap-2">
          <div class="flex gap-2">
            <a-button type="primary" @click="createVisible = true">新建替代关系</a-button>
            <a-button @click="loadAll">刷新</a-button>
          </div>
          <a-tag color="blue">严格单向替代（A→B 绝不自动反向 B→A），提交人与审批人强制分离</a-tag>
        </div>

        <a-table :loading="loading" :columns="ruleColumns" :data-source="rules" row-key="id" size="small" :pagination="{ pageSize: 10 }">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'direction'">
              <span class="font-medium">{{ record.original_code_snapshot }}</span>
              <span class="mx-2 text-blue-600">→</span>
              <span class="font-medium">{{ record.substitute_code_snapshot }}</span>
            </template>
            <template v-else-if="column.key === 'ratio'">
              1 {{ record.original_unit_code_snapshot }} : {{ record.conversion_ratio }} {{ record.substitute_unit_code_snapshot }}
            </template>
            <template v-else-if="column.key === 'customer'">
              {{ record.customer_restriction_mode }} {{ record.customer_id ? `#${record.customer_id}` : '' }}
            </template>
            <template v-else-if="column.key === 'status'">
              <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-space>
                <a-button v-if="record.status === 'DRAFT' || record.status === 'REJECTED'" size="small" type="link" @click="handleSubmit(record)">提交审批</a-button>
                <a-button v-if="record.status === 'PENDING_APPROVAL'" size="small" type="link" @click="handleApprove(record, true)">批准</a-button>
                <a-button v-if="record.status === 'PENDING_APPROVAL'" size="small" danger type="link" @click="handleApprove(record, false)">驳回</a-button>
                <a-button v-if="record.status === 'APPROVED'" size="small" danger type="link" @click="handleDisable(record)">停用</a-button>
              </a-space>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="mrp" tab="MRP 缺料替代测算（共享库存防重用）">
        <div class="mb-3 flex flex-wrap items-center gap-3">
          <a-input-number v-model:value="mrpForm.mrp_run_id" placeholder="MRP Run ID" :min="1" />
          <a-input-number v-model:value="mrpForm.customer_id" placeholder="客户 ID(可选)" :min="1" />
          <a-button type="primary" :loading="busy" @click="handleSimulateMrp">执行缺料替代测算</a-button>
        </div>

        <template v-if="mrpRelief">
          <div class="mb-3 flex flex-wrap gap-3">
            <a-tag color="orange">原总缺口: {{ mrpRelief.total_shortage_original }}</a-tag>
            <a-tag color="green">替代缓解: {{ mrpRelief.total_relieved_original }}</a-tag>
            <a-tag color="red">仍未覆盖: {{ mrpRelief.total_remaining_shortage }}</a-tag>
          </div>
          <a-table :columns="reliefColumns" :data-source="mrpRelief.lines" row-key="id" size="small" :pagination="false" />
        </template>
      </a-tab-pane>

      <a-tab-pane key="trace" tab="工单替代冻结与投料追溯">
        <div class="mb-3 grid gap-2 md:grid-cols-6">
          <a-input-number v-model:value="woForm.work_order_id" class="w-full" placeholder="工单 ID" :min="1" />
          <a-input-number v-model:value="woForm.requirement_id" class="w-full" placeholder="需求行 ID" :min="1" />
          <a-select
            v-model:value="woForm.rule_id"
            placeholder="已批准替代规则"
            :options="rules.filter((r) => r.status === 'APPROVED').map((r) => ({ value: r.id, label: `${r.rule_code}: ${r.original_code_snapshot}→${r.substitute_code_snapshot}` }))"
          />
          <a-input-number v-model:value="woForm.approved_original_quantity" class="w-full" placeholder="替代原量" :min="0.000001" />
          <a-input v-model:value="woForm.reason" placeholder="冻结原因(必填)" />
          <div class="flex gap-2">
            <a-button type="primary" :loading="busy" @click="handleFreezeWo">冻结方案</a-button>
            <a-button :loading="busy" @click="handleLoadTrace">查询追溯</a-button>
          </div>
        </div>

        <a-card v-if="traceReport" size="small" :title="`${traceReport.work_order_no} · ${traceReport.product_code} (${traceReport.bom_code} ${traceReport.bom_version})`">
          <div v-for="row in traceReport.requirements" :key="row.requirement_id" class="mb-3 rounded border p-3">
            <div class="mb-2 flex flex-wrap gap-2 font-medium">
              <span>理论 BOM #{{ row.line_no }}: {{ row.theoretical_material_code }} · {{ row.theoretical_material_name }}</span>
              <a-tag>理论需求 {{ row.theoretical_required_quantity }}</a-tag>
              <a-tag color="blue">折算已领 {{ row.total_issued_equivalent_quantity }}</a-tag>
            </div>
            <div v-if="row.actual_materials.length" class="space-y-1 text-xs">
              <div v-for="(item, idx) in row.actual_materials" :key="idx" class="flex flex-wrap items-center gap-2">
                <a-tag :color="item.is_substitute ? 'purple' : 'default'">{{ item.is_substitute ? '替代投料' : '原材投料' }}</a-tag>
                <span>物料: {{ item.material_code }}</span>
                <span>批次: {{ item.lot_no ?? '-' }}</span>
                <span>实领: {{ item.issued_quantity }}</span>
                <span>实耗: {{ item.consumed_quantity }}</span>
                <span v-if="item.approval_no">冻结单: {{ item.approval_no }} (比例 1:{{ item.conversion_ratio }})</span>
              </div>
            </div>
          </div>

          <div v-if="traceReport.output_lots.length" class="mt-2 flex flex-wrap gap-2">
            <a-tag v-for="out in traceReport.output_lots" :key="out.report_no" color="green">
              产出报工 {{ out.report_no }} · 成品批 {{ out.lot_no ?? '-' }} · 良品 {{ out.good_quantity }}
            </a-tag>
          </div>
        </a-card>
      </a-tab-pane>
    </a-tabs>

    <a-modal v-model:open="createVisible" title="新建有方向替代关系" :confirm-loading="busy" @ok="handleCreateRule">
      <a-form layout="vertical">
        <a-form-item label="原物料（被替代）" required>
          <a-select v-model:value="createForm.original_material_id" show-search :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))" />
        </a-form-item>
        <a-form-item label="替代料" required>
          <a-select v-model:value="createForm.substitute_material_id" show-search :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))" />
        </a-form-item>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="换算比例 (1原=X替)" required><a-input-number v-model:value="createForm.conversion_ratio" class="w-full" :min="0.000001" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="优先级(越小越优)"><a-input-number v-model:value="createForm.priority" class="w-full" :min="1" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="12">
            <a-form-item label="客户限制模式">
              <a-select
                v-model:value="createForm.customer_restriction_mode"
                :options="[
                  { label: '不限客户', value: 'ANY' },
                  { label: '仅允许指定客户', value: 'ALLOW_ONLY' },
                  { label: '禁止指定客户', value: 'FORBID' },
                ]"
              />
            </a-form-item>
          </a-col>
          <a-col :span="12"><a-form-item label="客户 ID(按需)"><a-input-number v-model:value="createForm.customer_id" class="w-full" :min="1" /></a-form-item></a-col>
        </a-row>
        <a-form-item label="备注"><a-textarea v-model:value="createForm.remark" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
