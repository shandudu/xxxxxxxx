import type { Recordable } from '@vben/types';

import { requestClient } from '#/api/request';

const baseUrl = '/api/v1/mes/packaging';

export interface PackagingSpecification {
  allow_mixed_lot: boolean;
  allow_partial_carton: boolean;
  cartons_per_pallet?: number;
  id: number;
  label_template_code?: string;
  material_id: number;
  require_quality_release: boolean;
  require_weight_check: boolean;
  spec_code: string;
  spec_name: string;
  status: string;
  target_gross_weight?: number | string;
  units_per_carton: number | string;
  version: string;
  weight_tolerance?: number | string;
}

export interface PackagingContent {
  id: number;
  lot_id?: number;
  quantity: number | string;
  scan_type: string;
  scanned_code: string;
  serial_id?: number;
}

export interface HandlingUnit {
  task_id: number;
  capacity: number | string;
  contents: PackagingContent[];
  gross_weight?: number | string;
  hu_code: string;
  hu_type: string;
  id: number;
  quantity: number | string;
  status: string;
  weight_result?: string;
}

export interface PackagingTask {
  handling_units: HandlingUnit[];
  id: number;
  lot_id?: number;
  material_id: number;
  packed_quantity: number | string;
  planned_quantity: number | string;
  production_report_id: number;
  specification_id: number;
  status: string;
  task_no: string;
  work_order_id: number;
}

export interface PackagingDashboard {
  active_tasks: number;
  draft_tasks: number;
  held_handling_units: number;
  open_handling_units: number;
  packed_quantity: number | string;
  packed_tasks: number;
  planned_quantity: number | string;
  released_tasks: number;
}

export const getPackagingDashboardApi = () => requestClient.get<PackagingDashboard>(`${baseUrl}/dashboard`);
export const getPackagingHuByCodeApi = (code: string) => requestClient.get<HandlingUnit>(`${baseUrl}/handling-units/by-code/${encodeURIComponent(code)}`);
export const getPackagingSpecificationsApi = () => requestClient.get<PackagingSpecification[]>(`${baseUrl}/specifications`);
export const createPackagingSpecificationApi = (data: Recordable<any>) => requestClient.post<PackagingSpecification>(`${baseUrl}/specifications`, data);
export interface PackagingTaskPage { items: PackagingTask[]; total: number; page: number; size: number }
export interface PackagingLabelDocument {
  unit: string;
  lots: { lot_no: string; production_date?: string; expiry_date?: string }[];
  version: number;
  hu_code: string; material_code: string; material_name: string; work_order_no: string;
  quantity: number | string; template_code: string; contents: PackagingContent[];
}
export type PackagingHistoryKind = 'WEIGHT' | 'INSPECTION' | 'LABEL' | 'REWORK' | 'SCAN';
export interface PackagingHistoryItem {
  scanned_code?: string; scan_type?: string; quantity?: string | number; scanned_by?: number | null;
  id: number; created_time: string; result?: string; gross_weight?: string | number;
  net_weight?: string | number; template_code?: string; copies?: number; reason?: string; notes?: string;
}
export interface PackagingHistoryPage { items: PackagingHistoryItem[]; total: number; page: number; size: number; kind: PackagingHistoryKind }
export const getPackagingHistoryApi = (id: number, params: { kind: PackagingHistoryKind; page: number; size: number }) => requestClient.get<PackagingHistoryPage>(`${baseUrl}/handling-units/${id}/history`, { params });
export const getPackagingTasksApi = (params: { page: number; size: number }) => requestClient.get<PackagingTaskPage>(`${baseUrl}/tasks`, { params });
export const getPackagingTaskApi = (id: number) => requestClient.get<PackagingTask>(`${baseUrl}/tasks/${id}`);
export const getPackagingLabelDocumentApi = (id: number) => requestClient.get<PackagingLabelDocument>(`${baseUrl}/handling-units/${id}/label-document`);
export const createPackagingTaskApi = (data: Recordable<any>) => requestClient.post<PackagingTask>(`${baseUrl}/tasks`, data);
export const releasePackagingTaskApi = (id: number) => requestClient.post<PackagingTask>(`${baseUrl}/tasks/${id}/release`);
export const startPackagingTaskApi = (id: number) => requestClient.post<PackagingTask>(`${baseUrl}/tasks/${id}/start`);
export const createHandlingUnitApi = (id: number, data: Recordable<any>) => requestClient.post<HandlingUnit>(`${baseUrl}/tasks/${id}/handling-units`, data);
export const scanPackagingItemApi = (id: number, data: Recordable<any>) => requestClient.post<HandlingUnit>(`${baseUrl}/handling-units/${id}/scan`, data);
export const recordPackagingWeightApi = (id: number, data: Recordable<any>) => requestClient.post(`${baseUrl}/handling-units/${id}/weight`, data);
export const sealHandlingUnitApi = (id: number, data: Recordable<any>) => requestClient.post<HandlingUnit>(`${baseUrl}/handling-units/${id}/seal`, data);
export const inspectHandlingUnitApi = (id: number, data: Recordable<any>) => requestClient.post(`${baseUrl}/handling-units/${id}/inspection`, data);
export const printPackagingLabelApi = (id: number, data: Recordable<any>) => requestClient.post(`${baseUrl}/handling-units/${id}/labels`, data);
export const releasePackagingToStockApi = (id: number) => requestClient.post<PackagingTask>(`${baseUrl}/tasks/${id}/release-to-stock`);
export const startPackagingReworkApi = (id: number, data: { reason: string; instructions: string; idempotency_key: string }) => requestClient.post(`${baseUrl}/handling-units/${id}/rework`, data);
