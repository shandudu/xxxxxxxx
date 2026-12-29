<script lang="ts" setup>
import type {
  KeypartUnbindDisposition,
  SerialGenealogy,
  WipKeypartBinding,
  WipSerialUnit,
} from '../api/serial-wip';

import { onMounted, ref } from 'vue';
import { message } from 'antdv-next';

import {
  bindKeypartApi,
  getSerialGenealogyApi,
  getWipSerialUnitsApi,
  passWipStationApi,
  registerWipSerialsApi,
  reworkReturnWipApi,
  unbindKeypartApi,
} from '../api/serial-wip';

const activeSubTab = ref('register');
const loading = ref(false);
const saving = ref(false);

const units = ref<WipSerialUnit[]>([]);
const filterWorkOrderId = ref<number | undefined>(undefined);
const filterStatus = ref<string | undefined>(undefined);

const registerForm = ref({
  work_order_id: undefined as number | undefined,
  serial_nos_text: '',
  lot_id: undefined as number | undefined,
  remark: '',
});

const passForm = ref({
  serial_no: '',
  work_order_operation_id: undefined as number | undefined,
  result: 'OK' as 'NG' | 'OK',
  workstation_id: undefined as number | undefined,
  equipment_id: undefined as number | undefined,
  defect_code: '',
  process_params_text: '',
  enforce_keypart_check: true,
  enforce_esop_gate: true,
  idempotency_key: '',
  remark: '',
});

const bindForm = ref({
  parent_serial_no: '',
  work_order_operation_id: undefined as number | undefined,
  requirement_id: undefined as number | undefined,
  component_material_id: undefined as number | undefined,
  quantity: 1,
  component_serial_no: '',
  component_lot_no: '',
  feeding_id: undefined as number | undefined,
  substitute_approval_id: undefined as number | undefined,
});

const reworkModalOpen = ref(false);
const reworkForm = ref({
  serial_no: '',
  target_operation_id: undefined as number | undefined,
  defect_code: '',
  remark: '',
});

const unbindModalOpen = ref(false);
const unbindTarget = ref<WipKeypartBinding | null>(null);
const unbindForm = ref({
  reason: '',
  disposition: 'RELEASE_ACTIVE' as KeypartUnbindDisposition,
});

const genealogyQuery = ref('');
const genealogy = ref<SerialGenealogy | null>(null);

const statusColorMap: Record<string, string> = {
  REGISTERED: 'blue',
  PASSED_OP: 'processing',
  REWORK: 'purple',
  NG_HOLD: 'red',
  COMPLETED: 'green',
  SCRAPPED: 'default',
  BOUND: 'green',
  UNBOUND_REPLACED: 'orange',
};

const unitColumns = [
  { title: '单件 SN', dataIndex: 'serial_no', key: 'serial_no' },
  { title: '工单号', dataIndex: 'work_order_no', key: 'work_order_no' },
  { title: '产品编码', dataIndex: 'product_code', key: 'product_code' },
  { title: '当前工序', key: 'current_op' },
  { title: '下一必过工序', dataIndex: 'next_operation_code', key: 'next_operation_code' },
  { title: '返工次数', dataIndex: 'rework_count', key: 'rework_count' },
  { title: '状态', dataIndex: 'wip_status', key: 'wip_status' },
  { title: '操作', key: 'action' },
];

const passLogColumns = [
  { title: '流水号', dataIndex: 'pass_no', key: 'pass_no' },
  { title: '序号', dataIndex: 'sequence_no', key: 'sequence_no' },
  { title: '工序', dataIndex: 'operation_code', key: 'operation_code' },
  { title: '动作', dataIndex: 'action', key: 'action' },
  { title: '结果', dataIndex: 'result', key: 'result' },
  { title: '不良码', dataIndex: 'defect_code', key: 'defect_code' },
  { title: '工艺参数', key: 'params' },
  { title: '过站时间', dataIndex: 'occurred_at', key: 'occurred_at' },
];

const keypartColumns = [
  { title: '绑定单号', dataIndex: 'binding_no', key: 'binding_no' },
  { title: '物料', key: 'material' },
  { title: '子件 SN', dataIndex: 'component_serial_no', key: 'component_serial_no' },
  { title: '子件批号', dataIndex: 'component_lot_no', key: 'component_lot_no' },
  { title: '数量', dataIndex: 'quantity', key: 'quantity' },
  { title: '状态', dataIndex: 'status', key: 'status' },
  { title: '绑定时间', dataIndex: 'bound_at', key: 'bound_at' },
  { title: '解绑原因', dataIndex: 'unbound_reason', key: 'unbound_reason' },
  { title: '操作', key: 'action' },
];

async function refreshUnits() {
  loading.value = true;
  try {
    units.value = await getWipSerialUnitsApi({
      work_order_id: filterWorkOrderId.value,
      wip_status: filterStatus.value,
    });
  } finally {
    loading.value = false;
  }
}

async function submitRegister() {
  if (!registerForm.value.work_order_id) {
    message.warning('请填写工单 ID');
    return;
  }
  const serialNos = registerForm.value.serial_nos_text
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (serialNos.length === 0) {
    message.warning('请输入至少一个 SN 条码');
    return;
  }
  saving.value = true;
  try {
    const created = await registerWipSerialsApi({
      work_order_id: registerForm.value.work_order_id,
      serial_nos: serialNos,
      lot_id: registerForm.value.lot_id,
      remark: registerForm.value.remark || undefined,
    });
    message.success(`已赋码投产 ${created.length} 件`);
    registerForm.value.serial_nos_text = '';
    await refreshUnits();
  } finally {
    saving.value = false;
  }
}

async function submitPass() {
  if (!passForm.value.serial_no.trim() || !passForm.value.work_order_operation_id) {
    message.warning('请填写 SN 与工单工序 ID');
    return;
  }
  let parsedParams: Record<string, any> | undefined;
  if (passForm.value.process_params_text.trim()) {
    try {
      parsedParams = JSON.parse(passForm.value.process_params_text);
    } catch {
      message.error('工艺参数需为合法 JSON 格式');
      return;
    }
  }
  saving.value = true;
  try {
    const updated = await passWipStationApi({
      serial_no: passForm.value.serial_no.trim(),
      work_order_operation_id: passForm.value.work_order_operation_id,
      result: passForm.value.result,
      workstation_id: passForm.value.workstation_id,
      equipment_id: passForm.value.equipment_id,
      defect_code: passForm.value.defect_code || undefined,
      process_params: parsedParams,
      enforce_keypart_check: passForm.value.enforce_keypart_check,
      enforce_esop_gate: passForm.value.enforce_esop_gate,
      idempotency_key: passForm.value.idempotency_key || undefined,
      remark: passForm.value.remark || undefined,
    });
    message.success(`过站完成：${updated.serial_no} → ${updated.wip_status}`);
    await refreshUnits();
  } finally {
    saving.value = false;
  }
}

async function submitBind() {
  if (
    !bindForm.value.parent_serial_no.trim() ||
    !bindForm.value.work_order_operation_id ||
    !bindForm.value.requirement_id ||
    !bindForm.value.component_material_id
  ) {
    message.warning('请完整填写父件 SN、工序 ID、需求行 ID 和子件物料 ID');
    return;
  }
  saving.value = true;
  try {
    const res = await bindKeypartApi({
      parent_serial_no: bindForm.value.parent_serial_no.trim(),
      work_order_operation_id: bindForm.value.work_order_operation_id,
      requirement_id: bindForm.value.requirement_id,
      component_material_id: bindForm.value.component_material_id,
      quantity: bindForm.value.quantity,
      component_serial_no: bindForm.value.component_serial_no || undefined,
      component_lot_no: bindForm.value.component_lot_no || undefined,
      feeding_id: bindForm.value.feeding_id,
      substitute_approval_id: bindForm.value.substitute_approval_id,
    });
    message.success(`关键件已绑定：${res.binding_no}`);
    bindForm.value.component_serial_no = '';
    if (genealogyQuery.value.trim().toUpperCase() === res.parent_serial_no) {
      await queryGenealogy();
    }
  } finally {
    saving.value = false;
  }
}

function openRework(unit: WipSerialUnit) {
  reworkForm.value = {
    serial_no: unit.serial_no,
    target_operation_id: unit.current_operation_id ?? undefined,
    defect_code: '',
    remark: '',
  };
  reworkModalOpen.value = true;
}

async function submitRework() {
  if (!reworkForm.value.target_operation_id) {
    message.warning('请填写回流目标工序 ID');
    return;
  }
  saving.value = true;
  try {
    await reworkReturnWipApi({
      serial_no: reworkForm.value.serial_no,
      target_operation_id: reworkForm.value.target_operation_id,
      defect_code: reworkForm.value.defect_code || undefined,
      remark: reworkForm.value.remark || undefined,
    });
    message.success('已发起不良返工回流');
    reworkModalOpen.value = false;
    await refreshUnits();
  } finally {
    saving.value = false;
  }
}

function openUnbind(binding: WipKeypartBinding) {
  unbindTarget.value = binding;
  unbindForm.value = { reason: '', disposition: 'RELEASE_ACTIVE' };
  unbindModalOpen.value = true;
}

async function submitUnbind() {
  if (!unbindTarget.value) return;
  if (unbindForm.value.reason.trim().length < 3) {
    message.warning('请输入至少 3 个字符的解绑原因');
    return;
  }
  saving.value = true;
  try {
    await unbindKeypartApi(unbindTarget.value.id, {
      reason: unbindForm.value.reason.trim(),
      disposition: unbindForm.value.disposition,
    });
    message.success('关键件已解绑并留存替换历史');
    unbindModalOpen.value = false;
    await queryGenealogy();
  } finally {
    saving.value = false;
  }
}

async function queryGenealogy(serialNo?: string) {
  const sn = (serialNo ?? genealogyQuery.value).trim();
  if (!sn) {
    message.warning('请输入父件 SN 或任意子件 SN');
    return;
  }
  genealogyQuery.value = sn;
  loading.value = true;
  try {
    genealogy.value = await getSerialGenealogyApi(sn);
    activeSubTab.value = 'genealogy';
  } finally {
    loading.value = false;
  }
}

function quickPass(unit: WipSerialUnit) {
  passForm.value.serial_no = unit.serial_no;
  passForm.value.work_order_operation_id = unit.next_operation_id ?? undefined;
  activeSubTab.value = 'pass';
}

onMounted(refreshUnits);
</script>

<template>
  <div class="space-y-4">
    <a-alert
      type="info"
      show-icon
      message="单件 SN 过站防跳站与关键件一对一装配追溯：按冻结工艺序严格锁站，启用 serial_control 的关键件未绑禁止放行；不良自动 NG_HOLD 并支持返工回流与换件历史留痕。"
    />

    <a-tabs v-model:active-key="activeSubTab">
      <a-tab-pane key="register" tab="SN 赋码投产">
        <a-card size="small" title="批量赋码注册" class="mb-4">
          <a-form layout="vertical" class="grid grid-cols-4 gap-3">
            <a-form-item label="工单 ID" required>
              <a-input-number v-model:value="registerForm.work_order_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="批次 ID（可选）">
              <a-input-number v-model:value="registerForm.lot_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="备注">
              <a-input v-model:value="registerForm.remark" />
            </a-form-item>
            <a-form-item label="操作">
              <a-button type="primary" :loading="saving" @click="submitRegister">批量注册 SN</a-button>
            </a-form-item>
            <a-form-item label="单件 SN 列表（空格、逗号或换行分隔，上限 500）" class="col-span-4" required>
              <a-textarea v-model:value="registerForm.serial_nos_text" :rows="3" placeholder="例如：SN-2026-0001, SN-2026-0002" />
            </a-form-item>
          </a-form>
        </a-card>

        <a-card size="small" title="单件在制队列">
          <template #extra>
            <div class="flex items-center gap-2">
              <a-input-number v-model:value="filterWorkOrderId" placeholder="工单 ID" :min="1" style="width: 120px" />
              <a-select
                v-model:value="filterStatus"
                allow-clear
                placeholder="全部状态"
                style="width: 140px"
                :options="[
                  { label: '已赋码', value: 'REGISTERED' },
                  { label: '过站中', value: 'PASSED_OP' },
                  { label: '返工中', value: 'REWORK' },
                  { label: '不良冻结', value: 'NG_HOLD' },
                  { label: '已完工', value: 'COMPLETED' },
                  { label: '已报废', value: 'SCRAPPED' },
                ]"
              />
              <a-button @click="refreshUnits">查询</a-button>
            </div>
          </template>
          <a-table :loading="loading" :data-source="units" :columns="unitColumns" row-key="id" size="small" :pagination="{ pageSize: 15 }">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'current_op'">
                {{ record.current_operation_code ? `${record.current_sequence_no} · ${record.current_operation_code}` : '—' }}
              </template>
              <template v-else-if="column.key === 'wip_status'">
                <a-tag :color="statusColorMap[record.wip_status] || 'default'">{{ record.wip_status }}</a-tag>
              </template>
              <template v-else-if="column.key === 'action'">
                <div class="flex gap-1">
                  <a-button
                    v-if="['REGISTERED', 'PASSED_OP', 'REWORK'].includes(record.wip_status) && record.next_operation_id"
                    size="small"
                    type="link"
                    @click="quickPass(record)"
                  >过站</a-button>
                  <a-button
                    v-if="record.wip_status === 'NG_HOLD'"
                    size="small"
                    type="link"
                    danger
                    @click="openRework(record)"
                  >返工回流</a-button>
                  <a-button size="small" type="link" @click="queryGenealogy(record.serial_no)">谱系</a-button>
                </div>
              </template>
            </template>
          </a-table>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="pass" tab="扫码过站防跳站">
        <a-card size="small" title="扫码过站校验与参数采集">
          <a-form layout="vertical" class="grid grid-cols-3 gap-3">
            <a-form-item label="单件 SN" required>
              <a-input v-model:value="passForm.serial_no" placeholder="扫描或输入单件 SN" />
            </a-form-item>
            <a-form-item label="工单工序 ID" required>
              <a-input-number v-model:value="passForm.work_order_operation_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="检验结果" required>
              <a-radio-group v-model:value="passForm.result">
                <a-radio-button value="OK">OK 放行</a-radio-button>
                <a-radio-button value="NG">NG 冻结</a-radio-button>
              </a-radio-group>
            </a-form-item>
            <a-form-item label="工位 ID（可选）">
              <a-input-number v-model:value="passForm.workstation_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="设备 ID（可选）">
              <a-input-number v-model:value="passForm.equipment_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="不良代码（NG 时填写）">
              <a-input v-model:value="passForm.defect_code" />
            </a-form-item>
            <a-form-item label="幂等键（可选）">
              <a-input v-model:value="passForm.idempotency_key" />
            </a-form-item>
            <a-form-item label="强制校验关键件绑定">
              <a-switch v-model:checked="passForm.enforce_keypart_check" />
            </a-form-item>
            <a-form-item label="强制校验 eSOP/首件门禁">
              <a-switch v-model:checked="passForm.enforce_esop_gate" />
            </a-form-item>
            <a-form-item label="工艺参数 JSON（可选）" class="col-span-2">
              <a-input v-model:value="passForm.process_params_text" placeholder='例如：{"weld_power_kw": 2.4, "leak_rate": 0.01}' />
            </a-form-item>
            <a-form-item label="提交过站">
              <a-button type="primary" :loading="saving" @click="submitPass">确认过站</a-button>
            </a-form-item>
          </a-form>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="keypart" tab="关键件绑定与换件">
        <a-card size="small" title="扫码装配关键子件（一对一 SN 或有效批次）">
          <a-form layout="vertical" class="grid grid-cols-3 gap-3">
            <a-form-item label="父件 SN" required>
              <a-input v-model:value="bindForm.parent_serial_no" />
            </a-form-item>
            <a-form-item label="工单工序 ID" required>
              <a-input-number v-model:value="bindForm.work_order_operation_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="工单物料需求 ID" required>
              <a-input-number v-model:value="bindForm.requirement_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="子件物料 ID" required>
              <a-input-number v-model:value="bindForm.component_material_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="子件 SN（一对一防重）">
              <a-input v-model:value="bindForm.component_serial_no" />
            </a-form-item>
            <a-form-item label="子件批号（批次管控）">
              <a-input v-model:value="bindForm.component_lot_no" />
            </a-form-item>
            <a-form-item label="装配数量">
              <a-input-number v-model:value="bindForm.quantity" class="w-full" :min="0.000001" />
            </a-form-item>
            <a-form-item label="来源挂料 ID（可选）">
              <a-input-number v-model:value="bindForm.feeding_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item label="替代审批 ID（替代料必填）">
              <a-input-number v-model:value="bindForm.substitute_approval_id" class="w-full" :min="1" />
            </a-form-item>
            <a-form-item class="col-span-3">
              <a-button type="primary" :loading="saving" @click="submitBind">绑定关键件并写入追溯谱系</a-button>
            </a-form-item>
          </a-form>
        </a-card>
      </a-tab-pane>

      <a-tab-pane key="genealogy" tab="单件全谱系穿透">
        <div class="mb-3 flex gap-2">
          <a-input v-model:value="genealogyQuery" placeholder="输入父件 SN 或任意子件 SN 反向穿透" style="max-width: 360px" @press-enter="queryGenealogy()" />
          <a-button type="primary" :loading="loading" @click="queryGenealogy()">穿透查询</a-button>
        </div>

        <a-empty v-if="!genealogy" description="请输入父件或子件 SN 查询完整过站与关键件谱系" />
        <div v-else class="space-y-4">
          <a-card size="small" :title="`单件摘要：${genealogy.unit.serial_no}`">
            <a-descriptions :column="3" size="small">
              <a-descriptions-item label="工单号">{{ genealogy.unit.work_order_no }}</a-descriptions-item>
              <a-descriptions-item label="产品编码">{{ genealogy.unit.product_code }}</a-descriptions-item>
              <a-descriptions-item label="当前状态">
                <a-tag :color="statusColorMap[genealogy.unit.wip_status] || 'default'">{{ genealogy.unit.wip_status }}</a-tag>
              </a-descriptions-item>
              <a-descriptions-item label="当前工序">{{ genealogy.unit.current_operation_code || '—' }}</a-descriptions-item>
              <a-descriptions-item label="下一必过工序">{{ genealogy.unit.next_operation_code || '已完工' }}</a-descriptions-item>
              <a-descriptions-item label="下游装箱 HU">
                <span v-if="genealogy.packed_hu_codes.length">{{ genealogy.packed_hu_codes.join(' / ') }}</span>
                <span v-else>未装箱</span>
              </a-descriptions-item>
            </a-descriptions>
          </a-card>

          <a-card size="small" title="过站时间轴与工艺参数">
            <a-table :data-source="genealogy.pass_logs" :columns="passLogColumns" row-key="id" size="small" :pagination="false">
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'params'">
                  <span v-if="record.process_params_json">{{ JSON.stringify(record.process_params_json) }}</span>
                  <span v-else>—</span>
                </template>
              </template>
            </a-table>
          </a-card>

          <a-card size="small" title="当前生效关键件">
            <a-table :data-source="genealogy.active_keyparts" :columns="keypartColumns" row-key="id" size="small" :pagination="false">
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'material'">
                  {{ record.component_material_code }} · {{ record.component_material_name }}
                </template>
                <template v-else-if="column.key === 'status'">
                  <a-tag :color="statusColorMap[record.status] || 'default'">{{ record.status }}</a-tag>
                </template>
                <template v-else-if="column.key === 'action'">
                  <a-button size="small" type="link" danger @click="openUnbind(record)">解绑换件</a-button>
                </template>
              </template>
            </a-table>
          </a-card>

          <a-card v-if="genealogy.replaced_keyparts.length" size="small" title="历史已替换/解绑关键件">
            <a-table :data-source="genealogy.replaced_keyparts" :columns="keypartColumns" row-key="id" size="small" :pagination="false">
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'material'">
                  {{ record.component_material_code }} · {{ record.component_material_name }}
                </template>
                <template v-else-if="column.key === 'status'">
                  <a-tag color="orange">{{ record.status }}</a-tag>
                </template>
                <template v-else-if="column.key === 'action'">—</template>
              </template>
            </a-table>
          </a-card>
        </div>
      </a-tab-pane>
    </a-tabs>

    <a-modal v-model:open="reworkModalOpen" title="不良返工回流" :confirm-loading="saving" @ok="submitRework">
      <a-form layout="vertical">
        <a-form-item label="单件 SN">
          <a-input :value="reworkForm.serial_no" disabled />
        </a-form-item>
        <a-form-item label="目标回流工序 ID（必须 ≤ 当前工序）" required>
          <a-input-number v-model:value="reworkForm.target_operation_id" class="w-full" :min="1" />
        </a-form-item>
        <a-form-item label="不良代码">
          <a-input v-model:value="reworkForm.defect_code" />
        </a-form-item>
        <a-form-item label="返工说明">
          <a-input v-model:value="reworkForm.remark" />
        </a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="unbindModalOpen" title="解绑关键件（保留更换历史）" :confirm-loading="saving" @ok="submitUnbind">
      <a-form layout="vertical">
        <a-form-item label="子件处置">
          <a-select
            v-model:value="unbindForm.disposition"
            :options="[
              { label: '退回良品可用（RELEASE_ACTIVE）', value: 'RELEASE_ACTIVE' },
              { label: '隔离待检（HOLD）', value: 'HOLD' },
              { label: '报废（SCRAP）', value: 'SCRAP' },
            ]"
          />
        </a-form-item>
        <a-form-item label="解绑原因（至少 3 个字符）" required>
          <a-textarea v-model:value="unbindForm.reason" :rows="3" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>
