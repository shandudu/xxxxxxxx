import { requestClient } from '#/api/request';

const base = '/api/v1/mes/serial-wip';

export type WipSerialStatus =
  | 'COMPLETED'
  | 'NG_HOLD'
  | 'PASSED_OP'
  | 'REGISTERED'
  | 'REWORK'
  | 'SCRAPPED';
export type WipPassAction = 'NG_HOLD' | 'PASS' | 'REGISTER' | 'REWORK_RETURN' | 'SCRAP';
export type KeypartBindingStatus = 'BOUND' | 'UNBOUND_REPLACED';
export type KeypartUnbindDisposition = 'HOLD' | 'RELEASE_ACTIVE' | 'SCRAP';

export interface WipSerialUnit {
  id: number;
  serial_id: number;
  serial_no: string;
  work_order_id: number;
  product_material_id: number;
  lot_id: number | null;
  current_operation_id: number | null;
  current_sequence_no: number | null;
  next_operation_id: number | null;
  wip_status: WipSerialStatus;
  rework_count: number;
  last_passed_at: string | null;
  completed_at: string | null;
  remark: string | null;
  work_order_no: string;
  product_code: string;
  current_operation_code: string | null;
  next_operation_code: string | null;
}

export interface WipSerialPassLog {
  id: number;
  pass_no: string;
  wip_serial_id: number;
  serial_no: string;
  work_order_id: number;
  work_order_operation_id: number;
  sequence_no: number;
  workstation_id: number | null;
  equipment_id: number | null;
  action: WipPassAction;
  result: string;
  process_params_json: Record<string, any> | null;
  defect_code: string | null;
  idempotency_key: string;
  operator_id: number | null;
  occurred_at: string;
  remark: string | null;
  operation_code: string;
}

export interface WipKeypartBinding {
  id: number;
  binding_no: string;
  wip_serial_id: number;
  parent_serial_no: string;
  work_order_id: number;
  work_order_operation_id: number;
  requirement_id: number;
  component_material_id: number;
  component_serial_id: number | null;
  component_serial_no: string | null;
  component_lot_id: number | null;
  component_lot_no: string | null;
  feeding_id: number | null;
  substitute_approval_id: number | null;
  quantity: number | string;
  status: KeypartBindingStatus;
  trace_relation_id: number | null;
  bound_by: number | null;
  bound_at: string;
  unbound_by: number | null;
  unbound_at: string | null;
  unbound_reason: string | null;
  component_material_code: string;
  component_material_name: string;
}

export interface SerialGenealogy {
  unit: WipSerialUnit;
  pass_logs: WipSerialPassLog[];
  active_keyparts: WipKeypartBinding[];
  replaced_keyparts: WipKeypartBinding[];
  packed_hu_codes: string[];
}

export const getWipSerialUnitsApi = (params: { wip_status?: string; work_order_id?: number } = {}) =>
  requestClient.get<WipSerialUnit[]>(`${base}/units`, { params });

export const registerWipSerialsApi = (data: {
  lot_id?: number;
  remark?: string;
  serial_nos: string[];
  work_order_id: number;
}) => requestClient.post<WipSerialUnit[]>(`${base}/register`, data);

export const passWipStationApi = (data: {
  defect_code?: string;
  enforce_esop_gate?: boolean;
  enforce_keypart_check?: boolean;
  equipment_id?: number;
  idempotency_key?: string;
  process_params?: Record<string, any>;
  remark?: string;
  result: 'NG' | 'OK';
  serial_no: string;
  work_order_operation_id: number;
  workstation_id?: number;
}) => requestClient.post<WipSerialUnit>(`${base}/pass`, data);

export const bindKeypartApi = (data: {
  component_lot_id?: number;
  component_lot_no?: string;
  component_material_id: number;
  component_serial_no?: string;
  feeding_id?: number;
  parent_serial_no: string;
  quantity?: number;
  requirement_id: number;
  substitute_approval_id?: number;
  work_order_operation_id: number;
}) => requestClient.post<WipKeypartBinding>(`${base}/keyparts/bind`, data);

export const unbindKeypartApi = (
  bindingId: number,
  data: { disposition?: KeypartUnbindDisposition; reason: string },
) => requestClient.post<WipKeypartBinding>(`${base}/keyparts/${bindingId}/unbind`, data);

export const reworkReturnWipApi = (data: {
  defect_code?: string;
  remark?: string;
  serial_no: string;
  target_operation_id: number;
}) => requestClient.post<WipSerialUnit>(`${base}/rework-return`, data);

export const getSerialGenealogyApi = (serialNo: string) =>
  requestClient.get<SerialGenealogy>(`${base}/genealogy/${encodeURIComponent(serialNo)}`);
