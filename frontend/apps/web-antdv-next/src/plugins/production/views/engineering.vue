<script setup lang="ts">
import type { BomOption } from '../../bom/api';
import type { MaterialOption } from '../../material/api';
import type { RoutingOption } from '../../routing/api';
import type {
  ConfirmEcoImpact, CreateEco, EcoAction, EcoActionInput, EcoDetail,
  EcoImpact, EcoImpactPage, EcoPage, EcoPreviewPage, EcoStatus,
} from '../api/engineering';

import { computed, onMounted, ref } from 'vue';
import { message } from 'antdv-next';
import { $t } from '#/locales';
import { getConfigurableTip } from '#/utils/dict';
import { generateUuid } from '#/utils/uuid';
import { getMaterialOptionsApi } from '../../material/api';
import {
  actEco, confirmEcoImpact, createEco, getEco, getEcoImpacts,
  getEcoPolicy, getEcoPreview, getEcos, getEcoSourceOptions, saveEcoPolicy,
} from '../api/engineering';

type PendingRequest =
  | { kind: 'create'; body: CreateEco }
  | { kind: 'policy'; id: number; body: { required: boolean } }
  | { kind: 'action'; id: number; action: EcoAction; body: EcoActionInput }
  | { kind: 'impact'; id: number; impactId: number; body: ConfirmEcoImpact };

const t = (name: string) => $t(`production.eco.${name}`);
const tip = (name: string) => getConfigurableTip(`production.eco.${name}`, `production.eco.${name}`);
const statuses: EcoStatus[] = ['DRAFT', 'SUBMITTED', 'APPROVED', 'APPLIED', 'CANCELLED'];
const materials = ref<MaterialOption[]>([]);
const materialId = ref<number>(), filterMaterial = ref<number>(), filterStatus = ref<EcoStatus>();
const policyRequired = ref(false), policyLoaded = ref(false), sourceLoading = ref(false);
const boms = ref<BomOption[]>([]), routings = ref<RoutingOption[]>([]);
const sourceBom = ref<number>(), sourceRouting = ref<number>();
const form = ref({ bomCode: '', bomVersion: '', routingCode: '', routingVersion: '', effectiveAt: new Date().toISOString(), reason: '' });
const changes = ref<EcoPage>({ items: [], total: 0, page: 1, size: 20 });
const current = ref<EcoDetail>();
const impacts = ref<EcoImpactPage>({ items: [], total: 0, pending: 0, page: 1, size: 20 });
const preview = ref<EcoPreviewPage>({ items: [], total: 0, page: 1, size: 20 });
const previewLoaded = ref(false), impactsLoaded = ref(false);
const loading = ref(false), selecting = ref(false), infoLoading = ref(false), busy = ref(false);
const pending = ref<PendingRequest>(), actionReason = ref('');
const impactReasons = ref<Record<number, string>>({});
const guarded = computed(() => busy.value || !!pending.value || loading.value || selecting.value || sourceLoading.value || infoLoading.value);
let sourceRequest = 0, detailRequest = 0, impactRequest = 0, previewRequest = 0, listRequest = 0;
const detailTab = ref('difference');
const key = (kind: string) => `ECO-${kind}-${generateUuid()}`;
const asJson = (value: unknown) => JSON.stringify(value, null, 2) ?? '-';

function definitive(error: unknown) {
  const value = error as { code?: number; response?: { status?: number; data?: { code?: number } } };
  return [400, 401, 403, 404, 409, 422].includes(Number(value.response?.data?.code ?? value.response?.status ?? value.code));
}
function resetFacts() {
  ++impactRequest; ++previewRequest;
  impacts.value = { items: [], total: 0, pending: 0, page: 1, size: 20 };
  preview.value = { items: [], total: 0, page: 1, size: 20 };
  previewLoaded.value = false; impactsLoaded.value = false; impactReasons.value = {};
}
async function productChanged() {
  if (busy.value || pending.value) return;
  const request = ++sourceRequest, id = materialId.value;
  boms.value = []; routings.value = []; sourceBom.value = undefined; sourceRouting.value = undefined;
  policyLoaded.value = false; policyRequired.value = false;
  if (!id) return;
  sourceLoading.value = true;
  try {
    const [policy, [bomOptions, routingOptions]] = await Promise.all([getEcoPolicy(id), getEcoSourceOptions(id)]);
    if (request !== sourceRequest) return;
    boms.value = bomOptions.filter(value => value.is_default && value.status === 'ACTIVE');
    routings.value = routingOptions.filter(value => value.is_default && value.routing_type === 'STANDARD');
    sourceBom.value = boms.value.length === 1 ? boms.value[0]?.id : undefined;
    sourceRouting.value = routings.value.length === 1 ? routings.value[0]?.id : undefined;
    policyRequired.value = policy.required; policyLoaded.value = true;
  } finally { if (request === sourceRequest) sourceLoading.value = false; }
}
async function refreshList(force = false) {
  if ((!force && guarded.value) || loading.value) return;
  const request = ++listRequest;
  const params = { page: changes.value.page, size: changes.value.size, status: filterStatus.value, material_id: filterMaterial.value };
  loading.value = true;
  try {
    const page = await getEcos(params);
    if (request === listRequest) changes.value = page;
  } finally { if (request === listRequest) loading.value = false; }
}
async function choose(id: number) {
  if (guarded.value) return;
  const request = ++detailRequest;
  current.value = undefined; actionReason.value = ''; detailTab.value = 'difference'; resetFacts(); selecting.value = true;
  try { const value = await getEco(id); if (request === detailRequest) current.value = value; }
  finally { if (request === detailRequest) selecting.value = false; }
  if (current.value?.id === id && current.value.status === 'APPLIED') await loadImpacts();
}
async function loadImpacts(page = impacts.value.page, size = impacts.value.size) {
  const id = current.value?.id;
  if (!id || guarded.value || current.value?.status !== 'APPLIED') return;
  const request = ++impactRequest;
  impactsLoaded.value = false; infoLoading.value = true;
  try {
    const value = await getEcoImpacts(id, page, size);
    if (request === impactRequest && current.value?.id === id) { impacts.value = value; impactsLoaded.value = true; }
  } finally { if (request === impactRequest) infoLoading.value = false; }
}
async function loadPreview(page = preview.value.page, size = preview.value.size) {
  const id = current.value?.id;
  if (!id || guarded.value || current.value?.status === 'APPLIED') return;
  const request = ++previewRequest;
  previewLoaded.value = false; infoLoading.value = true;
  try {
    const value = await getEcoPreview(id, page, size);
    if (request === previewRequest && current.value?.id === id) { preview.value = value; previewLoaded.value = true; }
  } finally { if (request === previewRequest) infoLoading.value = false; }
}
async function mutate(request: PendingRequest) {
  if (busy.value) return;
  pending.value = request; busy.value = true;
  try {
    if (request.kind === 'policy') {
      const value = await saveEcoPolicy(request.id, request.body);
      if (materialId.value === request.id) { policyRequired.value = value.required; policyLoaded.value = true; }
    } else if (request.kind === 'create') {
      ++detailRequest; resetFacts(); current.value = await createEco(request.body);
    } else if (request.kind === 'action') {
      ++detailRequest; resetFacts(); current.value = await actEco(request.id, request.action, request.body);
      actionReason.value = '';
    } else {
      await confirmEcoImpact(request.id, request.impactId, request.body);
      delete impactReasons.value[request.impactId];
    }
    pending.value = undefined; message.success(tip('saved'));
  } catch (error) {
    if (definitive(error)) {
      pending.value = undefined;
      if (request.kind === 'policy') policyLoaded.value = false;
    }
    throw error;
  }
  finally { busy.value = false; }
  await refreshList(true);
  if (current.value?.status === 'APPLIED') await loadImpacts();
}
function savePolicy() {
  if (guarded.value || !materialId.value || !policyLoaded.value) return;
  return mutate({ kind: 'policy', id: materialId.value, body: { required: policyRequired.value } });
}
function create() {
  if (guarded.value) return;
  const value = form.value;
  const codes = [value.bomCode, value.bomVersion, value.routingCode, value.routingVersion].map(item => item.trim().toUpperCase());
  const iso = value.effectiveAt.trim();
  // Explicit offset is required, avoiding browser/local timezone ambiguity.
  const validIso = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/u.test(iso) && Number.isFinite(Date.parse(iso));
  if (!sourceBom.value || !sourceRouting.value || !validIso || value.reason.trim().length < 3 ||
      codes.some(item => !/^[A-Z0-9_.-]+$/u.test(item)) ||
      !/^[A-Z0-9_-]+$/u.test(codes[2]!) ||
      codes[0]!.length > 80 || codes[2]!.length > 80 || codes[1]!.length > 30 || codes[3]!.length > 30) return message.warning(tip('required'));
  return mutate({ kind: 'create', body: {
    source_bom_id: sourceBom.value, source_routing_id: sourceRouting.value,
    new_bom_code: codes[0]!, new_bom_version: codes[1]!,
    new_routing_code: codes[2]!, new_routing_version: codes[3]!,
    effective_at: iso, reason: value.reason.trim(), idempotency_key: key('CREATE'),
  } });
}
function act(action: EcoAction) {
  if (!current.value || guarded.value) return;
  if (actionReason.value.trim().length < 3) return message.warning(tip('reasonRequired'));
  return mutate({ kind: 'action', id: current.value.id, action, body: {
    expected_version: current.value.version, reason: actionReason.value.trim(), idempotency_key: key(action.toUpperCase()),
  } });
}
function confirm(item: EcoImpact) {
  if (!current.value || guarded.value || item.decision !== 'PENDING') return;
  const reason = impactReasons.value[item.id]?.trim() ?? '';
  if (reason.length < 3) return message.warning(tip('reasonRequired'));
  const decision = item.entity_type === 'WORK_ORDER' ? 'KEEP_OLD' : item.entity_type === 'PLANNED_ORDER' ? 'REPLAN_ACK' : undefined;
  if (!decision) return;
  return mutate({ kind: 'impact', id: current.value.id, impactId: item.id, body: { decision, reason, idempotency_key: key('IMPACT') } });
}
async function filterChanged() { if (guarded.value || loading.value) return; changes.value.page = 1; await refreshList(); }
async function pageChanged(page: number, size: number) { if (guarded.value || loading.value) return; changes.value.page = page; changes.value.size = size; await refreshList(); }
onMounted(async () => { materials.value = await getMaterialOptionsApi({ producible: true }); await refreshList(); });
</script>

<template>
  <div class="space-y-4">
    <a-alert type="info" :message="tip('scope')" :description="tip('permissionsTip')" show-icon />
    <a-alert v-if="pending" type="warning" :message="tip('pending')" show-icon>
      <template #action><a-button :loading="busy" :disabled="busy" @click="mutate(pending!)">{{ t('retry') }}</a-button></template>
    </a-alert>
    <a-card size="small" :title="t('policy')">
      <div class="flex flex-wrap items-center gap-3">
        <a-select v-model:value="materialId" class="w-80" show-search option-filter-prop="label" :disabled="guarded" :options="materials.map(item => ({ value: item.id, label: `${item.code} · ${item.name}` }))" @change="productChanged" />
        <a-switch v-model:checked="policyRequired" :disabled="guarded || !policyLoaded" />
        <span>{{ t('requiredPolicy') }}</span>
        <a-button :disabled="guarded || !policyLoaded" :loading="busy" @click="savePolicy">{{ t('save') }}</a-button>
        <a-button :disabled="guarded || !materialId" @click="productChanged">{{ t('reloadSources') }}</a-button>
      </div>
      <p class="mt-2 text-muted-foreground">{{ tip('policyTip') }}</p>
    </a-card>
    <a-card size="small" :title="t('create')">
      <a-form layout="vertical">
        <div class="grid gap-3 md:grid-cols-2">
          <a-form-item :label="t('sourceBom')" required><a-select v-model:value="sourceBom" :disabled="guarded" :options="boms.map(item => ({ value: item.id, label: `#${item.id} · ${item.bom_code} / ${item.bom_version}` }))" /></a-form-item>
          <a-form-item :label="t('sourceRouting')" required><a-select v-model:value="sourceRouting" :disabled="guarded" :options="routings.map(item => ({ value: item.id, label: `#${item.id} · ${item.code} / ${item.version}` }))" /></a-form-item>
          <a-form-item :label="t('newBomCode')" required><a-input v-model:value="form.bomCode" :disabled="guarded" :maxlength="80" /></a-form-item>
          <a-form-item :label="t('newBomVersion')" required><a-input v-model:value="form.bomVersion" :disabled="guarded" :maxlength="30" /></a-form-item>
          <a-form-item :label="t('newRoutingCode')" required><a-input v-model:value="form.routingCode" :disabled="guarded" :maxlength="80" /></a-form-item>
          <a-form-item :label="t('newRoutingVersion')" required><a-input v-model:value="form.routingVersion" :disabled="guarded" :maxlength="30" /></a-form-item>
        </div>
        <a-form-item :label="t('effectiveAt')" required><a-input v-model:value="form.effectiveAt" :disabled="guarded" :maxlength="50" placeholder="2026-10-01T09:00:00+08:00" /><p class="mt-1 text-muted-foreground">{{ tip('dateTip') }}</p></a-form-item>
        <a-form-item :label="t('reason')" required><a-textarea v-model:value="form.reason" :disabled="guarded" :maxlength="1000" :rows="2" /></a-form-item>
        <a-alert v-if="materialId && policyLoaded && (!sourceBom || !sourceRouting)" class="mb-3" type="warning" :message="tip('sourceMissing')" />
        <a-button type="primary" :disabled="guarded || !sourceBom || !sourceRouting" :loading="busy" @click="create">{{ t('create') }}</a-button>
      </a-form>
    </a-card>
    <a-card size="small" :title="t('changes')">
      <div class="mb-3 flex flex-wrap gap-3">
        <a-select v-model:value="filterMaterial" class="w-72" allow-clear show-search option-filter-prop="label" :disabled="guarded || loading" :placeholder="$t('production.product')" :options="materials.map(item => ({ value: item.id, label: `${item.code} · ${item.name}` }))" @change="filterChanged" />
        <a-select v-model:value="filterStatus" class="w-48" allow-clear :disabled="guarded || loading" :placeholder="$t('production.status')" :options="statuses.map(value => ({ value, label: t(`status.${value}`) }))" @change="filterChanged" />
        <a-button :loading="loading" :disabled="guarded" @click="refreshList()">{{ $t('production.refresh') }}</a-button>
      </div>
      <a-table :data-source="changes.items" :loading="loading || selecting" row-key="id" :pagination="false" :scroll="{ x: 850 }">
        <template #bodyCell="{ column, record }"><a-button v-if="column.dataIndex === 'change_no'" type="link" :disabled="guarded" @click="choose(record.id)">{{ record.change_no }}</a-button></template>
        <a-table-column :title="t('changeNo')" data-index="change_no" />
        <a-table-column :title="$t('production.product')" data-index="product_material_id" />
        <a-table-column :title="$t('production.status')" data-index="status" :custom-render="({ text }: {text: string}) => t(`status.${text}`)" />
        <a-table-column :title="t('version')" data-index="version" />
        <a-table-column :title="t('effectiveAt')" data-index="effective_at" />
        <a-table-column :title="t('appliedAt')" data-index="applied_at" />
      </a-table>
      <a-pagination class="mt-3" :current="changes.page" :page-size="changes.size" :total="changes.total" :disabled="guarded || loading" @change="pageChanged" />
    </a-card>
    <a-card v-if="current" size="small" :title="current.change_no">
      <a-descriptions :column="2" size="small">
        <a-descriptions-item :label="$t('production.status')">{{ t(`status.${current.status}`) }} · v{{ current.version }}</a-descriptions-item>
        <a-descriptions-item :label="$t('production.product')">#{{ current.product_material_id }}</a-descriptions-item>
        <a-descriptions-item :label="t('sourceBom')">#{{ current.source_bom_id }}</a-descriptions-item>
        <a-descriptions-item :label="t('targetBom')">#{{ current.target_bom_id }}</a-descriptions-item>
        <a-descriptions-item :label="t('sourceRouting')">#{{ current.source_routing_id }}</a-descriptions-item>
        <a-descriptions-item :label="t('targetRouting')">#{{ current.target_routing_id }}</a-descriptions-item>
        <a-descriptions-item :label="t('effectiveAt')">{{ current.effective_at }}</a-descriptions-item>
        <a-descriptions-item :label="t('appliedAt')">{{ current.applied_at ?? '-' }}</a-descriptions-item>
        <a-descriptions-item :label="t('submitter')">{{ current.submitted_by ?? '-' }}</a-descriptions-item>
        <a-descriptions-item :label="t('approver')">{{ current.approved_by ?? '-' }}</a-descriptions-item>
        <a-descriptions-item :label="t('reason')" :span="2">{{ current.reason }}</a-descriptions-item>
      </a-descriptions>
      <a-alert class="my-3" type="info" :message="tip('editTip')" :description="tip('applyTip')" />
      <div v-if="!['APPLIED','CANCELLED'].includes(current.status)" class="mb-3 space-y-2">
        <a-textarea v-model:value="actionReason" :rows="2" :maxlength="1000" :disabled="guarded" :placeholder="t('reasonRequired')" />
        <div class="flex flex-wrap gap-2">
          <a-button v-if="current.status === 'DRAFT'" type="primary" :disabled="guarded" @click="act('submit')">{{ t('submit') }}</a-button>
          <a-button v-if="current.status === 'SUBMITTED'" type="primary" :disabled="guarded" @click="act('approve')">{{ t('approve') }}</a-button>
          <a-button v-if="current.status === 'SUBMITTED'" :disabled="guarded" @click="act('reject')">{{ t('reject') }}</a-button>
          <a-button v-if="current.status === 'APPROVED'" type="primary" :disabled="guarded" @click="act('apply')">{{ t('apply') }}</a-button>
          <a-button danger :disabled="guarded" @click="act('cancel')">{{ t('cancel') }}</a-button>
        </div>
      </div>
      <a-button class="mb-3" :disabled="guarded" @click="choose(current.id)">{{ t('reloadDetail') }}</a-button>
      <a-tabs v-model:active-key="detailTab">
        <a-tab-pane key="difference" :tab="t('differences')">
          <a-table :data-source="current.differences" :row-key="(row: {scope: string; path: string}) => `${row.scope}:${row.path}`" size="small" :pagination="{ pageSize: 20 }" :scroll="{ x: 800 }">
            <a-table-column :title="t('scopeColumn')" data-index="scope" />
            <a-table-column :title="t('path')" data-index="path" />
            <a-table-column :title="t('before')" data-index="before" :custom-render="({ text }: {text: unknown}) => asJson(text)" />
            <a-table-column :title="t('after')" data-index="after" :custom-render="({ text }: {text: unknown}) => asJson(text)" />
          </a-table>
        </a-tab-pane>
        <a-tab-pane key="snapshot" :tab="t('snapshot')">
          <p>{{ t('snapshotHash') }}: {{ current.snapshot_hash ?? '-' }}</p>
          <pre class="max-h-96 overflow-auto whitespace-pre-wrap text-xs">{{ asJson(current.snapshot) }}</pre>
        </a-tab-pane>
        <a-tab-pane key="history" :tab="t('history')">
          <p class="mb-2 text-muted-foreground">{{ tip('historyTip') }}</p>
          <a-table :data-source="current.actions" row-key="id" size="small" :pagination="{ pageSize: 10 }" :scroll="{ x: 800 }">
            <a-table-column :title="t('action')" data-index="action" :custom-render="({ text }: {text: string}) => t(`actions.${text}`)" />
            <a-table-column :title="t('operator')" data-index="operated_by" />
            <a-table-column :title="t('time')" data-index="created_time" />
            <a-table-column :title="t('payload')" data-index="payload" :custom-render="({ text }: {text: unknown}) => asJson(text)" />
          </a-table>
        </a-tab-pane>
        <a-tab-pane key="preview" :tab="t('preview')" :disabled="current.status === 'APPLIED'">
          <a-alert class="mb-3" type="warning" :message="tip('previewTip')" />
          <a-button class="mb-3" :disabled="guarded" :loading="infoLoading" @click="loadPreview()">{{ t('refreshPreview') }}</a-button>
          <template v-if="previewLoaded">
            <p>{{ t('total') }}: {{ preview.total }}</p>
            <pre v-for="(item, index) in preview.items" :key="`${preview.page}:${index}`" class="mb-2 max-h-64 overflow-auto whitespace-pre-wrap rounded border p-2 text-xs">{{ asJson(item) }}</pre>
            <a-pagination :current="preview.page" :page-size="preview.size" :total="preview.total" :disabled="guarded" @change="loadPreview" />
          </template>
        </a-tab-pane>
        <a-tab-pane key="impacts" :tab="t('impacts')" :disabled="current.status !== 'APPLIED'">
          <a-alert class="mb-3" type="info" :message="tip('impactTip')" />
          <a-button class="mb-3" :disabled="guarded" :loading="infoLoading" @click="loadImpacts()">{{ $t('production.refresh') }}</a-button>
          <template v-if="impactsLoaded">
            <p>{{ t('total') }}: {{ impacts.total }} · {{ t('pendingCount') }}: {{ impacts.pending }}</p>
            <a-table :data-source="impacts.items" row-key="id" size="small" :pagination="false" :scroll="{ x: 1200 }">
              <template #bodyCell="{ column, record }">
                <div v-if="column.dataIndex === 'confirm'" class="min-w-64">
                  <template v-if="record.decision === 'PENDING' && ['WORK_ORDER','PLANNED_ORDER'].includes(record.entity_type)">
                    <a-input v-model:value="impactReasons[record.id]" :maxlength="1000" :disabled="guarded" :placeholder="t('reasonRequired')" />
                    <a-button class="mt-1" :disabled="guarded" @click="confirm(record)">{{ record.entity_type === 'WORK_ORDER' ? t('keepOld') : t('replanAck') }}</a-button>
                  </template>
                  <span v-else>{{ record.reason ?? '-' }}</span>
                </div>
              </template>
              <a-table-column :title="t('entityType')" data-index="entity_type" :custom-render="({ text }: {text: string}) => t(`entities.${text}`)" />
              <a-table-column :title="t('entityId')" data-index="entity_id" />
              <a-table-column :title="t('decision')" data-index="decision" :custom-render="({ text }: {text: string}) => t(`decisions.${text}`)" />
              <a-table-column :title="t('confirmedBy')" data-index="confirmed_by" />
              <a-table-column :title="t('confirmedAt')" data-index="confirmed_at" />
              <a-table-column :title="t('sourceFacts')" data-index="snapshot" :custom-render="({ text }: {text: unknown}) => asJson(text)" />
              <a-table-column :title="t('confirm')" data-index="confirm" />
            </a-table>
            <a-pagination class="mt-3" :current="impacts.page" :page-size="impacts.size" :total="impacts.total" :disabled="guarded" @change="loadImpacts" />
          </template>
        </a-tab-pane>
      </a-tabs>
    </a-card>
  </div>
</template>

