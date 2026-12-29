import { requestClient } from '#/api/request';

const base = '/api/v1/mes/substitute';

export interface SubstituteRule {
  id: number;
  rule_code: string;
  original_material_id: number;
  substitute_material_id: number;
  original_code_snapshot: string;
  original_name_snapshot: string;
  original_unit_code_snapshot: string;
  substitute_code_snapshot: string;
  substitute_name_snapshot: string;
  substitute_unit_code_snapshot: string;
  conversion_ratio: number | string;
  priority: number;
  product_material_id?: number;
  operation_id?: number;
  customer_id?: number;
  customer_restriction_mode: 'ALLOW_ONLY' | 'ANY' | 'FORBID';
  effective_from?: string;
  effective_to?: string;
  status: 'APPROVED' | 'DISABLED' | 'DRAFT' | 'PENDING_APPROVAL' | 'REJECTED';
  approval_notes?: string;
  remark?: string;
  created_time: string;
}

export interface MrpReliefLine {
  id: number;
  mrp_run_id: number;
  mrp_requirement_id: number;
  rule_id: number;
  original_code_snapshot: string;
  substitute_code_snapshot: string;
  conversion_ratio_snapshot: number | string;
  shortage_original_quantity: number | string;
  relieved_original_quantity: number | string;
  allocated_substitute_quantity: number | string;
  remaining_shortage_quantity: number | string;
}

export interface MrpReliefSummary {
  mrp_run_id: number;
  total_shortage_original: number | string;
  total_relieved_original: number | string;
  total_remaining_shortage: number | string;
  lines: MrpReliefLine[];
  remaining_substitute_pool: Record<string, number | string>;
}

export interface WorkOrderSubstituteApproval {
  id: number;
  approval_no: string;
  work_order_id: number;
  requirement_id: number;
  rule_id: number;
  original_code_snapshot: string;
  substitute_code_snapshot: string;
  substitute_unit_code_snapshot: string;
  conversion_ratio_snapshot: number | string;
  approved_original_quantity: number | string;
  approved_substitute_quantity: number | string;
  issued_substitute_quantity: number | string;
  returned_substitute_quantity: number | string;
  consumed_substitute_quantity: number | string;
  status: 'ACTIVE' | 'CANCELLED';
  reason: string;
  approved_at?: string;
}

export interface SubstituteTraceLotItem {
  material_id: number;
  material_code: string;
  lot_id?: number;
  lot_no?: string;
  issued_quantity: number | string;
  returned_quantity: number | string;
  consumed_quantity: number | string;
  is_substitute: boolean;
  approval_no?: string;
  conversion_ratio?: number | string;
}

export interface WorkOrderSubstituteTraceRow {
  requirement_id: number;
  line_no: number;
  theoretical_material_code: string;
  theoretical_material_name: string;
  theoretical_required_quantity: number | string;
  total_issued_equivalent_quantity: number | string;
  total_returned_equivalent_quantity: number | string;
  frozen_approvals: WorkOrderSubstituteApproval[];
  actual_materials: SubstituteTraceLotItem[];
}

export interface WorkOrderSubstituteTraceReport {
  work_order_id: number;
  work_order_no: string;
  product_code: string;
  product_name: string;
  bom_code: string;
  bom_version: string;
  requirements: WorkOrderSubstituteTraceRow[];
  output_lots: Array<{
    good_quantity: number | string;
    lot_id?: number;
    lot_no?: string;
    report_no: string;
    scrap_quantity: number | string;
  }>;
}

export const getSubstituteRulesApi = (params?: { original_material_id?: number; status?: string }) =>
  requestClient.get<SubstituteRule[]>(`${base}/rules`, { params });

export const createSubstituteRuleApi = (data: Record<string, unknown>) =>
  requestClient.post<SubstituteRule>(`${base}/rules`, data);

export const submitSubstituteRuleApi = (ruleId: number) =>
  requestClient.post<SubstituteRule>(`${base}/rules/${ruleId}/submit`);

export const approveSubstituteRuleApi = (ruleId: number, data: { approved: boolean; notes?: string }) =>
  requestClient.post<SubstituteRule>(`${base}/rules/${ruleId}/approve`, data);

export const disableSubstituteRuleApi = (ruleId: number) =>
  requestClient.post<SubstituteRule>(`${base}/rules/${ruleId}/disable`);

export const simulateMrpSubstituteReliefApi = (mrpRunId: number, data?: { customer_id?: number }) =>
  requestClient.post<MrpReliefSummary>(`${base}/mrp-runs/${mrpRunId}/simulate-relief`, data ?? {});

export const getWorkOrderSubstituteApprovalsApi = (workOrderId: number) =>
  requestClient.get<WorkOrderSubstituteApproval[]>(`${base}/work-orders/${workOrderId}/approvals`);

export const freezeWorkOrderSubstituteApi = (workOrderId: number, data: Record<string, unknown>) =>
  requestClient.post<WorkOrderSubstituteApproval>(`${base}/work-orders/${workOrderId}/approve`, data);

export const getWorkOrderSubstituteTraceApi = (workOrderId: number) =>
  requestClient.get<WorkOrderSubstituteTraceReport>(`${base}/work-orders/${workOrderId}/trace`);
