import type { BomOption } from '../../bom/api';
import type { RoutingOption } from '../../routing/api';

import { requestClient } from '#/api/request';

const base = '/api/v1/mes/eco';
export type EcoStatus = 'DRAFT' | 'SUBMITTED' | 'APPROVED' | 'APPLIED' | 'CANCELLED';
export type EcoAction = 'submit' | 'approve' | 'reject' | 'cancel' | 'apply';
export type ImpactDecision = 'KEEP_OLD' | 'REPLAN_ACK';
export interface EcoPolicy { material_id: number; required: boolean }
export interface CreateEco {
  source_bom_id: number; source_routing_id: number;
  new_bom_code: string; new_bom_version: string;
  new_routing_code: string; new_routing_version: string;
  effective_at: string; reason: string; idempotency_key: string;
}
export interface EcoActionInput { expected_version: number; idempotency_key: string; reason: string }
export interface ConfirmEcoImpact { decision: ImpactDecision; idempotency_key: string; reason: string }
export interface EcoHeader {
  id: number; change_no: string; product_material_id: number;
  source_bom_id: number; source_routing_id: number;
  target_bom_id: number; target_routing_id: number;
  reason: string; effective_at: string; status: EcoStatus; version: number;
  created_by: number; submitted_by: number | null; approved_by: number | null;
  applied_at: string | null; created_time: string;
}
export interface EcoActionDetail { id: number; action: string; operated_by: number; created_time: string; payload: Record<string, unknown> }
export interface EcoDifference { scope: string; path: string; before: unknown; after: unknown }
export interface EcoDetail extends EcoHeader {
  snapshot: Record<string, unknown> | null; snapshot_hash: string | null;
  differences: EcoDifference[]; actions: EcoActionDetail[];
}
export interface EcoPage { items: EcoHeader[]; total: number; page: number; size: number }
export interface EcoImpact {
  id: number; change_id: number; entity_type: string; entity_id: number;
  snapshot: Record<string, unknown>; decision: string; reason: string | null;
  confirmed_by: number | null; confirmed_at: string | null;
}
export interface EcoImpactPage { items: EcoImpact[]; total: number; pending: number; page: number; size: number }
export interface EcoPreviewPage { items: Record<string, unknown>[]; total: number; page: number; size: number }
export const getEcoPolicy = (id: number) => requestClient.get<EcoPolicy>(`${base}/policies/${id}`);
export const saveEcoPolicy = (id: number, data: { required: boolean }) => requestClient.put<EcoPolicy>(`${base}/policies/${id}`, data);
export const getEcos = (params: { page: number; size: number; status?: EcoStatus; material_id?: number }) => requestClient.get<EcoPage>(`${base}/changes`, { params });
export const getEco = (id: number) => requestClient.get<EcoDetail>(`${base}/changes/${id}`);
export const createEco = (data: CreateEco) => requestClient.post<EcoDetail>(`${base}/changes`, data);
export const actEco = (id: number, action: EcoAction, data: EcoActionInput) => requestClient.post<EcoDetail>(`${base}/changes/${id}/${action}`, data);
export const getEcoImpacts = (id: number, page: number, size: number) => requestClient.get<EcoImpactPage>(`${base}/changes/${id}/impacts`, { params: { page, size } });
export const getEcoPreview = (id: number, page: number, size: number) => requestClient.get<EcoPreviewPage>(`${base}/changes/${id}/impact-preview`, { params: { page, size } });
export const confirmEcoImpact = (id: number, impactId: number, data: ConfirmEcoImpact) => requestClient.post<EcoImpact>(`${base}/changes/${id}/impacts/${impactId}/confirm`, data);
// Both existing option endpoints only expose currently effective ACTIVE versions.
export const getEcoSourceOptions = (product_material_id: number) => Promise.all([
  requestClient.get<BomOption[]>('/api/v1/mes/bom/options', { params: { product_material_id } }),
  requestClient.get<RoutingOption[]>('/api/v1/mes/routing/options', { params: { product_material_id, routing_type: 'STANDARD' } }),
]);

