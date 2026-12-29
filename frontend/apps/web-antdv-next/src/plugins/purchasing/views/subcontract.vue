<script lang="ts" setup>
import type { MaterialOption } from '../../material/api';
import type { LocationItem, WarehouseItem } from '../../warehouse/api';
import type { SupplierOption } from '../api';
import type { SubcontractOrder, SubcontractReq, VendorHeldStockRow } from '../api/subcontract';

import { onMounted, reactive, ref } from 'vue';

import { message, Modal } from 'antdv-next';

import { $t } from '#/locales';

import { getMaterialOptionsApi } from '../../material/api';
import { getWarehouseListApi, getWarehouseTreeApi } from '../../warehouse/api';
import { getPurchasingSupplierOptionsApi } from '../api';
import {
  cancelSubcontractOrderApi,
  closeSubcontractOrderApi,
  confirmSubcontractOrderApi,
  createSubcontractOrderApi,
  getSubcontractOrdersApi,
  getVendorStockApi,
  issueSubcontractMaterialApi,
  receiveSubcontractGoodsApi,
  recordSubcontractScrapApi,
  returnSubcontractMaterialApi,
} from '../api/subcontract';

const loading = ref(false);
const busy = ref(false);

const orders = ref<SubcontractOrder[]>([]);
const vendorStock = ref<VendorHeldStockRow[]>([]);
const suppliers = ref<SupplierOption[]>([]);
const materials = ref<MaterialOption[]>([]);
const warehouses = ref<WarehouseItem[]>([]);
const locations = ref<LocationItem[]>([]);
const selectedOrder = ref<SubcontractOrder>();

const createForm = reactive({
  supplier_id: undefined as number | undefined,
  product_material_id: undefined as number | undefined,
  process_name: '阳极氧化/电镀',
  planned_quantity: 100,
  processing_unit_fee: 5,
  raw_material_id: undefined as number | undefined,
  required_quantity: 100,
});

const actionModal = ref<'issue' | 'receive' | 'return' | 'scrap' | null>(null);
const actionReq = ref<SubcontractReq>();
const actionForm = reactive({
  warehouse_id: undefined as number | undefined,
  location_id: undefined as number | undefined,
  quantity: 1,
  scrap_quantity: 0,
  lot_no: '',
  reason: '',
});

function flattenLocations(nodes: any[]): LocationItem[] {
  return nodes.flatMap((node) => [
    ...(node.node_type === 'AREA'
      ? []
      : [
          {
            id: node.id,
            warehouse_id: 0,
            area_id: 0,
            location_code: node.code,
            location_name: node.name,
            location_type: node.node_type,
            location_level: 1,
            status: node.status,
            storage_enabled: node.storage_enabled,
            mixed_material_allowed: false,
            mixed_lot_allowed: false,
            sort_no: 0,
          } as LocationItem,
        ]),
    ...flattenLocations(node.children ?? []),
  ]);
}

const locationOptions = (whId?: number) =>
  locations.value
    .filter((l) => l.warehouse_id === whId)
    .map((l) => ({ value: l.id, label: `${l.location_code} · ${l.location_name}` }));

const statusColor = (status: string) => {
  if (status === 'COMPLETED') return 'green';
  if (status === 'IN_PROGRESS') return 'blue';
  if (status === 'CONFIRMED') return 'cyan';
  if (status === 'CANCELLED') return 'red';
  return 'default';
};

async function loadAll() {
  loading.value = true;
  try {
    const res = await Promise.allSettled([
      getPurchasingSupplierOptionsApi(),
      getMaterialOptionsApi(),
      getWarehouseListApi(),
      getSubcontractOrdersApi(),
      getVendorStockApi(),
    ]);
    if (res[0]?.status === 'fulfilled') suppliers.value = res[0].value;
    if (res[1]?.status === 'fulfilled') materials.value = res[1].value;
    if (res[2]?.status === 'fulfilled') {
      warehouses.value = res[2].value;
      const trees = await Promise.all(warehouses.value.map((w) => getWarehouseTreeApi(w.id)));
      locations.value = trees.flatMap((tree, idx) =>
        flattenLocations(tree.children).map((loc) => ({ ...loc, warehouse_id: warehouses.value[idx]?.id ?? 0 })),
      );
    }
    if (res[3]?.status === 'fulfilled') {
      orders.value = res[3].value;
      if (selectedOrder.value) {
        selectedOrder.value = orders.value.find((o) => o.id === selectedOrder.value!.id);
      }
    }
    if (res[4]?.status === 'fulfilled') vendorStock.value = res[4].value;
  } finally {
    loading.value = false;
  }
}

async function handleCreate() {
  if (busy.value) return;
  if (
    !createForm.supplier_id ||
    !createForm.product_material_id ||
    !createForm.raw_material_id ||
    !createForm.process_name.trim()
  ) {
    return message.warning($t('purchasing.subcontract.required'));
  }
  busy.value = true;
  try {
    selectedOrder.value = await createSubcontractOrderApi({
      supplier_id: createForm.supplier_id,
      product_material_id: createForm.product_material_id,
      process_name: createForm.process_name.trim(),
      planned_quantity: createForm.planned_quantity,
      processing_unit_fee: createForm.processing_unit_fee,
      materials: [
        {
          material_id: createForm.raw_material_id,
          required_quantity: createForm.required_quantity,
        },
      ],
    });
    message.success($t('purchasing.subcontract.created'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleConfirm(order: SubcontractOrder) {
  if (busy.value) return;
  busy.value = true;
  try {
    selectedOrder.value = await confirmSubcontractOrderApi(order.id);
    message.success($t('purchasing.subcontract.confirmed'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

function handleCancel(order: SubcontractOrder) {
  Modal.confirm({
    title: `取消委外单 ${order.order_no}`,
    async onOk() {
      busy.value = true;
      try {
        selectedOrder.value = await cancelSubcontractOrderApi(order.id);
        message.success('已取消');
        await loadAll();
      } finally {
        busy.value = false;
      }
    },
  });
}

async function handleClose(order: SubcontractOrder) {
  if (busy.value) return;
  busy.value = true;
  try {
    selectedOrder.value = await closeSubcontractOrderApi(order.id);
    message.success($t('purchasing.subcontract.closed'));
    await loadAll();
  } finally {
    busy.value = false;
  }
}

function openAction(mode: 'issue' | 'receive' | 'return' | 'scrap', req?: SubcontractReq) {
  actionModal.value = mode;
  actionReq.value = req;
  actionForm.warehouse_id = warehouses.value[0]?.id;
  actionForm.location_id = locations.value.find((l) => l.warehouse_id === actionForm.warehouse_id)?.id;
  actionForm.quantity = 1;
  actionForm.scrap_quantity = 0;
  actionForm.lot_no = '';
  actionForm.reason = '';
}

async function submitAction() {
  if (busy.value || !selectedOrder.value || !actionModal.value) return;
  busy.value = true;
  try {
    const oid = selectedOrder.value.id;
    if (actionModal.value === 'issue' && actionReq.value) {
      selectedOrder.value = await issueSubcontractMaterialApi(oid, {
        req_id: actionReq.value.id,
        warehouse_id: actionForm.warehouse_id,
        location_id: actionForm.location_id,
        quantity: actionForm.quantity,
      });
    } else if (actionModal.value === 'receive') {
      selectedOrder.value = await receiveSubcontractGoodsApi(oid, {
        warehouse_id: actionForm.warehouse_id,
        location_id: actionForm.location_id,
        good_quantity: actionForm.quantity,
        scrap_quantity: actionForm.scrap_quantity,
        lot_no: actionForm.lot_no.trim() || undefined,
      });
    } else if (actionModal.value === 'return' && actionReq.value) {
      selectedOrder.value = await returnSubcontractMaterialApi(oid, {
        req_id: actionReq.value.id,
        warehouse_id: actionForm.warehouse_id,
        location_id: actionForm.location_id,
        quantity: actionForm.quantity,
        reason: actionForm.reason.trim() || undefined,
      });
    } else if (actionModal.value === 'scrap' && actionReq.value) {
      selectedOrder.value = await recordSubcontractScrapApi(oid, {
        req_id: actionReq.value.id,
        quantity: actionForm.quantity,
        reason: actionForm.reason.trim(),
      });
    }
    message.success('委外业务已过账并同步写入 erp_kernel');
    actionModal.value = null;
    await loadAll();
  } finally {
    busy.value = false;
  }
}

onMounted(loadAll);
</script>

<template>
  <div class="space-y-4">
    <a-card size="small" :title="$t('purchasing.subcontract.createTitle')">
      <a-form layout="vertical">
        <div class="grid gap-3 md:grid-cols-4">
          <a-form-item label="外协供应商（过 SQM 准入）">
            <a-select
              v-model:value="createForm.supplier_id"
              show-search
              option-filter-prop="label"
              :options="suppliers.map((s) => ({ value: s.id, label: `${s.code} · ${s.name}` }))"
            />
          </a-form-item>
          <a-form-item label="回厂加工成品">
            <a-select
              v-model:value="createForm.product_material_id"
              show-search
              option-filter-prop="label"
              :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))"
            />
          </a-form-item>
          <a-form-item label="外协工序名">
            <a-input v-model:value="createForm.process_name" />
          </a-form-item>
          <a-form-item label="计划加工量">
            <a-input-number v-model:value="createForm.planned_quantity" class="w-full" :min="0.000001" />
          </a-form-item>
          <a-form-item label="外协加工单价">
            <a-input-number v-model:value="createForm.processing_unit_fee" class="w-full" :min="0" />
          </a-form-item>
          <a-form-item label="发出自有原料">
            <a-select
              v-model:value="createForm.raw_material_id"
              show-search
              option-filter-prop="label"
              :options="materials.map((m) => ({ value: m.id, label: `${m.code} · ${m.name}` }))"
            />
          </a-form-item>
          <a-form-item label="需发料数量">
            <a-input-number v-model:value="createForm.required_quantity" class="w-full" :min="0.000001" />
          </a-form-item>
          <div class="flex items-end gap-2 pb-1">
            <a-button type="primary" :loading="busy" :disabled="busy" @click="handleCreate">创建委外单</a-button>
            <a-button :loading="loading" @click="loadAll">{{ $t('purchasing.refresh') }}</a-button>
          </div>
        </div>
      </a-form>
    </a-card>

    <div class="grid gap-4 lg:grid-cols-2">
      <a-card size="small" title="委外加工单列表">
        <a-table
          :data-source="orders"
          row-key="id"
          size="small"
          :pagination="{ pageSize: 6 }"
          :scroll="{ x: 760 }"
          :custom-row="(record: SubcontractOrder) => ({ onClick: () => (selectedOrder = record) })"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'status'">
              <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
            </template>
          </template>
          <a-table-column title="委外单号" data-index="order_no" />
          <a-table-column title="供应商" data-index="supplier_name_snapshot" />
          <a-table-column title="成品" data-index="product_name_snapshot" />
          <a-table-column title="工序" data-index="process_name" />
          <a-table-column title="已回/计划" :custom-render="({ record }: any) => `${record.received_quantity} / ${record.planned_quantity}`" />
          <a-table-column title="加工费" data-index="total_processing_fee" />
          <a-table-column title="状态" key="status" />
        </a-table>
      </a-card>

      <a-card size="small" :title="selectedOrder ? `详情：${selectedOrder.order_no}` : '请选择委外单'">
        <template v-if="selectedOrder">
          <div class="mb-3 flex flex-wrap gap-2">
            <a-button v-if="selectedOrder.status === 'DRAFT'" type="primary" :disabled="busy" @click="handleConfirm(selectedOrder)">确认并建WIP位</a-button>
            <a-button v-if="selectedOrder.status === 'DRAFT' || selectedOrder.status === 'CONFIRMED'" danger :disabled="busy" @click="handleCancel(selectedOrder)">取消</a-button>
            <a-button v-if="selectedOrder.status === 'CONFIRMED' || selectedOrder.status === 'IN_PROGRESS'" type="primary" :disabled="busy" @click="openAction('receive')">回厂收货(含加工费)</a-button>
            <a-button v-if="selectedOrder.status === 'IN_PROGRESS'" :disabled="busy" @click="handleClose(selectedOrder)">零余料结案</a-button>
          </div>
          <a-table :data-source="selectedOrder.requirements" row-key="id" size="small" :pagination="false" :scroll="{ x: 720 }">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'action'">
                <a-space v-if="selectedOrder.status === 'CONFIRMED' || selectedOrder.status === 'IN_PROGRESS'">
                  <a-button size="small" @click="openAction('issue', record)">发料</a-button>
                  <a-button size="small" @click="openAction('return', record)">退料</a-button>
                  <a-button size="small" danger @click="openAction('scrap', record)">报废核销</a-button>
                </a-space>
              </template>
            </template>
            <a-table-column title="材料" data-index="material_name_snapshot" />
            <a-table-column title="已发" data-index="issued_quantity" />
            <a-table-column title="已耗" data-index="consumed_quantity" />
            <a-table-column title="已退" data-index="returned_quantity" />
            <a-table-column title="损耗" data-index="scrap_quantity" />
            <a-table-column title="供应商在手" data-index="vendor_held_quantity" />
            <a-table-column title="操作" key="action" />
          </a-table>
        </template>
      </a-card>
    </div>

    <a-card size="small" title="供应商保管库存台账（企业自有资产 · 实时守恒）">
      <a-table :data-source="vendorStock" :row-key="(r: VendorHeldStockRow) => `${r.subcontract_order_id}-${r.material_code}`" size="small" :pagination="{ pageSize: 8 }">
        <a-table-column title="委外单号" data-index="order_no" />
        <a-table-column title="供应商" data-index="supplier_name" />
        <a-table-column title="物料" data-index="material_name" />
        <a-table-column title="已发" data-index="issued_quantity" />
        <a-table-column title="已耗" data-index="consumed_quantity" />
        <a-table-column title="已退" data-index="returned_quantity" />
        <a-table-column title="损耗" data-index="scrap_quantity" />
        <a-table-column title="当前保管数" data-index="vendor_held_quantity" />
      </a-table>
    </a-card>

    <a-modal
      :open="actionModal !== null"
      :title="actionModal === 'issue' ? '发外协料(261)' : actionModal === 'receive' ? '委外回厂收货(109+加工费+101)' : actionModal === 'return' ? '外协余料退回(262)' : '外协损耗报废(551)'"
      @cancel="actionModal = null"
      @ok="submitAction"
    >
      <a-form layout="vertical">
        <a-form-item v-if="actionModal !== 'scrap'" label="仓库">
          <a-select
            v-model:value="actionForm.warehouse_id"
            :options="warehouses.map((w) => ({ value: w.id, label: `${w.warehouse_code} · ${w.warehouse_name}` }))"
            @change="actionForm.location_id = undefined"
          />
        </a-form-item>
        <a-form-item v-if="actionModal !== 'scrap'" label="库位">
          <a-select v-model:value="actionForm.location_id" show-search option-filter-prop="label" :options="locationOptions(actionForm.warehouse_id)" />
        </a-form-item>
        <a-form-item label="数量">
          <a-input-number v-model:value="actionForm.quantity" class="w-full" :min="0.000001" />
        </a-form-item>
        <a-form-item v-if="actionModal === 'receive'" label="来料不良/报废数">
          <a-input-number v-model:value="actionForm.scrap_quantity" class="w-full" :min="0" />
        </a-form-item>
        <a-form-item v-if="actionModal === 'receive'" label="回厂批次号（可选）">
          <a-input v-model:value="actionForm.lot_no" />
        </a-form-item>
        <a-form-item v-if="actionModal === 'return' || actionModal === 'scrap'" label="原因说明（报废必填 ≥3 字）">
          <a-input v-model:value="actionForm.reason" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
