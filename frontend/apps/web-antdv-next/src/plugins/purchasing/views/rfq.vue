<script lang="ts" setup>
import type { MaterialOption, UnitItem } from '../../material/api';
import type { SupplierOption } from '../api';
import type {
  RfqAward,
  RfqComparisonMatrix,
  RfqComparisonOffer,
  RfqDetail,
  RfqLineComparison,
} from '../api/rfq';

import { onMounted, reactive, ref } from 'vue';

import { message, Modal } from 'antdv-next';

import { $t } from '#/locales';

import { getMaterialOptionsApi, getMaterialUnitListApi } from '../../material/api';
import { getPurchasingSupplierOptionsApi } from '../api';
import {
  awardRfqQuoteApi,
  cancelRfqApi,
  closeRfqApi,
  convertAwardToPoApi,
  createRfqApi,
  getRfqApi,
  getRfqComparisonApi,
  getRfqsApi,
  publishRfqApi,
  submitQuotationApi,
} from '../api/rfq';

const loading = ref(false);
const busy = ref(false);
const subTab = ref('comparison');

const rfqs = ref<RfqDetail[]>([]);
const selectedRfq = ref<RfqDetail>();
const comparison = ref<RfqComparisonMatrix>();
const suppliers = ref<SupplierOption[]>([]);
const materials = ref<MaterialOption[]>([]);
const units = ref<UnitItem[]>([]);

const createVisible = ref(false);
const quoteVisible = ref(false);
const awardVisible = ref(false);
const convertVisible = ref(false);

const createForm = reactive({
  title: '',
  base_currency: 'CNY',
  source_type: 'MANUAL',
  source_ref_no: '',
  material_id: undefined as number | undefined,
  requested_quantity: 100,
  remark: '',
});

const quoteForm = reactive({
  supplier_id: undefined as number | undefined,
  rfq_line_id: undefined as number | undefined,
  currency: 'CNY',
  exchange_rate: 1,
  quote_unit_id: undefined as number | undefined,
  unit_conversion_factor: 1,
  unit_price: 0,
  tax_rate: 0.13,
  moq: undefined as number | undefined,
  lead_time_days: 7,
  valid_until: '',
  payment_terms: '月结30天',
  remark: '',
});

const awardTarget = ref<{ line: RfqLineComparison; offer: RfqComparisonOffer }>();
const awardForm = reactive({
  awarded_quantity: 1,
  selection_reason: '',
});

const convertTarget = ref<RfqAward>();
const convertForm = reactive({
  convert_quantity: undefined as number | undefined,
  remark: '',
});

const rfqColumns = [
  { title: '询价单号', dataIndex: 'rfq_no', key: 'rfq_no' },
  { title: '标题', dataIndex: 'title', key: 'title' },
  { title: '本位币', dataIndex: 'base_currency', key: 'base_currency', width: 80 },
  { title: '来源', dataIndex: 'source_type', key: 'source_type', width: 130 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 120 },
  { title: '操作', key: 'action', width: 220 },
];

const offerColumns = () => [
  { title: '排名', dataIndex: 'rank', key: 'rank', width: 60 },
  { title: '供应商', dataIndex: 'supplier_name', key: 'supplier_name' },
  { title: '版本', dataIndex: 'version_no', key: 'version_no', width: 65 },
  { title: '原报价', key: 'raw_price', width: 160 },
  {
    title: `折算含税(${comparison.value?.base_currency ?? 'CNY'})`,
    dataIndex: 'normalized_unit_price',
    key: 'normalized_unit_price',
  },
  { title: '折算未税', dataIndex: 'normalized_excl_tax_price', key: 'normalized_excl_tax_price' },
  { title: '交期(天)', dataIndex: 'lead_time_days', key: 'lead_time_days', width: 80 },
  { title: 'SQM', key: 'sqm', width: 100 },
  { title: 'OTIF%', dataIndex: 'otif_rate', key: 'otif_rate', width: 80 },
  { title: 'AVL', dataIndex: 'avl_status', key: 'avl_status', width: 120 },
  { title: '资格', key: 'eligible', width: 180 },
  { title: '操作', key: 'action', width: 90 },
];

const quoteColumns = [
  { title: '报价单号', dataIndex: 'quote_no', key: 'quote_no' },
  { title: '供应商', dataIndex: 'supplier_name_snapshot', key: 'supplier_name_snapshot' },
  { title: '版本', dataIndex: 'version_no', key: 'version_no', width: 70 },
  { title: '币种/汇率', key: 'fx', width: 140 },
  { title: '有效期至', dataIndex: 'valid_until', key: 'valid_until' },
  { title: '状态', dataIndex: 'status', key: 'status', width: 110 },
];

const awardColumns = [
  { title: '定点单号', dataIndex: 'award_no', key: 'award_no' },
  { title: '供应商', dataIndex: 'supplier_name_snapshot', key: 'supplier_name_snapshot' },
  { title: '定点量', dataIndex: 'awarded_quantity', key: 'awarded_quantity', width: 95 },
  { title: '已转量', dataIndex: 'converted_quantity', key: 'converted_quantity', width: 95 },
  { title: '折算单价', dataIndex: 'normalized_unit_price_snapshot', key: 'normalized_unit_price_snapshot', width: 110 },
  { title: '选择依据', dataIndex: 'selection_reason', key: 'selection_reason' },
  { title: '最近 PO', dataIndex: 'last_po_no', key: 'last_po_no', width: 170 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 150 },
  { title: '操作', key: 'action', width: 110 },
];

const statusColor = (status: string) => {
  if (status === 'CONVERTED' || status === 'AWARDED') return 'green';
  if (status === 'EVALUATING' || status === 'PARTIALLY_CONVERTED') return 'blue';
  if (status === 'OPEN') return 'cyan';
  if (status === 'CANCELLED') return 'red';
  if (status === 'CLOSED' || status === 'SUPERSEDED') return 'default';
  return 'orange';
};

async function loadOptions() {
  const res = await Promise.allSettled([
    getPurchasingSupplierOptionsApi(),
    getMaterialOptionsApi(),
    getMaterialUnitListApi(),
  ]);
  if (res[0]?.status === 'fulfilled') suppliers.value = res[0].value;
  if (res[1]?.status === 'fulfilled') materials.value = res[1].value;
  if (res[2]?.status === 'fulfilled') units.value = res[2].value;
}

async function refreshSelected(rfqId: number) {
  const [detail, matrix] = await Promise.all([getRfqApi(rfqId), getRfqComparisonApi(rfqId)]);
  selectedRfq.value = detail;
  comparison.value = matrix;
}

async function loadRfqs() {
  loading.value = true;
  try {
    rfqs.value = await getRfqsApi();
    if (selectedRfq.value) {
      await refreshSelected(selectedRfq.value.id);
    }
  } finally {
    loading.value = false;
  }
}

async function selectRfq(item: RfqDetail) {
  loading.value = true;
  try {
    await refreshSelected(item.id);
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  createForm.title = '';
  createForm.base_currency = 'CNY';
  createForm.source_type = 'MANUAL';
  createForm.source_ref_no = '';
  createForm.material_id = undefined;
  createForm.requested_quantity = 100;
  createForm.remark = '';
  createVisible.value = true;
}

async function handleCreate() {
  if (!createForm.title.trim() || !createForm.material_id) {
    return message.warning($t('purchasing.rfq.required'));
  }
  busy.value = true;
  try {
    const created = await createRfqApi({
      title: createForm.title.trim(),
      base_currency: createForm.base_currency.toUpperCase(),
      source_type: createForm.source_type,
      source_ref_no: createForm.source_ref_no || undefined,
      remark: createForm.remark || undefined,
      lines: [
        {
          material_id: createForm.material_id,
          requested_quantity: createForm.requested_quantity,
        },
      ],
    });
    createVisible.value = false;
    await loadRfqs();
    await refreshSelected(created.id);
    message.success($t('purchasing.rfq.created'));
  } finally {
    busy.value = false;
  }
}

async function handlePublish(rfq: RfqDetail) {
  busy.value = true;
  try {
    await publishRfqApi(rfq.id);
    await loadRfqs();
    await refreshSelected(rfq.id);
    message.success($t('purchasing.rfq.published'));
  } finally {
    busy.value = false;
  }
}

async function handleClose(rfq: RfqDetail) {
  Modal.confirm({
    title: $t('purchasing.rfq.closeConfirm'),
    async onOk() {
      await closeRfqApi(rfq.id);
      await loadRfqs();
      await refreshSelected(rfq.id);
    },
  });
}

async function handleCancel(rfq: RfqDetail) {
  Modal.confirm({
    title: $t('purchasing.rfq.cancelConfirm'),
    async onOk() {
      await cancelRfqApi(rfq.id);
      await loadRfqs();
      await refreshSelected(rfq.id);
    },
  });
}

function openQuote() {
  if (!selectedRfq.value || !selectedRfq.value.lines.length) return;
  const line = selectedRfq.value.lines[0]!;
  const future = new Date(Date.now() + 30 * 24 * 3600 * 1000).toISOString().slice(0, 19);
  quoteForm.supplier_id = undefined;
  quoteForm.rfq_line_id = line.id;
  quoteForm.currency = selectedRfq.value.base_currency;
  quoteForm.exchange_rate = 1;
  quoteForm.quote_unit_id = line.unit_id;
  quoteForm.unit_conversion_factor = 1;
  quoteForm.unit_price = 10;
  quoteForm.tax_rate = 0.13;
  quoteForm.moq = undefined;
  quoteForm.lead_time_days = 7;
  quoteForm.valid_until = future;
  quoteForm.payment_terms = '月结30天';
  quoteForm.remark = '';
  quoteVisible.value = true;
}

async function handleSubmitQuote() {
  if (!selectedRfq.value || !quoteForm.supplier_id || !quoteForm.rfq_line_id || !quoteForm.valid_until) {
    return message.warning($t('purchasing.rfq.quoteRequired'));
  }
  busy.value = true;
  try {
    await submitQuotationApi(selectedRfq.value.id, {
      supplier_id: quoteForm.supplier_id,
      currency: quoteForm.currency.toUpperCase(),
      exchange_rate: quoteForm.exchange_rate,
      valid_until: new Date(quoteForm.valid_until).toISOString(),
      payment_terms: quoteForm.payment_terms || undefined,
      remark: quoteForm.remark || undefined,
      lines: [
        {
          rfq_line_id: quoteForm.rfq_line_id,
          quote_unit_id: quoteForm.quote_unit_id,
          unit_conversion_factor: quoteForm.unit_conversion_factor,
          unit_price: quoteForm.unit_price,
          tax_rate: quoteForm.tax_rate,
          moq: quoteForm.moq || undefined,
          lead_time_days: quoteForm.lead_time_days,
        },
      ],
    });
    quoteVisible.value = false;
    await loadRfqs();
    subTab.value = 'comparison';
    message.success($t('purchasing.rfq.quoted'));
  } finally {
    busy.value = false;
  }
}

function openAward(line: RfqLineComparison, offer: RfqComparisonOffer) {
  const remaining = Number(line.requested_quantity) - Number(line.awarded_quantity);
  awardTarget.value = { line, offer };
  awardForm.awarded_quantity = remaining > 0 ? remaining : 1;
  awardForm.selection_reason = '';
  awardVisible.value = true;
}

async function handleAward() {
  if (!selectedRfq.value || !awardTarget.value || awardForm.selection_reason.trim().length < 2) {
    return message.warning($t('purchasing.rfq.awardReasonRequired'));
  }
  busy.value = true;
  try {
    await awardRfqQuoteApi(selectedRfq.value.id, {
      rfq_line_id: awardTarget.value.line.rfq_line_id,
      quotation_line_id: awardTarget.value.offer.quotation_line_id,
      awarded_quantity: awardForm.awarded_quantity,
      selection_reason: awardForm.selection_reason.trim(),
    });
    awardVisible.value = false;
    await loadRfqs();
    subTab.value = 'awards';
    message.success($t('purchasing.rfq.awarded'));
  } finally {
    busy.value = false;
  }
}

function openConvert(award: RfqAward) {
  const remaining = Number(award.awarded_quantity) - Number(award.converted_quantity);
  convertTarget.value = award;
  convertForm.convert_quantity = remaining > 0 ? remaining : undefined;
  convertForm.remark = '';
  convertVisible.value = true;
}

async function handleConvert() {
  if (!convertTarget.value || !selectedRfq.value) return;
  busy.value = true;
  try {
    const res = await convertAwardToPoApi(convertTarget.value.id, {
      convert_quantity: convertForm.convert_quantity,
      remark: convertForm.remark || undefined,
    });
    convertVisible.value = false;
    await loadRfqs();
    message.success(`${$t('purchasing.rfq.converted')}: ${res.last_po_no ?? ''}`);
  } finally {
    busy.value = false;
  }
}

onMounted(async () => {
  await loadOptions();
  await loadRfqs();
});
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex gap-2">
        <a-button type="primary" @click="openCreate">{{ $t('purchasing.rfq.create') }}</a-button>
        <a-button @click="loadRfqs">{{ $t('purchasing.refresh') }}</a-button>
      </div>
      <a-tag color="blue">支持跨币种汇率 / 跨单位换算 + SQM / OTIF / AVL 综合比价</a-tag>
    </div>

    <a-table
      :loading="loading"
      :columns="rfqColumns"
      :data-source="rfqs"
      row-key="id"
      size="small"
      :pagination="{ pageSize: 10 }"
      :custom-row="(record: RfqDetail) => ({ onClick: () => selectRfq(record) })"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'status'">
          <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
        </template>
        <template v-else-if="column.key === 'action'">
          <a-space>
            <a-button size="small" type="link" @click.stop="selectRfq(record)">查看</a-button>
            <a-button v-if="record.status === 'DRAFT'" size="small" type="link" @click.stop="handlePublish(record)">
              发布
            </a-button>
            <a-button
              v-if="['OPEN', 'EVALUATING', 'AWARDED', 'CONVERTED'].includes(record.status)"
              size="small"
              type="link"
              @click.stop="handleClose(record)"
            >
              关闭
            </a-button>
            <a-button
              v-if="!['CANCELLED', 'CONVERTED', 'CLOSED'].includes(record.status)"
              size="small"
              danger
              type="link"
              @click.stop="handleCancel(record)"
            >
              取消
            </a-button>
          </a-space>
        </template>
      </template>
    </a-table>

    <a-card v-if="selectedRfq" size="small" :title="`${selectedRfq.rfq_no} · ${selectedRfq.title}`">
      <template #extra>
        <a-space>
          <a-tag :color="statusColor(selectedRfq.status)">{{ selectedRfq.status }}</a-tag>
          <a-button
            v-if="['OPEN', 'EVALUATING'].includes(selectedRfq.status)"
            size="small"
            type="primary"
            @click="openQuote"
          >
            {{ $t('purchasing.rfq.addQuote') }}
          </a-button>
        </a-space>
      </template>

      <a-tabs v-model:active-key="subTab">
        <a-tab-pane key="comparison" tab="比价矩阵（折算单价 + SQM / OTIF / AVL）">
          <div v-for="line in comparison?.lines ?? []" :key="line.rfq_line_id" class="mb-4">
            <div class="mb-2 flex items-center gap-3 font-medium">
              <span>#{{ line.line_no }} {{ line.material_code }} · {{ line.material_name }}</span>
              <a-tag>需求 {{ line.requested_quantity }} {{ line.unit_code }}</a-tag>
              <a-tag color="green">已定点 {{ line.awarded_quantity }}</a-tag>
              <a-tag color="blue">已转 PO {{ line.converted_quantity }}</a-tag>
            </div>
            <a-table
              :columns="offerColumns()"
              :data-source="line.offers"
              row-key="quotation_line_id"
              size="small"
              :pagination="false"
            >
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'version_no'">v{{ record.version_no }}</template>
                <template v-else-if="column.key === 'raw_price'">
                  {{ record.unit_price }} {{ record.currency }}/{{ record.quote_unit_code }}
                </template>
                <template v-else-if="column.key === 'sqm'">
                  {{ record.sqm_score ?? '-' }} {{ record.sqm_grade ? `(${record.sqm_grade})` : '' }}
                </template>
                <template v-else-if="column.key === 'otif_rate'">{{ record.otif_rate ?? '-' }}</template>
                <template v-else-if="column.key === 'eligible'">
                  <a-tag v-if="record.eligible_for_award" color="green">可定点</a-tag>
                  <a-tag v-else color="red">{{ record.ineligible_reasons.join(', ') }}</a-tag>
                </template>
                <template v-else-if="column.key === 'action'">
                  <a-button
                    v-if="record.eligible_for_award && ['OPEN', 'EVALUATING', 'AWARDED'].includes(selectedRfq.status)"
                    size="small"
                    type="link"
                    @click="openAward(line, record as RfqComparisonOffer)"
                  >
                    定点
                  </a-button>
                </template>
              </template>
            </a-table>
          </div>
        </a-tab-pane>

        <a-tab-pane key="quotations" tab="报价版本历史">
          <a-table
            :columns="quoteColumns"
            :data-source="selectedRfq.quotations"
            row-key="id"
            size="small"
            :pagination="false"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'version_no'">v{{ record.version_no }}</template>
              <template v-else-if="column.key === 'fx'">{{ record.currency }} × {{ record.exchange_rate }}</template>
              <template v-else-if="column.key === 'status'">
                <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
              </template>
            </template>
          </a-table>
        </a-tab-pane>

        <a-tab-pane key="awards" tab="定点记录与转采购订单">
          <a-table
            :columns="awardColumns"
            :data-source="selectedRfq.awards"
            row-key="id"
            size="small"
            :pagination="false"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'status'">
                <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
              </template>
              <template v-else-if="column.key === 'action'">
                <a-button
                  v-if="
                    Number(record.converted_quantity) < Number(record.awarded_quantity) &&
                    record.status !== 'CANCELLED'
                  "
                  size="small"
                  type="primary"
                  @click="openConvert(record as RfqAward)"
                >
                  转 PO
                </a-button>
              </template>
            </template>
          </a-table>
        </a-tab-pane>
      </a-tabs>
    </a-card>

    <a-modal v-model:open="createVisible" :title="$t('purchasing.rfq.create')" :confirm-loading="busy" @ok="handleCreate">
      <a-form layout="vertical">
        <a-form-item label="询价标题" required><a-input v-model:value="createForm.title" /></a-form-item>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="本位币"><a-input v-model:value="createForm.base_currency" /></a-form-item></a-col>
          <a-col :span="12">
            <a-form-item label="来源类型">
              <a-select
                v-model:value="createForm.source_type"
                :options="[
                  { label: '手工发起', value: 'MANUAL' },
                  { label: 'MRP 建议', value: 'MRP_SUGGESTION' },
                  { label: '采购申请', value: 'PURCHASE_REQUEST' },
                ]"
              />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="来源单号"><a-input v-model:value="createForm.source_ref_no" /></a-form-item>
        <a-form-item label="物料" required>
          <a-select
            v-model:value="createForm.material_id"
            show-search
            :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))"
          />
        </a-form-item>
        <a-form-item label="需求数量" required>
          <a-input-number v-model:value="createForm.requested_quantity" class="w-full" :min="0.000001" />
        </a-form-item>
        <a-form-item label="备注"><a-textarea v-model:value="createForm.remark" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="quoteVisible" :title="$t('purchasing.rfq.addQuote')" :confirm-loading="busy" @ok="handleSubmitQuote">
      <a-form layout="vertical">
        <a-form-item label="供应商" required>
          <a-select
            v-model:value="quoteForm.supplier_id"
            show-search
            :options="suppliers.map((s) => ({ value: s.id, label: `${s.code} · ${s.name}` }))"
          />
        </a-form-item>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="报价币种"><a-input v-model:value="quoteForm.currency" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="对本位币汇率"><a-input-number v-model:value="quoteForm.exchange_rate" class="w-full" :min="0.000001" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="12">
            <a-form-item label="报价单位">
              <a-select
                v-model:value="quoteForm.quote_unit_id"
                show-search
                :options="units.map((u) => ({ value: u.id, label: `${u.unit_code} · ${u.unit_name}` }))"
              />
            </a-form-item>
          </a-col>
          <a-col :span="12"><a-form-item label="单位换算系数(1报价单位=X基本单位)"><a-input-number v-model:value="quoteForm.unit_conversion_factor" class="w-full" :min="0.000001" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="8"><a-form-item label="含税报价单价" required><a-input-number v-model:value="quoteForm.unit_price" class="w-full" :min="0" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="税率(如0.13)"><a-input-number v-model:value="quoteForm.tax_rate" class="w-full" :min="0" :max="0.99" :step="0.01" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="交期(天)"><a-input-number v-model:value="quoteForm.lead_time_days" class="w-full" :min="0" /></a-form-item></a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="12"><a-form-item label="MOQ(可选)"><a-input-number v-model:value="quoteForm.moq" class="w-full" :min="0.000001" /></a-form-item></a-col>
          <a-col :span="12"><a-form-item label="有效期至" required><a-input v-model:value="quoteForm.valid_until" placeholder="2027-01-31T00:00:00" /></a-form-item></a-col>
        </a-row>
        <a-form-item label="付款条件"><a-input v-model:value="quoteForm.payment_terms" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="awardVisible" title="比价定点审批" :confirm-loading="busy" @ok="handleAward">
      <a-form layout="vertical">
        <a-form-item label="定点数量" required><a-input-number v-model:value="awardForm.awarded_quantity" class="w-full" :min="0.000001" /></a-form-item>
        <a-form-item label="选择依据（必填，生成不可变审计快照）" required><a-textarea v-model:value="awardForm.selection_reason" :rows="3" /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="convertVisible" title="定点转采购订单" :confirm-loading="busy" @ok="handleConvert">
      <a-form layout="vertical">
        <a-form-item label="本次转单数量"><a-input-number v-model:value="convertForm.convert_quantity" class="w-full" :min="0.000001" /></a-form-item>
        <a-form-item label="备注"><a-textarea v-model:value="convertForm.remark" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
