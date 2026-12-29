import { requestClient } from '#/api/request';

const base = '/api/v1/erp/quotation';

export interface QuotationTier {
  id: number;
  tier_no: number;
  min_quantity: number | string;
  max_quantity?: number | string;
  discount_rate: number | string;
  quoted_unit_price: number | string;
  estimated_unit_cost: number | string;
  estimated_margin_rate: number | string;
  lead_time_days: number;
}

export interface ManufacturingQuotation {
  id: number;
  quote_no: string;
  quote_group_code: string;
  version_no: number;
  customer_id: number;
  customer_code_snapshot: string;
  customer_name_snapshot: string;
  product_material_id: number;
  product_code_snapshot: string;
  product_name_snapshot: string;
  currency: string;
  valid_until: string;
  material_unit_cost: number | string;
  labor_unit_cost: number | string;
  overhead_unit_cost: number | string;
  subcontract_unit_cost: number | string;
  tooling_amortized_unit_cost: number | string;
  estimated_total_unit_cost: number | string;
  target_margin_rate: number | string;
  status: string;
  sales_order_id?: number;
  sales_order_no?: string;
  converted_quantity?: number | string;
  converted_unit_price?: number | string;
  tiers: QuotationTier[];
}

export interface MarginLookbackReport {
  quotation_id: number;
  quote_no: string;
  sales_order_id?: number;
  sales_order_no?: string;
  quantity: number | string;
  quoted_unit_price: number | string;
  estimated_revenue: number | string;
  estimated_unit_cost: number | string;
  estimated_total_cost: number | string;
  estimated_gross_profit: number | string;
  estimated_margin_rate: number | string;
  actual_cost_source: string;
  actual_unit_cost?: number | string;
  actual_total_cost?: number | string;
  actual_gross_profit?: number | string;
  actual_margin_rate?: number | string;
  cost_variance?: number | string;
  margin_rate_variance_pct?: number | string;
}

export const getQuotationsApi = (params?: { customer_id?: number; status?: string }) =>
  requestClient.get<ManufacturingQuotation[]>(base, { params });

export const createQuotationApi = (data: Record<string, unknown>) =>
  requestClient.post<ManufacturingQuotation>(base, data);

export const submitQuotationApi = (quoteId: number) =>
  requestClient.post<ManufacturingQuotation>(`${base}/${quoteId}/submit`);

export const approveQuotationApi = (quoteId: number, data: { approved: boolean; notes?: string }) =>
  requestClient.post<ManufacturingQuotation>(`${base}/${quoteId}/approve`, data);

export const convertQuotationToSoApi = (quoteId: number, data: Record<string, unknown>) =>
  requestClient.post<ManufacturingQuotation>(`${base}/${quoteId}/convert-so`, data);

export const getQuotationMarginLookbackApi = (quoteId: number, actual_work_order_id?: number) =>
  requestClient.get<MarginLookbackReport>(`${base}/${quoteId}/margin-lookback`, {
    params: { actual_work_order_id },
  });
