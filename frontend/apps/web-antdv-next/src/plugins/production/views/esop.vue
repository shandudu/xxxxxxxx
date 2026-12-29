<script lang="ts" setup>
import type { MaterialOption } from '../../material/api';
import type { OperationOption } from '../../routing/api';
import type { WorkOrder } from '../api';
import type {
  EsopContentType,
  EsopDocument,
  FaiRecord,
  WorkOrderOperationEsop,
} from '../api/esop';

import { onMounted, reactive, ref } from 'vue';

import { message, Modal } from 'antdv-next';

import { $t } from '#/locales';

import { getMaterialOptionsApi } from '../../material/api';
import { getOperationOptionsApi } from '../../routing/api';
import { getWorkOrdersApi } from '../api';
import {
  approveFaiApi,
  confirmEsopApi,
  createEsopDocumentApi,
  getEsopDocumentsApi,
  getFaiListApi,
  getOrderEsopSnapshotsApi,
  obsoleteEsopDocumentApi,
  overrideFaiApi,
  publishEsopDocumentApi,
  rejectFaiApi,
  submitFaiApi,
  updateEsopDocumentApi,
} from '../api/esop';

const loading = ref(false);
const busy = ref(false);

const operations = ref<OperationOption[]>([]);
const materials = ref<MaterialOption[]>([]);
const workOrders = ref<WorkOrder[]>([]);
const documents = ref<EsopDocument[]>([]);
const snapshots = ref<WorkOrderOperationEsop[]>([]);
const faiRecords = ref<FaiRecord[]>([]);
const selectedOrderId = ref<number>();

const editingDocId = ref<number>();
const docForm = reactive({
  doc_code: '',
  doc_title: '',
  version: 'V1.0',
  operation_id: undefined as number | undefined,
  material_id: undefined as number | undefined,
  content_type: 'STEP_GUIDE' as EsopContentType,
  attachment_url: '',
  step_title: '上料与工装检查',
  step_instruction: '确认料卷批次号与模具状态正常',
  step_key_param: '',
  require_confirmation: true,
  require_fai: true,
  remark: '',
});

const faiModalOpen = ref(false);
const faiTarget = ref<{ operationId: number; orderId: number; opName: string }>();
const faiForm = reactive({
  sample_quantity: 1,
  param_name: '关键尺寸/外观',
  spec: '符合图纸公差',
  measured_value: '',
  passed: true,
  result_summary: '',
});

const reasonModalOpen = ref(false);
const reasonMode = ref<'override' | 'reject'>('reject');
const reasonTargetFaiId = ref<number>();
const reasonText = ref('');

const statusColor = (status?: string | null) => {
  if (status === 'ACTIVE' || status === 'APPROVED') return 'green';
  if (status === 'OVERRIDDEN') return 'orange';
  if (status === 'REJECTED' || status === 'OBSOLETE') return 'red';
  if (status === 'PENDING') return 'blue';
  return 'default';
};

async function loadMeta() {
  loading.value = true;
  try {
    const res = await Promise.allSettled([
      getOperationOptionsApi({ status: 'ACTIVE' }),
      getMaterialOptionsApi(),
      getWorkOrdersApi(),
      getEsopDocumentsApi(),
      getFaiListApi(),
    ]);
    if (res[0]?.status === 'fulfilled') operations.value = res[0].value;
    if (res[1]?.status === 'fulfilled') materials.value = res[1].value;
    if (res[2]?.status === 'fulfilled') {
      workOrders.value = res[2].value;
      if (!selectedOrderId.value && workOrders.value.length > 0) {
        selectedOrderId.value = workOrders.value[0]!.id;
      }
    }
    if (res[3]?.status === 'fulfilled') documents.value = res[3].value;
    if (res[4]?.status === 'fulfilled') faiRecords.value = res[4].value;
    if (selectedOrderId.value) {
      await loadOrderSnapshots();
    }
  } finally {
    loading.value = false;
  }
}

async function loadOrderSnapshots() {
  if (!selectedOrderId.value) {
    snapshots.value = [];
    return;
  }
  const [snapRes, faiRes] = await Promise.allSettled([
    getOrderEsopSnapshotsApi(selectedOrderId.value),
    getFaiListApi({ work_order_id: selectedOrderId.value }),
  ]);
  if (snapRes.status === 'fulfilled') snapshots.value = snapRes.value;
  if (faiRes.status === 'fulfilled') faiRecords.value = faiRes.value;
}

function resetDocForm() {
  editingDocId.value = undefined;
  docForm.doc_code = '';
  docForm.doc_title = '';
  docForm.version = 'V1.0';
  docForm.operation_id = undefined;
  docForm.material_id = undefined;
  docForm.content_type = 'STEP_GUIDE';
  docForm.attachment_url = '';
  docForm.step_title = '上料与工装检查';
  docForm.step_instruction = '确认料卷批次号与模具状态正常';
  docForm.step_key_param = '';
  docForm.require_confirmation = true;
  docForm.require_fai = true;
  docForm.remark = '';
}

function startEditDoc(doc: EsopDocument) {
  editingDocId.value = doc.id;
  docForm.doc_code = doc.doc_code;
  docForm.doc_title = doc.doc_title;
  docForm.version = doc.version;
  docForm.operation_id = doc.operation_id;
  docForm.material_id = doc.material_id ?? undefined;
  docForm.content_type = doc.content_type;
  docForm.attachment_url = doc.attachment_url || '';
  const firstStep = doc.steps[0];
  docForm.step_title = firstStep?.title || '';
  docForm.step_instruction = firstStep?.instruction || '';
  docForm.step_key_param = firstStep?.key_param || '';
  docForm.require_confirmation = doc.require_confirmation;
  docForm.require_fai = doc.require_fai;
  docForm.remark = doc.remark || '';
}

async function handleSaveDoc() {
  if (busy.value) return;
  if (!docForm.doc_code.trim() || !docForm.doc_title.trim() || !docForm.version.trim() || !docForm.operation_id) {
    return message.warning($t('production.esop.required'));
  }
  const payload = {
    doc_code: docForm.doc_code.trim(),
    doc_title: docForm.doc_title.trim(),
    version: docForm.version.trim(),
    operation_id: docForm.operation_id,
    material_id: docForm.material_id ?? null,
    content_type: docForm.content_type,
    attachment_url: docForm.attachment_url.trim() || null,
    steps:
      docForm.content_type === 'STEP_GUIDE' && docForm.step_title.trim() && docForm.step_instruction.trim()
        ? [
            {
              step_no: 1,
              title: docForm.step_title.trim(),
              instruction: docForm.step_instruction.trim(),
              key_param: docForm.step_key_param.trim() || null,
            },
          ]
        : [],
    require_confirmation: docForm.require_confirmation,
    require_fai: docForm.require_fai,
    remark: docForm.remark.trim() || null,
  };
  busy.value = true;
  try {
    if (editingDocId.value) {
      await updateEsopDocumentApi(editingDocId.value, payload);
    } else {
      await createEsopDocumentApi(payload);
    }
    message.success($t('production.esop.saved'));
    resetDocForm();
    documents.value = await getEsopDocumentsApi();
  } finally {
    busy.value = false;
  }
}

function handlePublish(doc: EsopDocument) {
  if (busy.value || doc.status !== 'DRAFT') return;
  Modal.confirm({
    title: `${$t('production.esop.publish')} ${doc.doc_code} ${doc.version}`,
    content: $t('production.esop.publishConfirm'),
    async onOk() {
      busy.value = true;
      try {
        await publishEsopDocumentApi(doc.id);
        message.success($t('production.esop.published'));
        documents.value = await getEsopDocumentsApi();
      } finally {
        busy.value = false;
      }
    },
  });
}

async function handleObsolete(doc: EsopDocument) {
  if (busy.value || doc.status === 'OBSOLETE') return;
  busy.value = true;
  try {
    await obsoleteEsopDocumentApi(doc.id);
    message.success($t('production.esop.obsoleted'));
    documents.value = await getEsopDocumentsApi();
  } finally {
    busy.value = false;
  }
}

async function handleConfirmSnapshot(snap: WorkOrderOperationEsop) {
  if (busy.value) return;
  busy.value = true;
  try {
    await confirmEsopApi(snap.work_order_id, snap.work_order_operation_id, {
      step_ack_count: snap.steps.length || 1,
    });
    message.success($t('production.esop.confirmed'));
    await loadOrderSnapshots();
  } finally {
    busy.value = false;
  }
}

function openFaiModal(snap: WorkOrderOperationEsop) {
  faiTarget.value = {
    orderId: snap.work_order_id,
    operationId: snap.work_order_operation_id,
    opName: `${snap.sequence_no} · ${snap.operation_name}`,
  };
  faiForm.sample_quantity = 1;
  faiForm.measured_value = '';
  faiForm.passed = true;
  faiForm.result_summary = '';
  faiModalOpen.value = true;
}

async function handleSubmitFai() {
  if (busy.value || !faiTarget.value || faiForm.sample_quantity <= 0) return;
  busy.value = true;
  try {
    await submitFaiApi(faiTarget.value.orderId, faiTarget.value.operationId, {
      sample_quantity: faiForm.sample_quantity,
      measurements: faiForm.measured_value.trim()
        ? [
            {
              param_name: faiForm.param_name.trim() || '关键尺寸',
              spec: faiForm.spec.trim() || '图纸标准',
              measured_value: faiForm.measured_value.trim(),
              passed: faiForm.passed,
            },
          ]
        : [],
      result_summary: faiForm.result_summary.trim() || undefined,
    });
    message.success($t('production.esop.faiSubmitted'));
    faiModalOpen.value = false;
    await loadOrderSnapshots();
  } finally {
    busy.value = false;
  }
}

async function handleApproveFai(fai: FaiRecord) {
  if (busy.value) return;
  busy.value = true;
  try {
    await approveFaiApi(fai.id, '首件核验通过');
    message.success($t('production.esop.faiApproved'));
    await loadOrderSnapshots();
  } finally {
    busy.value = false;
  }
}

function openReasonModal(faiId: number, mode: 'override' | 'reject') {
  reasonTargetFaiId.value = faiId;
  reasonMode.value = mode;
  reasonText.value = '';
  reasonModalOpen.value = true;
}

async function handleConfirmReason() {
  if (busy.value || !reasonTargetFaiId.value || reasonText.value.trim().length < 3) {
    return message.warning($t('production.esop.reasonRequired'));
  }
  busy.value = true;
  try {
    if (reasonMode.value === 'reject') {
      await rejectFaiApi(reasonTargetFaiId.value, reasonText.value.trim());
    } else {
      await overrideFaiApi(reasonTargetFaiId.value, reasonText.value.trim());
    }
    message.success($t('production.esop.saved'));
    reasonModalOpen.value = false;
    await loadOrderSnapshots();
  } finally {
    busy.value = false;
  }
}

onMounted(loadMeta);
</script>

<template>
  <div class="space-y-4">
    <a-card size="small" :title="$t('production.esop.library')">
      <a-form layout="vertical" class="mb-3">
        <div class="grid gap-3 md:grid-cols-4">
          <a-form-item :label="$t('production.esop.docCode')">
            <a-input v-model:value="docForm.doc_code" placeholder="ESOP-STAMP-01" />
          </a-form-item>
          <a-form-item :label="$t('production.esop.docTitle')">
            <a-input v-model:value="docForm.doc_title" placeholder="电池顶盖冲压作业指导书" />
          </a-form-item>
          <a-form-item :label="$t('production.esop.version')">
            <a-input v-model:value="docForm.version" placeholder="V1.0" />
          </a-form-item>
          <a-form-item :label="$t('production.esop.contentType')">
            <a-select
              v-model:value="docForm.content_type"
              :options="[
                { value: 'STEP_GUIDE', label: '分步图文 (STEP_GUIDE)' },
                { value: 'PDF', label: 'PDF 文档' },
                { value: 'IMAGE', label: '图纸图片 (IMAGE)' },
              ]"
            />
          </a-form-item>
          <a-form-item :label="$t('production.esop.operation')">
            <a-select
              v-model:value="docForm.operation_id"
              show-search
              option-filter-prop="label"
              :options="operations.map((o) => ({ value: o.id, label: `${o.code} · ${o.name}` }))"
            />
          </a-form-item>
          <a-form-item :label="$t('production.esop.material')">
            <a-select
              v-model:value="docForm.material_id"
              allow-clear
              show-search
              option-filter-prop="label"
              placeholder="留空=工序通用"
              :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))"
            />
          </a-form-item>
          <a-form-item :label="$t('production.esop.attachmentUrl')" class="md:col-span-2">
            <a-input v-model:value="docForm.attachment_url" placeholder="https://.../sop.pdf（PDF/IMAGE 必填）" />
          </a-form-item>
          <template v-if="docForm.content_type === 'STEP_GUIDE'">
            <a-form-item label="首步标题">
              <a-input v-model:value="docForm.step_title" />
            </a-form-item>
            <a-form-item label="关键参数">
              <a-input v-model:value="docForm.step_key_param" placeholder="如：冲压压力 80±5T" />
            </a-form-item>
            <a-form-item label="首步操作说明" class="md:col-span-2">
              <a-input v-model:value="docForm.step_instruction" />
            </a-form-item>
          </template>
        </div>
        <div class="flex flex-wrap items-center gap-4">
          <a-checkbox v-model:checked="docForm.require_confirmation">{{ $t('production.esop.requireConfirm') }}</a-checkbox>
          <a-checkbox v-model:checked="docForm.require_fai">{{ $t('production.esop.requireFai') }}</a-checkbox>
          <a-button type="primary" :loading="busy" :disabled="busy" @click="handleSaveDoc">
            {{ editingDocId ? $t('production.esop.updateDraft') : $t('production.esop.createDraft') }}
          </a-button>
          <a-button v-if="editingDocId" @click="resetDocForm">取消编辑</a-button>
          <a-button :loading="loading" @click="loadMeta">{{ $t('production.refresh') }}</a-button>
        </div>
      </a-form>

      <a-table :data-source="documents" row-key="id" size="small" :pagination="{ pageSize: 6 }" :scroll="{ x: 1000 }">
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'status'">
            <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
          </template>
          <template v-else-if="column.key === 'scope'">
            {{ record.operation_code }} · {{ record.operation_name }}
            <span v-if="record.material_code"> / {{ record.material_code }}</span>
            <span v-else class="text-xs opacity-60"> (工序通用)</span>
          </template>
          <template v-else-if="column.key === 'action'">
            <a-space>
              <a-button v-if="record.status === 'DRAFT'" size="small" @click="startEditDoc(record)">编辑</a-button>
              <a-button v-if="record.status === 'DRAFT'" size="small" type="primary" :disabled="busy" @click="handlePublish(record)">
                {{ $t('production.esop.publish') }}
              </a-button>
              <a-button v-if="record.status === 'ACTIVE'" size="small" danger :disabled="busy" @click="handleObsolete(record)">
                {{ $t('production.esop.obsolete') }}
              </a-button>
            </a-space>
          </template>
        </template>
        <a-table-column title="编码" data-index="doc_code" />
        <a-table-column title="标题" data-index="doc_title" />
        <a-table-column title="版本" data-index="version" />
        <a-table-column title="适用范围" key="scope" />
        <a-table-column title="类型" data-index="content_type" />
        <a-table-column title="状态" key="status" />
        <a-table-column title="操作" key="action" />
      </a-table>
    </a-card>

    <a-card size="small" :title="$t('production.esop.gateTitle')">
      <div class="mb-3 flex flex-wrap items-center gap-3">
        <a-select
          v-model:value="selectedOrderId"
          class="w-80"
          show-search
          option-filter-prop="label"
          placeholder="选择生产工单"
          :options="workOrders.map((w) => ({ value: w.id, label: `${w.work_order_no} · ${w.product_name_snapshot} (${w.status})` }))"
          @change="loadOrderSnapshots"
        />
        <a-button @click="loadOrderSnapshots">{{ $t('production.refresh') }}</a-button>
      </div>

      <a-table :data-source="snapshots" row-key="id" size="small" :pagination="false" class="mb-3" :scroll="{ x: 960 }">
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'confirmed'">
            <a-tag :color="record.confirmed_by_current_operator ? 'green' : 'orange'">
              {{ record.confirmed_by_current_operator ? '已确认' : '待确认' }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'fai'">
            <a-tag :color="statusColor(record.latest_fai_status)">
              {{ record.latest_fai_status || '未提报' }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'gate'">
            <a-tag :color="record.gate_passed ? 'green' : 'red'">
              {{ record.gate_passed ? '允许开工' : record.blocking_reason }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'action'">
            <a-space>
              <a-button
                v-if="!record.confirmed_by_current_operator && record.require_confirmation_snapshot"
                size="small"
                type="primary"
                :disabled="busy"
                @click="handleConfirmSnapshot(record)"
              >
                {{ $t('production.esop.confirm') }}
              </a-button>
              <a-button
                v-if="record.require_fai_snapshot && !['PENDING', 'APPROVED', 'OVERRIDDEN'].includes(record.latest_fai_status || '')"
                size="small"
                :disabled="busy"
                @click="openFaiModal(record)"
              >
                {{ $t('production.esop.submitFai') }}
              </a-button>
            </a-space>
          </template>
        </template>
        <a-table-column title="工序" data-index="operation_name" />
        <a-table-column title="冻结指导书" data-index="doc_title_snapshot" />
        <a-table-column title="版本" data-index="version_snapshot" />
        <a-table-column title="阅读确认" key="confirmed" />
        <a-table-column title="首件状态" key="fai" />
        <a-table-column title="开工门禁" key="gate" />
        <a-table-column title="操作" key="action" />
      </a-table>

      <a-table :data-source="faiRecords" row-key="id" size="small" :pagination="{ pageSize: 6 }" :scroll="{ x: 960 }">
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'status'">
            <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
          </template>
          <template v-else-if="column.key === 'action'">
            <a-space>
              <a-button v-if="record.status === 'PENDING'" size="small" type="primary" :disabled="busy" @click="handleApproveFai(record)">
                批准
              </a-button>
              <a-button v-if="record.status === 'PENDING'" size="small" danger :disabled="busy" @click="openReasonModal(record.id, 'reject')">
                驳回
              </a-button>
              <a-button
                v-if="record.status === 'PENDING' || record.status === 'REJECTED'"
                size="small"
                :disabled="busy"
                @click="openReasonModal(record.id, 'override')"
              >
                例外放行
              </a-button>
            </a-space>
          </template>
        </template>
        <a-table-column title="首件单号" data-index="fai_no" />
        <a-table-column title="工单" data-index="work_order_no" />
        <a-table-column title="工序" data-index="operation_name" />
        <a-table-column title="次序" data-index="attempt_no" />
        <a-table-column title="样件数" data-index="sample_quantity" />
        <a-table-column title="状态" key="status" />
        <a-table-column title="提报人ID" data-index="submitted_by" />
        <a-table-column title="说明/原因" data-index="decision_reason" />
        <a-table-column title="操作" key="action" />
      </a-table>
    </a-card>

    <a-modal v-model:open="faiModalOpen" title="提报首件检验 (FAI)" @ok="handleSubmitFai">
      <a-form layout="vertical">
        <a-form-item label="样件数量">
          <a-input-number v-model:value="faiForm.sample_quantity" class="w-full" :min="0.000001" />
        </a-form-item>
        <a-form-item label="检测项名称">
          <a-input v-model:value="faiForm.param_name" />
        </a-form-item>
        <a-form-item label="规格要求">
          <a-input v-model:value="faiForm.spec" />
        </a-form-item>
        <a-form-item label="实测值">
          <a-input v-model:value="faiForm.measured_value" />
        </a-form-item>
        <a-form-item label="结论">
          <a-checkbox v-model:checked="faiForm.passed">测量合格</a-checkbox>
        </a-form-item>
        <a-form-item label="备注摘要">
          <a-input v-model:value="faiForm.result_summary" />
        </a-form-item>
      </a-form>
    </a-modal>

    <a-modal
      v-model:open="reasonModalOpen"
      :title="reasonMode === 'reject' ? '驳回首件检验' : '授权例外放行'"
      @ok="handleConfirmReason"
    >
      <a-form layout="vertical">
        <a-form-item label="原因说明（必填，至少 3 个字）">
          <a-textarea v-model:value="reasonText" :rows="3" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
