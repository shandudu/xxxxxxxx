<script setup lang="ts">
import type { MaterialOption } from '../../material/api';
import type { SalesOrder } from '../api';
import type { CreatePick, HuPick, HuTrace, PickPage } from '../api/hu-shipping';
import { computed, onMounted, ref } from 'vue';
import { message } from 'antdv-next';
import { $t } from '#/locales';
import { getConfigurableTip } from '#/utils/dict';
import { generateUuid } from '#/utils/uuid';
import { getMaterialOptionsApi } from '../../material/api';
import { getSalesOrderApi, getSalesOrdersApi } from '../api';
import { cancelHuPick, createHuPick, getHuPick, getHuPicks, getHuPolicy, postHuPick, saveHuPolicy, scanHuPick, traceHu } from '../api/hu-shipping';
import PalletManager from './pallet-manager.vue';

const t = (key: string) => $t(`sales.hu.${key}`);
const tip = (key: string) => getConfigurableTip(`sales.hu.${key}`, `sales.hu.${key}`);
const materials = ref<MaterialOption[]>([]), orders = ref<SalesOrder[]>([]);
const policyMaterial = ref<number>(), policyRequired = ref(false), policyLoaded = ref(false);
const order = ref<SalesOrder>(), orderId = ref<number>(), lineId = ref<number>();
const codes = ref(''), scanCode = ref(''), reason = ref(''), traceCode = ref('');
const picks = ref<PickPage>({ items: [], total: 0, page: 1, size: 20 });
const current = ref<HuPick>(), trace = ref<HuTrace>();
const loading = ref(false), busy = ref(false), selecting = ref(false), policyBusy = ref(false), orderBusy = ref(false), traceBusy = ref(false);
const pendingCreate = ref<CreatePick>(), pendingPost = ref<{ id: number; key: string }>();
const palletBlocking = ref(false);
let orderRequest = 0, policyRequest = 0, pickRequest = 0;
const pending = computed(() => !!pendingCreate.value || !!pendingPost.value);
const deliveryGuarded = computed(() => busy.value || pending.value || selecting.value);
const guarded = computed(() => deliveryGuarded.value || palletBlocking.value);
const allVerified = computed(() => !!current.value?.lines.length && current.value.lines.every(line => line.verified_at));
const key = (kind: string) => `HU-${kind}-${generateUuid()}`;
function definitive(error: unknown) {
  const e = error as { code?: number; response?: { status?: number; data?: { code?: number } } };
  return [400, 401, 403, 404, 409, 422].includes(Number(e.response?.data?.code ?? e.response?.status ?? e.code));
}
async function refresh() {
  if (guarded.value || loading.value) return;
  loading.value = true;
  try {
    const [page, list] = await Promise.all([getHuPicks(picks.value.page, picks.value.size), getSalesOrdersApi()]);
    picks.value = page; orders.value = list;
  } finally { loading.value = false; }
}
async function policyChange() {
  const request = ++policyRequest, id = policyMaterial.value;
  policyLoaded.value = false; policyRequired.value = false;
  if (!id) return;
  policyBusy.value = true;
  try { const value = await getHuPolicy(id); if (request === policyRequest) { policyRequired.value = value.required; policyLoaded.value = true; } }
  finally { if (request === policyRequest) policyBusy.value = false; }
}
async function policySave() {
  const id = policyMaterial.value;
  if (!id || !policyLoaded.value || policyBusy.value || guarded.value) return;
  policyBusy.value = true;
  try { await saveHuPolicy(id, policyRequired.value); message.success(tip('saved')); }
  catch (error) { policyLoaded.value = false; throw error; }
  finally { policyBusy.value = false; }
}
async function orderChange() {
  const request = ++orderRequest, id = orderId.value;
  order.value = undefined; lineId.value = undefined;
  if (!id) return;
  orderBusy.value = true;
  try { const detail = await getSalesOrderApi(id); if (request === orderRequest) order.value = detail; }
  finally { if (request === orderRequest) orderBusy.value = false; }
}
async function choose(id: number) {
  if (guarded.value) return;
  const request = ++pickRequest;
  current.value = undefined; scanCode.value = ''; reason.value = ''; selecting.value = true;
  try { const detail = await getHuPick(id); if (request === pickRequest) current.value = detail; }
  finally { if (request === pickRequest) selecting.value = false; }
}
async function create() {
  if (busy.value || selecting.value || palletBlocking.value || pendingPost.value) return;
  if (!pendingCreate.value) {
    const hu_codes = codes.value.split(/[\s,;，；]+/u).map(value => value.trim().toUpperCase()).filter(Boolean);
    if (!orderId.value || !lineId.value || !hu_codes.length || hu_codes.length > 100 || hu_codes.some(value => value.length > 120)) return message.warning(tip('required'));
    pendingCreate.value = { sales_order_id: orderId.value, sales_order_line_id: lineId.value, hu_codes, idempotency_key: key('PICK') };
  }
  busy.value = true;
  try {
    const detail = await createHuPick(pendingCreate.value);
    pendingCreate.value = undefined; current.value = detail; codes.value = ''; scanCode.value = ''; reason.value = '';
    message.success(tip('created'));
  } catch (error) { if (definitive(error)) pendingCreate.value = undefined; throw error; }
  finally { busy.value = false; }
  await refresh();
}
async function scan() {
  const id = current.value?.id, code = scanCode.value.trim();
  if (!id || current.value?.status !== 'OPEN' || !code || guarded.value) return;
  busy.value = true;
  try { current.value = await scanHuPick(id, code); scanCode.value = ''; message.success(tip('verified')); }
  finally { busy.value = false; }
}
async function cancel() {
  const id = current.value?.id;
  if (!id || current.value?.status !== 'OPEN' || guarded.value) return;
  if (reason.value.trim().length < 3) return message.warning(tip('reasonRequired'));
  busy.value = true;
  try { current.value = await cancelHuPick(id, reason.value.trim()); message.success(tip('cancelled')); }
  finally { busy.value = false; }
  await refresh();
}
async function post() {
  if (busy.value || selecting.value || palletBlocking.value || pendingCreate.value) return;
  if (!pendingPost.value) {
    if (!current.value || current.value.status !== 'OPEN' || !allVerified.value) return;
    pendingPost.value = { id: current.value.id, key: key('POST') };
  }
  const request = pendingPost.value;
  busy.value = true;
  try { current.value = await postHuPick(request.id, request.key); pendingPost.value = undefined; message.success(tip('posted')); }
  catch (error) { if (definitive(error)) pendingPost.value = undefined; throw error; }
  finally { busy.value = false; }
  await refresh();
}
async function lookup() {
  if (!traceCode.value.trim() || traceBusy.value) return;
  traceBusy.value = true; trace.value = undefined;
  try { trace.value = await traceHu(traceCode.value.trim()); }
  finally { traceBusy.value = false; }
}
async function pageChange(page: number, size: number) {
  if (guarded.value || loading.value) return;
  picks.value.page = page; picks.value.size = size; await refresh();
}
onMounted(async () => {
  materials.value = await getMaterialOptionsApi({ sellable: true });
  await refresh();
});
</script>

<template>
  <div class="space-y-4">
    <a-alert type="info" :message="t('scope')" />
    <a-alert v-if="pending" type="warning" :message="tip('pending')">
      <template #action><a-button :loading="busy" @click="pendingCreate ? create() : post()">{{ t('retry') }}</a-button></template>
    </a-alert>
    <a-card size="small" :title="t('policy')">
      <div class="flex flex-wrap items-center gap-3">
        <a-select v-model:value="policyMaterial" class="w-80" show-search option-filter-prop="label" :disabled="policyBusy || guarded" :options="materials.map(item => ({ value: item.id, label: `${item.code} · ${item.name}` }))" @change="policyChange" />
        <a-switch v-model:checked="policyRequired" :disabled="!policyLoaded || policyBusy || guarded" />
        <span>{{ t('policyRequired') }}</span>
        <a-button :loading="policyBusy" :disabled="!policyLoaded || guarded" @click="policySave">{{ t('save') }}</a-button>
        <a-button :disabled="!policyMaterial || policyBusy || guarded" @click="policyChange">{{ t('reloadPolicy') }}</a-button>
      </div>
      <p class="mt-2 text-muted-foreground">{{ t('policyTip') }}</p>
    </a-card>
    <PalletManager :disabled="deliveryGuarded || policyBusy" @blocking="palletBlocking = $event" />
    <a-card size="small" :title="t('allocate')">
      <a-form layout="vertical">
        <div class="grid gap-3 md:grid-cols-2">
          <a-form-item :label="$t('sales.orders')">
            <a-select v-model:value="orderId" :disabled="guarded || orderBusy" show-search option-filter-prop="label" :options="orders.filter(item => ['CONFIRMED','PARTIALLY_SHIPPED'].includes(item.status)).map(item => ({ value: item.id, label: `${item.sales_order_no} · ${item.customer_name_snapshot}` }))" @change="orderChange" />
          </a-form-item>
          <a-form-item :label="t('line')">
            <a-select v-model:value="lineId" :disabled="guarded || orderBusy" :options="(order?.lines || []).map(line => ({ value: line.id, label: `${line.material_code_snapshot} · ${line.material_name_snapshot} · ${line.shipped_quantity}/${line.ordered_quantity}` }))" />
          </a-form-item>
        </div>
        <a-form-item :label="t('codes')"><a-textarea v-model:value="codes" :rows="3" :maxlength="12500" :disabled="guarded" :placeholder="t('codesTip')" /></a-form-item>
        <a-button type="primary" :loading="busy" :disabled="guarded || orderBusy" @click="create">{{ t('create') }}</a-button>
      </a-form>
    </a-card>
    <a-card size="small" :title="t('picks')">
      <a-button class="mb-2" :disabled="guarded" :loading="loading" @click="refresh">{{ $t('sales.refresh') }}</a-button>
      <a-table :loading="loading || selecting" :data-source="picks.items" row-key="id" :pagination="false" :scroll="{ x: 600 }">
        <template #bodyCell="{ column, record }"><a-button v-if="column.dataIndex === 'pick_no'" type="link" :disabled="guarded" @click="choose(record.id)">{{ record.pick_no }}</a-button></template>
        <a-table-column :title="t('pickNo')" data-index="pick_no" />
        <a-table-column :title="$t('sales.orderNo')" data-index="sales_order_id" />
        <a-table-column :title="$t('sales.status')" data-index="status" :custom-render="({ text }: {text: string}) => t(`status.${text}`)" />
        <a-table-column :title="t('shipmentId')" data-index="shipment_id" />
      </a-table>
      <a-pagination class="mt-3" :current="picks.page" :page-size="picks.size" :total="picks.total" :disabled="guarded || loading" @change="pageChange" />
    </a-card>
    <a-card v-if="current" size="small" :title="current.pick_no">
      <p>{{ t(`status.${current.status}`) }} · {{ t('shipmentId') }}: {{ current.shipment_id || '-' }}</p>
      <p v-if="current.cancel_reason">{{ current.cancel_reason }}</p>
      <div v-if="current.status === 'OPEN'" class="my-3 flex flex-wrap gap-2">
        <a-input v-model:value="scanCode" class="w-80" :maxlength="120" :disabled="guarded" :placeholder="t('scanTip')" @press-enter="scan" />
        <a-button :disabled="guarded" :loading="busy" @click="scan">{{ t('scan') }}</a-button>
        <a-button type="primary" :disabled="guarded || !allVerified" :loading="busy" @click="post">{{ t('post') }}</a-button>
        <a-input v-model:value="reason" class="w-72" :maxlength="500" :disabled="guarded" :placeholder="t('reasonRequired')" />
        <a-button danger :disabled="guarded" @click="cancel">{{ t('cancel') }}</a-button>
      </div>
      <a-table :data-source="current.lines" row-key="id" size="small" :pagination="false" :scroll="{ x: 600 }">
        <a-table-column :title="t('huCode')" data-index="hu_code" />
        <a-table-column :title="$t('sales.pallet.palletCode')" data-index="pallet_code" />
        <a-table-column :title="$t('sales.quantity')" data-index="quantity" />
        <a-table-column :title="$t('sales.lot')" data-index="lot_id" />
        <a-table-column :title="t('verifiedAt')" data-index="verified_at" />
        <a-table-column :title="t('shipmentLine')" data-index="shipment_line_id" />
      </a-table>
    </a-card>
    <a-card size="small" :title="t('trace')">
      <div class="mb-3 flex gap-2"><a-input v-model:value="traceCode" class="w-80" :maxlength="120" :disabled="traceBusy" :placeholder="t('huCode')" @press-enter="lookup" /><a-button :loading="traceBusy" @click="lookup">{{ t('lookup') }}</a-button></div>
      <template v-if="trace">
        <p>{{ trace.hu_code }} · {{ $t(`packaging.huStatus.${trace.hu_status}`) }}</p>
        <a-table :data-source="trace.items" :row-key="(item: { pick_id: number; hu_code: string }) => `${item.pick_id}:${item.hu_code}`" size="small" :pagination="false" :scroll="{ x: 1200 }">
          <a-table-column :title="t('huCode')" data-index="hu_code" />
          <a-table-column :title="$t('sales.pallet.palletCode')" data-index="pallet_code" />
          <a-table-column :title="t('pickNo')" data-index="pick_no" />
          <a-table-column :title="$t('sales.status')" data-index="pick_status" :custom-render="({ text }: {text: string}) => t(`status.${text}`)" />
          <a-table-column :title="$t('sales.orderNo')" data-index="sales_order_no" />
          <a-table-column :title="$t('sales.customer')" data-index="customer_name" />
          <a-table-column :title="$t('sales.quantity')" data-index="quantity" />
          <a-table-column :title="t('verifiedAt')" data-index="verified_at" />
          <a-table-column :title="$t('sales.shipmentNo')" data-index="shipment_no" />
          <a-table-column :title="t('shipmentStatus')" data-index="shipment_status" :custom-render="({ text }: {text: string}) => text ? t(`shipmentStatusValue.${text}`) : '-'" />
          <a-table-column :title="t('deliveredAt')" data-index="delivered_at" />
        </a-table>
      </template>
    </a-card>
  </div>
</template>
