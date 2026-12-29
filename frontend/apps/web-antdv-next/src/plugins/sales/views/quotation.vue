<script lang="ts" setup>
import type { MaterialOption } from '../../material/api';
import type { CustomerOption } from '../api';
import type { ManufacturingQuotation, MarginLookbackReport } from '../api/quotation';

import { onMounted, reactive, ref } from 'vue';

import { message } from 'antdv-next';

import { getMaterialOptionsApi } from '../../material/api';
import { getSalesCustomerOptionsApi } from '../api';
import {
  approveQuotationApi,
  convertQuotationToSoApi,
  createQuotationApi,
  getQuotationMarginLookbackApi,
  getQuotationsApi,
  submitQuotationApi,
} from '../api/quotation';

const loading = ref(false);
const busy = ref(false);

const quotations = ref<ManufacturingQuotation[]>([]);
const selected = ref<ManufacturingQuotation>();
const lookback = ref<MarginLookbackReport>();
const customers = ref<CustomerOption[]>([]);
const materials = ref<MaterialOption[]>([]);

const createVisible = ref(false);
const convertVisible = ref(false);

const form = reactive({
  quote_group_code: '',
  customer_id: undefined as number | undefined,
  product_material_id: undefined as number | undefined,
  currency: 'CNY',
  valid_until: '',
  material_unit_cost: 20,
  labor_unit_cost: 5,
  overhead_unit_cost: 3,
  subcontract_unit_cost: 2,
  tooling_amortized_unit_cost: 1,
  target_margin_rate: 0.25,
  tier1_min: 100,
  tier1_max: 499,
  tier2_min: 500,
  tier2_discount: 0.05,
  remark: '',
});

const convertForm = reactive({
  order_quantity: 100,
  remark: '',
});

const quoteColumns = [
  { title: '报价单号', dataIndex: 'quote_no', key: 'quote_no', width: 175 },
  { title: '版本', dataIndex: 'version_no', key: 'version_no', width: 65 },
  { title: '客户', dataIndex: 'customer_name_snapshot', key: 'customer_name_snapshot' },
  { title: '产品', dataIndex: 'product_name_snapshot', key: 'product_name_snapshot' },
  { title: '预估单位成本', dataIndex: 'estimated_total_unit_cost', key: 'estimated_total_unit_cost', width: 120 },
  { title: '销售订单', dataIndex: 'sales_order_no', key: 'sales_order_no', width: 170 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 115 },
  { title: '操作', key: 'action', width: 220 },
];

const tierColumns = [
  { title: '阶梯', dataIndex: 'tier_no', key: 'tier_no', width: 65 },
  { title: '起订量', dataIndex: 'min_quantity', key: 'min_quantity', width: 100 },
  { title: '止订量', dataIndex: 'max_quantity', key: 'max_quantity', width: 100 },
  { title: '阶梯单价', dataIndex: 'quoted_unit_price', key: 'quoted_unit_price', width: 115 },
  { title: '预估成本', dataIndex: 'estimated_unit_cost', key: 'estimated_unit_cost', width: 115 },
  { title: '预估毛利率', key: 'margin', width: 110 },
  { title: '交期(天)', dataIndex: 'lead_time_days', key: 'lead_time_days', width: 85 },
];

const statusColor = (status: string) => {
  if (status === 'CONVERTED' || status === 'APPROVED') return 'green';
  if (status === 'SUBMITTED') return 'blue';
  if (status === 'REJECTED') return 'red';
  return 'default';
};

async function loadAll() {
  loading.value = true;
  try {
    const res = await Promise.allSettled([
      getSalesCustomerOptionsApi(),
      getMaterialOptionsApi(),
      getQuotationsApi(),
    ]);
    if (res[0]?.status === 'fulfilled') customers.value = res[0].value;
    if (res[1]?.status === 'fulfilled') materials.value = res[1].value;
    if (res[2]?.status === 'fulfilled') {
      quotations.value = res[2].value;
      if (selected.value) {
        const hit = quotations.value.find((q) => q.id === selected.value!.id);
        if (hit) await selectQuote(hit);
      }
    }
  } finally {
    loading.value = false;
  }
}

async function selectQuote(item: ManufacturingQuotation) {
  selected.value = item;
  lookback.value = await getQuotationMarginLookbackApi(item.id);
}

function openCreate(reviseFrom?: ManufacturingQuotation) {
  const future = new Date(Date.now() + 30 * 24 * 3600 * 1000).toISOString().slice(0, 19);
  form.quote_group_code = reviseFrom?.quote_group_code ?? '';
  form.customer_id = reviseFrom?.customer_id;
  form.product_material_id = reviseFrom?.product_material_id;
  form.currency = reviseFrom?.currency ?? 'CNY';
  form.valid_until = future;
  form.material_unit_cost = Number(reviseFrom?.material_unit_cost ?? 20);
  form.labor_unit_cost = Number(reviseFrom?.labor_unit_cost ?? 5);
  form.overhead_unit_cost = Number(reviseFrom?.overhead_unit_cost ?? 3);
  form.subcontract_unit_cost = Number(reviseFrom?.subcontract_unit_cost ?? 2);
  form.tooling_amortized_unit_cost = Number(reviseFrom?.tooling_amortized_unit_cost ?? 1);
  form.target_margin_rate = Number(reviseFrom?.target_margin_rate ?? 0.25);
  createVisible.value = true;
}

async function handleCreate() {
  if (!form.customer_id || !form.product_material_id || !form.valid_until) {
    return message.warning('请选择客户、产品并填写有效期');
  }
  busy.value = true;
  try {
    const created = await createQuotationApi({
      quote_group_code: form.quote_group_code || undefined,
      customer_id: form.customer_id,
      product_material_id: form.product_material_id,
      currency: form.currency.toUpperCase(),
      valid_until: new Date(form.valid_until).toISOString(),
      material_unit_cost: form.material_unit_cost,
      labor_unit_cost: form.labor_unit_cost,
      overhead_unit_cost: form.overhead_unit_cost,
      subcontract_unit_cost: form.subcontract_unit_cost,
      tooling_amortized_unit_cost: form.tooling_amortized_unit_cost,
      target_margin_rate: form.target_margin_rate,
      tiers: [
        { min_quantity: form.tier1_min, max_quantity: form.tier1_max, discount_rate: 0, lead_time_days: 14 },
        { min_quantity: form.tier2_min, discount_rate: form.tier2_discount, lead_time_days: 21 },
      ],
      remark: form.remark || undefined,
    });
    createVisible.value = false;
    await loadAll();
    await selectQuote(created);
    message.success(`制造报价 ${created.quote_no} 已创建`);
  } finally {
    busy.value = false;
  }
}

async function handleSubmit(item: ManufacturingQuotation) {
  await submitQuotationApi(item.id);
  await loadAll();
  message.success('已提交报价审批');
}

async function handleApprove(item: ManufacturingQuotation, approved: boolean) {
  await approveQuotationApi(item.id, { approved, notes: approved ? '审批通过' : '审批驳回' });
  await loadAll();
  message.success(approved ? '报价已批准' : '报价已驳回');
}

function openConvert(item: ManufacturingQuotation) {
  selected.value = item;
  convertForm.order_quantity = Number(item.tiers[0]?.min_quantity ?? 100);
  convertForm.remark = '';
  convertVisible.value = true;
}

async function handleConvert() {
  if (!selected.value) return;
  busy.value = true;
  try {
    const res = await convertQuotationToSoApi(selected.value.id, {
      order_quantity: convertForm.order_quantity,
      remark: convertForm.remark || undefined,
    });
    convertVisible.value = false;
    await loadAll();
    await selectQuote(res);
    message.success(`已转为销售订单 ${res.sales_order_no ?? ''}`);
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
        <a-button type="primary" @click="openCreate()">新建制造报价</a-button>
        <a-button @click="loadAll">刷新</a-button>
      </div>
      <a-tag color="blue">独立客户制造报价（料/工/费/外协/模具摊销）→ 阶梯转 SO → 实际毛利回看</a-tag>
    </div>

    <a-table
      :loading="loading"
      :columns="quoteColumns"
      :data-source="quotations"
      row-key="id"
      size="small"
      :pagination="{ pageSize: 8 }"
      :custom-row="(record: ManufacturingQuotation) => ({ onClick: () => selectQuote(record) })"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'version_no'">v{{ record.version_no }}</template>
        <template v-else-if="column.key === 'status'">
          <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
        </template>
        <template v-else-if="column.key === 'action'">
          <a-space>
            <a-button v-if="record.status === 'DRAFT' || record.status === 'REJECTED'" size="small" type="link" @click.stop="handleSubmit(record as ManufacturingQuotation)">提交</a-button>
            <a-button v-if="record.status === 'SUBMITTED'" size="small" type="link" @click.stop="handleApprove(record as ManufacturingQuotation, true)">批准</a-button>
            <a-button v-if="record.status === 'SUBMITTED'" size="small" type="link" danger @click.stop="handleApprove(record as ManufacturingQuotation, false)">驳回</a-button>
            <a-button v-if="record.status === 'APPROVED'" size="small" type="link" @click.stop="openConvert(record as ManufacturingQuotation)">转 SO</a-button>
            <a-button size="small" type="link" @click.stop="openCreate(record as ManufacturingQuotation)">升版修订</a-button>
          </a-space>
        </template>
      </template>
    </a-table>

    <a-card v-if="selected" size="small" :title="`${selected.quote_no} · ${selected.customer_name_snapshot} · ${selected.product_name_snapshot}`">
      <div class="mb-4">
        <div class="mb-2 font-medium">数量阶梯报价</div>
        <a-table :columns="tierColumns" :data-source="selected.tiers" row-key="id" size="small" :pagination="false">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'margin'">{{ (Number(record.estimated_margin_rate) * 100).toFixed(2) }}%</template>
          </template>
        </a-table>
      </div>

      <div v-if="lookback">
        <div class="mb-2 flex items-center gap-2 font-medium">
          <span>估算 vs 实际毛利回看</span>
          <a-tag :color="lookback.actual_cost_source === 'NO_ACTUAL_COST_YET' ? 'orange' : 'green'">
            实际成本来源: {{ lookback.actual_cost_source }}
          </a-tag>
        </div>
        <div class="grid grid-cols-2 gap-3 md:grid-cols-6">
          <a-statistic title="报价总收入" :value="lookback.estimated_revenue" />
          <a-statistic title="估算总成本" :value="lookback.estimated_total_cost" />
          <a-statistic title="估算毛利率%" :value="(Number(lookback.estimated_margin_rate) * 100).toFixed(2)" />
          <a-statistic title="实际总成本" :value="lookback.actual_total_cost ?? '-'" />
          <a-statistic title="实际毛利率%" :value="lookback.actual_margin_rate != null ? (Number(lookback.actual_margin_rate) * 100).toFixed(2) : '-'" />
          <a-statistic title="毛利率偏差(pp)" :value="lookback.margin_rate_variance_pct ?? '-'" />
        </div>
      </div>
    </a-card>

    <a-modal v-model:open="createVisible" title="新建/修订客户制造报价" :confirm-loading="busy" @ok="handleCreate">
      <a-form layout="vertical">
        <a-form-item label="客户" required>
          <a-select v-model:value="form.customer_id" show-search :options="customers.map((c) => ({ value: c.id, label: `${c.code} · ${c.name}` }))" />
        </a-form-item>
        <a-form-item label="产品" required>
          <a-select v-model:value="form.product_material_id" show-search :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))" />
        </a-form-item>
        <a-row :gutter="10">
          <a-col :span="8"><a-form-item label="材料成本"><a-input-number v-model:value="form.material_unit_cost" class="w-full" :min="0" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="人工成本"><a-input-number v-model:value="form.labor_unit_cost" class="w-full" :min="0" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="制造费用"><a-input-number v-model:value="form.overhead_unit_cost" class="w-full" :min="0" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="10">
          <a-col :span="8"><a-form-item label="外协费用"><a-input-number v-model:value="form.subcontract_unit_cost" class="w-full" :min="0" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="模具摊销"><a-input-number v-model:value="form.tooling_amortized_unit_cost" class="w-full" :min="0" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="目标毛利率"><a-input-number v-model:value="form.target_margin_rate" class="w-full" :min="0" :max="0.95" :step="0.05" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="10">
          <a-col :span="12"><a-form-item label="币种"><a-input v-model:value="form.currency" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="有效期至" required><a-input v-model:value="form.valid_until" /></a-form-item></a-col>
        </a-row>
      </a-form>
    </a-modal>

    <a-modal v-model:open="convertVisible" title="制造报价转销售订单" :confirm-loading="busy" @ok="handleConvert">
      <a-form layout="vertical">
        <a-form-item label="订购数量（自动匹配阶梯单价）" required><a-input-number v-model:value="convertForm.order_quantity" class="w-full" :min="0.000001" /></a-form-item>
        <a-form-item label="备注"><a-input v-model:value="convertForm.remark" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
