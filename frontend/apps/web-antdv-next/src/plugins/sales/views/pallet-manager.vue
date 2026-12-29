<script setup lang="ts">
import type { GroupPallet, Pallet, PalletPage, UngroupPallet } from '../api/pallet';
import { computed, onMounted, ref, watch } from 'vue';
import { message, QRCode } from 'antdv-next';
import { $t } from '#/locales';
import { getConfigurableTip } from '#/utils/dict';
import { generateUuid } from '#/utils/uuid';
import { getPallet, groupPallet, listPallets, ungroupPallet } from '../api/pallet';

const props = defineProps<{ disabled: boolean }>();
const emit = defineEmits<{ blocking: [value: boolean] }>();
const t = (key: string) => $t(`sales.pallet.${key}`);
const tip = (key: string) => getConfigurableTip(`sales.pallet.${key}`, `sales.pallet.${key}`);
const codes = ref(''), palletCode = ref(''), lookupCode = ref(''), reason = ref('');
const selected = ref<Pallet>(), preview = ref(false);
const page = ref<PalletPage>({ items: [], total: 0, page: 1, size: 20 });
const busy = ref(false), reading = ref(false), loading = ref(false);
const pendingGroup = ref<GroupPallet>(), pendingUngroup = ref<{ id: number; payload: UngroupPallet }>();
const pending = computed(() => !!pendingGroup.value || !!pendingUngroup.value);
const guarded = computed(() => props.disabled || busy.value || reading.value || pending.value);
watch(() => busy.value || reading.value || pending.value, value => emit('blocking', value), { immediate: true });
const key = () => `PALLET-${generateUuid()}`;
function definitive(error: unknown) {
  const e = error as { code?: number; response?: { status?: number; data?: { code?: number } } };
  return [400, 401, 403, 404, 409, 422].includes(Number(e.response?.data?.code ?? e.response?.status ?? e.code));
}
async function refresh() {
  if (guarded.value || loading.value) return;
  loading.value = true;
  try { page.value = await listPallets(page.value.page, page.value.size); }
  finally { loading.value = false; }
}
async function lookup(code = lookupCode.value) {
  if (guarded.value || !code.trim()) return;
  reading.value = true; selected.value = undefined; reason.value = ''; preview.value = false;
  try { selected.value = await getPallet(code.trim()); lookupCode.value = selected.value.hu_code; }
  finally { reading.value = false; }
}
async function group() {
  if (props.disabled || busy.value || reading.value || pendingUngroup.value) return;
  if (!pendingGroup.value) {
    const hu_codes = codes.value.split(/[\s,;，；]+/u).map(code => code.trim().toUpperCase()).filter(Boolean);
    if (!hu_codes.length || hu_codes.length > 100 || hu_codes.some(code => code.length > 120)
      || new Set(hu_codes).size !== hu_codes.length) return message.warning(tip('required'));
    pendingGroup.value = { hu_codes, pallet_code: palletCode.value.trim().toUpperCase() || undefined, idempotency_key: key() };
  }
  busy.value = true;
  try {
    selected.value = await groupPallet(pendingGroup.value);
    lookupCode.value = selected.value.hu_code; pendingGroup.value = undefined;
    codes.value = ''; palletCode.value = ''; reason.value = ''; preview.value = false;
    message.success(tip('grouped'));
  } catch (error) { if (definitive(error)) pendingGroup.value = undefined; throw error; }
  finally { busy.value = false; }
  await refresh();
}
async function ungroup() {
  if (props.disabled || busy.value || reading.value || pendingGroup.value) return;
  if (!pendingUngroup.value) {
    if (!selected.value || selected.value.status !== 'STORED') return;
    if (reason.value.trim().length < 3) return message.warning(tip('reasonRequired'));
    pendingUngroup.value = { id: selected.value.id, payload: {
      expected_version: selected.value.version, reason: reason.value.trim(), idempotency_key: key(),
    } };
  }
  const request = pendingUngroup.value;
  busy.value = true;
  try {
    selected.value = await ungroupPallet(request.id, request.payload);
    pendingUngroup.value = undefined; preview.value = false; message.success(tip('ungrouped'));
  } catch (error) { if (definitive(error)) pendingUngroup.value = undefined; throw error; }
  finally { busy.value = false; }
  await refresh();
}
async function pageChange(current: number, size: number) {
  if (guarded.value || loading.value) return;
  page.value.page = current; page.value.size = size; await refresh();
}
onMounted(refresh);
</script>

<template>
  <a-card size="small" :title="t('title')">
    <a-alert class="mb-3" type="info" :message="t('scope')" />
    <a-alert v-if="pending" class="mb-3" type="warning" :message="tip('pending')">
      <template #action><a-button :disabled="disabled || reading" :loading="busy" @click="pendingGroup ? group() : ungroup()">{{ t('retry') }}</a-button></template>
    </a-alert>
    <a-form layout="vertical">
      <a-form-item :label="t('cartonCodes')"><a-textarea v-model:value="codes" :rows="2" :maxlength="12500" :disabled="guarded" :placeholder="t('cartonTip')" /></a-form-item>
      <div class="mb-3 flex flex-wrap gap-2">
        <a-input v-model:value="palletCode" class="w-80" :maxlength="120" :disabled="guarded" :placeholder="t('optionalCode')" />
        <a-button type="primary" :disabled="guarded" :loading="busy" @click="group">{{ t('group') }}</a-button>
      </div>
    </a-form>
    <div class="mb-3 flex flex-wrap gap-2">
      <a-input v-model:value="lookupCode" class="w-80" :maxlength="120" :disabled="guarded" :placeholder="t('palletCode')" @press-enter="lookup()" />
      <a-button :disabled="guarded" :loading="reading" @click="lookup()">{{ t('lookup') }}</a-button>
      <a-button :disabled="guarded" :loading="loading" @click="refresh">{{ $t('sales.refresh') }}</a-button>
    </div>
    <a-table :data-source="page.items" :loading="loading" row-key="id" size="small" :pagination="false">
      <template #bodyCell="{ column, record }">
        <a-button v-if="column.dataIndex === 'hu_code'" type="link" :disabled="guarded" @click="lookup(record.hu_code)">{{ record.hu_code }}</a-button>
      </template>
      <a-table-column :title="t('palletCode')" data-index="hu_code" />
      <a-table-column :title="$t('sales.quantity')" data-index="quantity" />
      <a-table-column :title="$t('sales.status')" data-index="status" :custom-render="({ text }: {text: string}) => $t(`packaging.huStatus.${text}`)" />
      <a-table-column :title="t('version')" data-index="version" />
    </a-table>
    <a-pagination class="my-3" :current="page.page" :page-size="page.size" :total="page.total" :disabled="guarded || loading" @change="pageChange" />
    <template v-if="selected">
      <p>{{ selected.hu_code }} · {{ $t(`packaging.huStatus.${selected.status}`) }} · {{ t('version') }}: {{ selected.version }}</p>
      <div class="my-3 flex flex-wrap gap-2">
        <a-button :disabled="guarded || selected.status !== 'STORED'" @click="preview = true">{{ t('preview') }}</a-button>
        <a-input v-model:value="reason" class="w-80" :maxlength="500" :disabled="guarded || selected.status !== 'STORED'" :placeholder="t('reasonRequired')" />
        <a-button danger :disabled="guarded || selected.status !== 'STORED'" :loading="busy" @click="ungroup">{{ t('ungroup') }}</a-button>
      </div>
      <a-table :data-source="selected.members" row-key="id" size="small" :pagination="false">
        <a-table-column :title="t('cartonCodes')" data-index="hu_code" />
        <a-table-column :title="$t('sales.quantity')" data-index="quantity" />
        <a-table-column :title="$t('sales.status')" data-index="status" :custom-render="({ text }: {text: string}) => $t(`packaging.huStatus.${text}`)" />
      </a-table>
      <h4 class="my-2">{{ t('history') }}</h4>
      <div v-for="operation in selected.history" :key="operation.id" class="mb-2 rounded border p-2">
        <p>{{ t(`operations.${operation.operation}`) }} · {{ operation.created_time }} · {{ operation.reason || '-' }}</p>
        <p>{{ operation.members.map(member => `${member.hu_code} (${member.quantity})`).join(' · ') }}</p>
      </div>
    </template>
    <a-modal v-model:open="preview" :title="t('preview')" :footer="null">
      <template v-if="selected">
        <a-alert type="warning" :message="t('previewTip')" />
        <div class="my-4 flex justify-center"><QRCode :value="selected.hu_code" /></div>
        <p>{{ selected.hu_code }} · {{ $t('sales.quantity') }}: {{ selected.quantity }}</p>
        <p>{{ t('version') }}: {{ selected.version }} · {{ selected.members.length }} {{ t('cartons') }}</p>
      </template>
    </a-modal>
  </a-card>
</template>
