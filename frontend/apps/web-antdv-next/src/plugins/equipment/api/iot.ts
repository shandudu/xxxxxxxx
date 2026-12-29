import { requestClient } from '#/api/request';

const base = '/api/v1/mes/iot';

export interface IotEndpoint {
  id: number;
  endpoint_code: string;
  endpoint_name: string;
  equipment_id: number;
  device_type: 'ELECTRONIC_SCALE' | 'GENERIC_SENSOR' | 'LINE_STATUS' | 'PLC_COUNTER';
  protocol: 'HTTP_WEBHOOK' | 'MQTT_BRIDGE';
  counter_mode: 'CUMULATIVE' | 'DELTA' | 'SNAPSHOT';
  scale_factor: number | string;
  field_mapping?: Record<string, any>;
  status: string;
  remark?: string;
}

export interface IotRawEvent {
  id: number;
  endpoint_id: number;
  equipment_id: number;
  source_event_id: string;
  event_type: string;
  device_time: string;
  received_time: string;
  raw_payload: Record<string, any>;
  mapped_value: number | string;
  delta_value: number | string;
  unit: string;
  work_order_id?: number;
  out_of_order: boolean;
  late_arrival: boolean;
  counter_reset_detected: boolean;
  replay_count: number;
  status: string;
  duplicate_ignored?: boolean;
}

export interface IotOeeReconciliation {
  id: number;
  reconcile_no: string;
  equipment_id: number;
  work_order_id: number;
  period_start: string;
  period_end: string;
  device_raw_count: number | string;
  device_weight_total: number | string;
  device_downtime_minutes: number | string;
  counter_reset_count: number;
  out_of_order_count: number;
  late_arrival_count: number;
  manual_good_quantity: number | string;
  manual_scrap_quantity: number | string;
  variance_quantity: number | string;
  status: string;
  reconciliation_reason?: string;
}

export const getIotEndpointsApi = (equipment_id?: number) =>
  requestClient.get<IotEndpoint[]>(`${base}/endpoints`, { params: { equipment_id } });

export const createIotEndpointApi = (data: Record<string, unknown>) =>
  requestClient.post<IotEndpoint>(`${base}/endpoints`, data);

export const getIotEventsApi = (params?: { endpoint_id?: number; work_order_id?: number }) =>
  requestClient.get<IotRawEvent[]>(`${base}/events`, { params });

export const ingestIotEventApi = (data: Record<string, unknown>) =>
  requestClient.post<IotRawEvent>(`${base}/events/ingest`, data);

export const replayIotEventApi = (eventId: number) =>
  requestClient.post<IotRawEvent>(`${base}/events/${eventId}/replay`);

export const getOeeReconciliationsApi = () =>
  requestClient.get<IotOeeReconciliation[]>(`${base}/reconciliations`);

export const createOeeReconciliationApi = (data: Record<string, unknown>) =>
  requestClient.post<IotOeeReconciliation>(`${base}/reconciliations`, data);

export const confirmOeeReconciliationApi = (recId: number, data: { reconciliation_reason?: string }) =>
  requestClient.post<IotOeeReconciliation>(`${base}/reconciliations/${recId}/confirm`, data);
