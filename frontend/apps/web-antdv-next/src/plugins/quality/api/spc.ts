import { requestClient } from '#/api/request';

const base = '/api/v1/mes/spc';

export interface SpcControlPlan {
  id: number;
  plan_code: string;
  plan_name: string;
  material_id: number;
  characteristic_name: string;
  unit: string;
  chart_type: 'I_MR' | 'XBAR_R';
  subgroup_size: number;
  sampling_interval_minutes: number;
  min_subgroups_for_capability: number;
  usl?: number | string;
  lsl?: number | string;
  target_value?: number | string;
  ucl_x?: number | string;
  cl_x?: number | string;
  lcl_x?: number | string;
  ucl_r?: number | string;
  cl_r?: number | string;
  lcl_r?: number | string;
  limits_locked: boolean;
  auto_trigger_andon: boolean;
  status: string;
}

export interface SpcSubgroup {
  id: number;
  control_plan_id: number;
  subgroup_no: number;
  sampled_at: string;
  sample_size: number;
  x_bar: number | string;
  r_value: number | string;
  std_dev: number | string;
  spec_violation: boolean;
  ooc_status: string;
  violated_rules?: string;
}

export interface SpcAlert {
  id: number;
  alert_no: string;
  control_plan_id: number;
  subgroup_id: number;
  rule_code: string;
  severity: string;
  status: string;
  andon_event_id?: number;
  ncr_id?: number;
  disposition_notes?: string;
}

export interface SpcAnalysisReport {
  plan: SpcControlPlan;
  subgroup_count: number;
  total_sample_count: number;
  capability_status: 'INSUFFICIENT_SAMPLES' | 'NO_SPEC_LIMITS' | 'SUFFICIENT' | 'ZERO_VARIATION';
  message: string;
  x_double_bar?: number | string;
  r_bar?: number | string;
  ucl_x?: number | string;
  cl_x?: number | string;
  lcl_x?: number | string;
  ucl_r?: number | string;
  cl_r?: number | string;
  lcl_r?: number | string;
  cp?: number | string;
  cpk?: number | string;
  pp?: number | string;
  ppk?: number | string;
  out_of_control_count: number;
  spec_violation_count: number;
  subgroups: SpcSubgroup[];
  alerts: SpcAlert[];
}

export const getSpcPlansApi = (material_id?: number) =>
  requestClient.get<SpcControlPlan[]>(`${base}/plans`, { params: { material_id } });

export const createSpcPlanApi = (data: Record<string, unknown>) =>
  requestClient.post<SpcControlPlan>(`${base}/plans`, data);

export const recordSpcSubgroupApi = (planId: number, data: Record<string, unknown>) =>
  requestClient.post<SpcSubgroup>(`${base}/plans/${planId}/subgroups`, data);

export const lockSpcControlLimitsApi = (planId: number) =>
  requestClient.post<SpcControlPlan>(`${base}/plans/${planId}/lock-limits`);

export const analyzeSpcPlanApi = (planId: number) =>
  requestClient.get<SpcAnalysisReport>(`${base}/plans/${planId}/analysis`);

export const resolveSpcAlertApi = (alertId: number, data: { disposition_notes: string; ncr_id?: number }) =>
  requestClient.post<SpcAlert>(`${base}/alerts/${alertId}/resolve`, data);
