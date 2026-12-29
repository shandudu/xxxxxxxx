<script lang="ts" setup>
import type { MaterialOption } from '../../material/api';
import type { SpcAlert, SpcAnalysisReport, SpcControlPlan } from '../api/spc';

import { onMounted, reactive, ref } from 'vue';

import { message } from 'antdv-next';

import { getMaterialOptionsApi } from '../../material/api';
import {
  analyzeSpcPlanApi,
  createSpcPlanApi,
  getSpcPlansApi,
  lockSpcControlLimitsApi,
  recordSpcSubgroupApi,
  resolveSpcAlertApi,
} from '../api/spc';

const loading = ref(false);
const busy = ref(false);

const plans = ref<SpcControlPlan[]>([]);
const materials = ref<MaterialOption[]>([]);
const selectedPlan = ref<SpcControlPlan>();
const analysis = ref<SpcAnalysisReport>();

const planVisible = ref(false);
const sampleVisible = ref(false);
const resolveVisible = ref(false);
const activeAlert = ref<SpcAlert>();

const planForm = reactive({
  plan_name: '',
  material_id: undefined as number | undefined,
  characteristic_name: '壳体厚度',
  unit: 'mm',
  chart_type: 'XBAR_R',
  subgroup_size: 5,
  sampling_interval_minutes: 60,
  min_subgroups_for_capability: 25,
  usl: 10.2,
  lsl: 9.8,
  target_value: 10.0,
  auto_trigger_andon: true,
});

const sampleForm = reactive({
  readings_text: '10.01, 10.00, 9.99, 10.02, 10.00',
  remark: '',
});

const resolveForm = reactive({
  disposition_notes: '',
  ncr_id: undefined as number | undefined,
});

const planColumns = [
  { title: '计划编码', dataIndex: 'plan_code', key: 'plan_code', width: 170 },
  { title: '计划名称', dataIndex: 'plan_name', key: 'plan_name' },
  { title: '关键特性', dataIndex: 'characteristic_name', key: 'characteristic_name' },
  { title: '控制图', key: 'chart', width: 120 },
  { title: '规格限(LSL~USL)', key: 'spec', width: 150 },
  { title: '控制限(LCL~UCL)', key: 'ctrl', width: 170 },
  { title: '操作', key: 'action', width: 150 },
];

const subgroupColumns = [
  { title: '子组#', dataIndex: 'subgroup_no', key: 'subgroup_no', width: 70 },
  { title: '采样时间', dataIndex: 'sampled_at', key: 'sampled_at', width: 175 },
  { title: 'Xbar', dataIndex: 'x_bar', key: 'x_bar', width: 110 },
  { title: 'R / MR', dataIndex: 'r_value', key: 'r_value', width: 110 },
  { title: 'StdDev', dataIndex: 'std_dev', key: 'std_dev', width: 110 },
  { title: '状态', dataIndex: 'ooc_status', key: 'ooc_status', width: 145 },
  { title: '触发判异规则', dataIndex: 'violated_rules', key: 'violated_rules' },
];

const alertColumns = [
  { title: '告警单号', dataIndex: 'alert_no', key: 'alert_no', width: 170 },
  { title: '判异规则', dataIndex: 'rule_code', key: 'rule_code' },
  { title: '级别', dataIndex: 'severity', key: 'severity', width: 90 },
  { title: '联动 Andon', dataIndex: 'andon_event_id', key: 'andon_event_id', width: 110 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 95 },
  { title: '处置说明', dataIndex: 'disposition_notes', key: 'disposition_notes' },
  { title: '操作', key: 'action', width: 90 },
];

async function loadPlans() {
  loading.value = true;
  try {
    const [mRes, pRes] = await Promise.allSettled([getMaterialOptionsApi(), getSpcPlansApi()]);
    if (mRes.status === 'fulfilled') materials.value = mRes.value;
    if (pRes.status === 'fulfilled') {
      plans.value = pRes.value;
      if (selectedPlan.value) {
        analysis.value = await analyzeSpcPlanApi(selectedPlan.value.id);
      }
    }
  } finally {
    loading.value = false;
  }
}

async function selectPlan(plan: SpcControlPlan) {
  selectedPlan.value = plan;
  loading.value = true;
  try {
    analysis.value = await analyzeSpcPlanApi(plan.id);
  } finally {
    loading.value = false;
  }
}

async function handleCreatePlan() {
  if (!planForm.plan_name.trim() || !planForm.material_id || !planForm.characteristic_name.trim()) {
    return message.warning('请填写计划名称、物料和关键特性');
  }
  busy.value = true;
  try {
    const created = await createSpcPlanApi({ ...planForm });
    planVisible.value = false;
    await loadPlans();
    await selectPlan(created);
    message.success('巡检 SPC 控制计划已创建');
  } finally {
    busy.value = false;
  }
}

async function handleRecordSample() {
  if (!selectedPlan.value) return;
  const nums = sampleForm.readings_text
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map(Number);
  if (nums.some((n) => Number.isNaN(n)) || nums.length !== selectedPlan.value.subgroup_size) {
    return message.warning(`请输入恰好 ${selectedPlan.value.subgroup_size} 个逗号分隔的实测数值`);
  }
  busy.value = true;
  try {
    await recordSpcSubgroupApi(selectedPlan.value.id, {
      readings: nums,
      remark: sampleForm.remark || undefined,
    });
    sampleVisible.value = false;
    await selectPlan(selectedPlan.value);
    message.success('子组采样已录入并完成 SPC 判异');
  } finally {
    busy.value = false;
  }
}

async function handleLockLimits(plan: SpcControlPlan) {
  busy.value = true;
  try {
    await lockSpcControlLimitsApi(plan.id);
    await loadPlans();
    await selectPlan(plan);
    message.success('统计控制限已锁定');
  } finally {
    busy.value = false;
  }
}

function openResolve(alert: SpcAlert) {
  activeAlert.value = alert;
  resolveForm.disposition_notes = '';
  resolveForm.ncr_id = undefined;
  resolveVisible.value = true;
}

async function handleResolve() {
  if (!activeAlert.value || resolveForm.disposition_notes.trim().length < 2) {
    return message.warning('请填写异常处置说明');
  }
  busy.value = true;
  try {
    await resolveSpcAlertApi(activeAlert.value.id, {
      disposition_notes: resolveForm.disposition_notes.trim(),
      ncr_id: resolveForm.ncr_id || undefined,
    });
    resolveVisible.value = false;
    if (selectedPlan.value) await selectPlan(selectedPlan.value);
    message.success('SPC 异常告警已处置关闭');
  } finally {
    busy.value = false;
  }
}

onMounted(loadPlans);
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex gap-2">
        <a-button type="primary" @click="planVisible = true">新建巡检控制计划</a-button>
        <a-button @click="loadPlans">刷新</a-button>
      </div>
      <a-tag color="blue">规格限(USL/LSL)与统计控制限(UCL/LCL)分离保存 · 样本不足拒绝虚假 Cp/Cpk</a-tag>
    </div>

    <a-table
      :loading="loading"
      :columns="planColumns"
      :data-source="plans"
      row-key="id"
      size="small"
      :pagination="{ pageSize: 8 }"
      :custom-row="(record: SpcControlPlan) => ({ onClick: () => selectPlan(record) })"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'chart'">{{ record.chart_type }} (n={{ record.subgroup_size }})</template>
        <template v-else-if="column.key === 'spec'">{{ record.lsl ?? '-' }} ~ {{ record.usl ?? '-' }}</template>
        <template v-else-if="column.key === 'ctrl'">
          <span v-if="record.ucl_x">{{ record.lcl_x }} ~ {{ record.ucl_x }}</span>
          <span v-else class="text-muted-foreground">待累计子组</span>
        </template>
        <template v-else-if="column.key === 'action'">
          <a-space>
            <a-button size="small" type="link" @click.stop="selectPlan(record)">分析</a-button>
            <a-button v-if="!record.limits_locked" size="small" type="link" @click.stop="handleLockLimits(record)">
              锁定控制限
            </a-button>
          </a-space>
        </template>
      </template>
    </a-table>

    <a-card v-if="selectedPlan && analysis" size="small" :title="`${selectedPlan.plan_code} · ${selectedPlan.characteristic_name} (${selectedPlan.unit})`">
      <template #extra>
        <a-button size="small" type="primary" @click="sampleVisible = true">录入巡检子组</a-button>
      </template>

      <a-alert
        class="mb-3"
        :type="analysis.capability_status === 'SUFFICIENT' ? 'success' : 'warning'"
        :message="analysis.message"
        show-icon
      />

      <div class="mb-4 grid grid-cols-2 gap-3 md:grid-cols-6">
        <a-statistic title="已采子组 / 总样本" :value="`${analysis.subgroup_count} / ${analysis.total_sample_count}`" />
        <a-statistic title="X双均 / R均" :value="`${analysis.x_double_bar ?? '-'} / ${analysis.r_bar ?? '-'}`" />
        <a-statistic title="Cp / Cpk" :value="`${analysis.cp ?? '不足'} / ${analysis.cpk ?? '不足'}`" />
        <a-statistic title="Pp / Ppk" :value="`${analysis.pp ?? '不足'} / ${analysis.ppk ?? '不足'}`" />
        <a-statistic title="失控子组数" :value="analysis.out_of_control_count" />
        <a-statistic title="超规子组数" :value="analysis.spec_violation_count" />
      </div>

      <div class="mb-4">
        <div class="mb-2 font-medium">过程采样时间序列（逐子组）</div>
        <a-table :columns="subgroupColumns" :data-source="analysis.subgroups" row-key="id" size="small" :pagination="{ pageSize: 10 }">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'ooc_status'">
              <a-tag :color="record.ooc_status === 'OUT_OF_CONTROL' ? 'red' : record.ooc_status === 'IN_CONTROL' ? 'green' : 'orange'">
                {{ record.ooc_status }}
              </a-tag>
            </template>
          </template>
        </a-table>
      </div>

      <div>
        <div class="mb-2 font-medium">SPC 异常告警与 Andon 联动处置</div>
        <a-table :columns="alertColumns" :data-source="analysis.alerts" row-key="id" size="small" :pagination="false">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'status'">
              <a-tag :color="record.status === 'RESOLVED' ? 'green' : 'red'">{{ record.status }}</a-tag>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-button v-if="record.status === 'OPEN'" size="small" type="link" @click="openResolve(record as SpcAlert)">
                处置
              </a-button>
            </template>
          </template>
        </a-table>
      </div>
    </a-card>

    <a-modal v-model:open="planVisible" title="新建巡检 SPC 控制计划" :confirm-loading="busy" @ok="handleCreatePlan">
      <a-form layout="vertical">
        <a-form-item label="计划名称" required><a-input v-model:value="planForm.plan_name" /></a-form-item>
        <a-form-item label="物料" required>
          <a-select v-model:value="planForm.material_id" show-search :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))" />
        </a-form-item>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="特性名称" required><a-input v-model:value="planForm.characteristic_name" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="单位"><a-input v-model:value="planForm.unit" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="8">
            <a-form-item label="控制图">
              <a-select v-model:value="planForm.chart_type" :options="[{ label: 'Xbar-R', value: 'XBAR_R' }, { label: 'I-MR', value: 'I_MR' }]" />
            </a-form-item>
          </a-col>
          <a-col :span="8"><a-form-item label="子组大小 n"><a-input-number v-model:value="planForm.subgroup_size" class="w-full" :min="1" :max="10" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="最小能力子组数"><a-input-number v-model:value="planForm.min_subgroups_for_capability" class="w-full" :min="3" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="8"><a-form-item label="规格下限 LSL"><a-input-number v-model:value="planForm.lsl" class="w-full" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="目标值 Target"><a-input-number v-model:value="planForm.target_value" class="w-full" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="规格上限 USL"><a-input-number v-model:value="planForm.usl" class="w-full" /></a-form-item></a-col>
        </a-row>
      </a-form>
    </a-modal>

    <a-modal v-model:open="sampleVisible" title="录入过程巡检子组" :confirm-loading="busy" @ok="handleRecordSample">
      <a-form layout="vertical">
        <a-form-item :label="`逐样本实测值（逗号分隔，需 ${selectedPlan?.subgroup_size ?? 5} 个）`" required>
          <a-textarea v-model:value="sampleForm.readings_text" :rows="3" />
        </a-form-item>
        <a-form-item label="备注"><a-input v-model:value="sampleForm.remark" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="resolveVisible" title="SPC 异常处置关闭" :confirm-loading="busy" @ok="handleResolve">
      <a-form layout="vertical">
        <a-form-item label="处置说明" required><a-textarea v-model:value="resolveForm.disposition_notes" :rows="3" /></a-form-item>
        <a-form-item label="关联 NCR ID（可选）"><a-input-number v-model:value="resolveForm.ncr_id" class="w-full" :min="1" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
