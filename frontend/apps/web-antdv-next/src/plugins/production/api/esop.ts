import { requestClient } from '#/api/request';

const base = '/api/v1/mes/esop';

export type EsopContentType = 'IMAGE' | 'PDF' | 'STEP_GUIDE';
export type EsopDocumentStatus = 'ACTIVE' | 'DRAFT' | 'OBSOLETE';
export type FaiStatus = 'APPROVED' | 'OVERRIDDEN' | 'PENDING' | 'REJECTED';

export interface EsopStepItem {
  step_no: number;
  title: string;
  instruction: string;
  media_url?: string | null;
  key_param?: string | null;
}

export interface EsopDocument {
  id: number;
  doc_code: string;
  doc_title: string;
  version: string;
  operation_id: number;
  material_id: number | null;
  content_type: EsopContentType;
  attachment_url: string | null;
  steps: EsopStepItem[];
  require_confirmation: boolean;
  require_fai: boolean;
  status: EsopDocumentStatus;
  published_at: string | null;
  published_by: number | null;
  remark: string | null;
  created_time: string;
  operation_code: string;
  operation_name: string;
  material_code: string | null;
  material_name: string | null;
}

export interface WorkOrderOperationEsop {
  id: number;
  work_order_id: number;
  work_order_operation_id: number;
  esop_document_id: number;
  doc_code_snapshot: string;
  doc_title_snapshot: string;
  version_snapshot: string;
  content_type_snapshot: EsopContentType;
  attachment_url_snapshot: string | null;
  steps: EsopStepItem[];
  require_confirmation_snapshot: boolean;
  require_fai_snapshot: boolean;
  frozen_at: string;
  sequence_no: number;
  operation_code: string;
  operation_name: string;
  confirmed_by_current_operator: boolean;
  latest_fai_status: FaiStatus | null;
  latest_fai_id: number | null;
  gate_passed: boolean;
  blocking_reason: string | null;
}

export interface FaiMeasurementItem {
  param_name: string;
  spec: string;
  measured_value: string;
  passed: boolean;
}

export interface FaiRecord {
  id: number;
  fai_no: string;
  work_order_id: number;
  work_order_operation_id: number;
  wo_operation_esop_id: number | null;
  attempt_no: number;
  sample_quantity: number | string;
  status: FaiStatus;
  measurements: FaiMeasurementItem[];
  result_summary: string | null;
  submitted_by: number;
  submitted_at: string;
  decided_by: number | null;
  decided_at: string | null;
  decision_reason: string | null;
  override_by: number | null;
  override_at: string | null;
  override_reason: string | null;
  work_order_no: string;
  operation_name: string;
}

export interface ExecutionGateStatus {
  work_order_id: number;
  work_order_operation_id: number;
  has_esop: boolean;
  esop_snapshot_id: number | null;
  esop_version: string | null;
  require_confirmation: boolean;
  confirmed: boolean;
  require_fai: boolean;
  fai_status: FaiStatus | null;
  fai_id: number | null;
  can_start: boolean;
  blocking_reasons: string[];
}

export const getEsopDocumentsApi = (params?: {
  material_id?: number;
  operation_id?: number;
  status?: string;
}) => requestClient.get<EsopDocument[]>(`${base}/documents`, { params });

export const createEsopDocumentApi = (data: Record<string, unknown>) =>
  requestClient.post<EsopDocument>(`${base}/documents`, data);

export const updateEsopDocumentApi = (docId: number, data: Record<string, unknown>) =>
  requestClient.put<EsopDocument>(`${base}/documents/${docId}`, data);

export const publishEsopDocumentApi = (docId: number) =>
  requestClient.post<EsopDocument>(`${base}/documents/${docId}/publish`);

export const obsoleteEsopDocumentApi = (docId: number) =>
  requestClient.post<EsopDocument>(`${base}/documents/${docId}/obsolete`);

export const getOrderEsopSnapshotsApi = (orderId: number) =>
  requestClient.get<WorkOrderOperationEsop[]>(`${base}/work-orders/${orderId}/snapshots`);

export const getEsopGateStatusApi = (orderId: number, operationId: number) =>
  requestClient.get<ExecutionGateStatus>(`${base}/work-orders/${orderId}/operations/${operationId}/gate`);

export const confirmEsopApi = (
  orderId: number,
  operationId: number,
  data: { remark?: string; step_ack_count?: number },
) => requestClient.post(`${base}/work-orders/${orderId}/operations/${operationId}/confirm`, data);

export const getFaiListApi = (params?: {
  status?: string;
  work_order_id?: number;
  work_order_operation_id?: number;
}) => requestClient.get<FaiRecord[]>(`${base}/fai`, { params });

export const submitFaiApi = (
  orderId: number,
  operationId: number,
  data: { measurements: FaiMeasurementItem[]; result_summary?: string; sample_quantity: number },
) => requestClient.post<FaiRecord>(`${base}/work-orders/${orderId}/operations/${operationId}/fai`, data);

export const approveFaiApi = (faiId: number, reason?: string) =>
  requestClient.post<FaiRecord>(`${base}/fai/${faiId}/approve`, { reason });

export const rejectFaiApi = (faiId: number, reason: string) =>
  requestClient.post<FaiRecord>(`${base}/fai/${faiId}/reject`, { reason });

export const overrideFaiApi = (faiId: number, reason: string) =>
  requestClient.post<FaiRecord>(`${base}/fai/${faiId}/override`, { reason });
