import { requestClient } from '#/api/request';

const base = '/api/v1/erp/rfq';

export interface RfqLine {
  id: number;
  rfq_id: number;
  line_no: number;
  material_id: number;
  unit_id: number;
  requested_quantity: number | string;
  awarded_quantity: number | string;
  converted_quantity: number | string;
  material_code_snapshot: string;
  material_name_snapshot: string;
  unit_code_snapshot: string;
  unit_name_snapshot: string;
  target_delivery_at?: string;
  remark?: string;
}

export interface SupplierQuotationLine {
  id: number;
  quotation_id: number;
  rfq_line_id: number;
  material_id: number;
  quote_unit_id: number;
  quote_unit_code_snapshot: string;
  unit_conversion_factor: number | string;
  unit_price: number | string;
  tax_rate: number | string;
  normalized_unit_price: number | string;
  normalized_excl_tax_price: number | string;
  moq?: number | string;
  lead_time_days: number;
  remark?: string;
}

export interface SupplierQuotation {
  id: number;
  quote_no: string;
  rfq_id: number;
  supplier_id: number;
  version_no: number;
  supplier_code_snapshot: string;
  supplier_name_snapshot: string;
  currency: string;
  exchange_rate: number | string;
  valid_from?: string;
  valid_until: string;
  payment_terms?: string;
  status: 'SUBMITTED' | 'SUPERSEDED' | 'WITHDRAWN';
  submitted_at?: string;
  remark?: string;
  lines: SupplierQuotationLine[];
}

export interface RfqPoConversion {
  id: number;
  award_id: number;
  purchase_order_id: number;
  purchase_order_no: string;
  purchase_order_line_id: number;
  converted_quantity: number | string;
  unit_price_snapshot: number | string;
  currency_snapshot: string;
  converted_at?: string;
}

export interface RfqAward {
  id: number;
  award_no: string;
  rfq_id: number;
  rfq_line_id: number;
  quotation_id: number;
  quotation_line_id: number;
  supplier_id: number;
  supplier_code_snapshot: string;
  supplier_name_snapshot: string;
  material_id: number;
  awarded_quantity: number | string;
  converted_quantity: number | string;
  currency_snapshot: string;
  exchange_rate_snapshot: number | string;
  unit_conversion_factor_snapshot: number | string;
  unit_price_snapshot: number | string;
  tax_rate_snapshot: number | string;
  normalized_unit_price_snapshot: number | string;
  lead_time_days_snapshot: number;
  sqm_score_snapshot?: number | string;
  otif_rate_snapshot?: number | string;
  avl_status_snapshot: string;
  selection_reason: string;
  status: 'AWARDED' | 'CANCELLED' | 'CONVERTED' | 'PARTIALLY_CONVERTED';
  awarded_at?: string;
  last_po_id?: number;
  last_po_no?: string;
  conversions: RfqPoConversion[];
}

export interface RfqDetail {
  id: number;
  rfq_no: string;
  title: string;
  base_currency: string;
  status: 'AWARDED' | 'CANCELLED' | 'CLOSED' | 'CONVERTED' | 'DRAFT' | 'EVALUATING' | 'OPEN';
  source_type: 'MANUAL' | 'MRP_SUGGESTION' | 'PURCHASE_REQUEST';
  source_ref_no?: string;
  deadline_at?: string;
  remark?: string;
  created_time: string;
  lines: RfqLine[];
  quotations: SupplierQuotation[];
  awards: RfqAward[];
}

export interface RfqComparisonOffer {
  quotation_id: number;
  quotation_line_id: number;
  quote_no: string;
  version_no: number;
  supplier_id: number;
  supplier_code: string;
  supplier_name: string;
  currency: string;
  exchange_rate: number | string;
  quote_unit_code: string;
  unit_conversion_factor: number | string;
  unit_price: number | string;
  tax_rate: number | string;
  normalized_unit_price: number | string;
  normalized_excl_tax_price: number | string;
  moq?: number | string;
  lead_time_days: number;
  valid_until: string;
  is_expired: boolean;
  sqm_score?: number | string;
  sqm_grade?: string;
  otif_rate?: number | string;
  avl_status: string;
  purchasable: boolean;
  eligible_for_award: boolean;
  ineligible_reasons: string[];
  rank?: number;
}

export interface RfqLineComparison {
  rfq_line_id: number;
  line_no: number;
  material_id: number;
  material_code: string;
  material_name: string;
  unit_code: string;
  requested_quantity: number | string;
  awarded_quantity: number | string;
  converted_quantity: number | string;
  offers: RfqComparisonOffer[];
}

export interface RfqComparisonMatrix {
  rfq_id: number;
  rfq_no: string;
  title: string;
  base_currency: string;
  status: string;
  lines: RfqLineComparison[];
}

export const getRfqsApi = (params?: { status?: string }) =>
  requestClient.get<RfqDetail[]>(base, { params });

export const getRfqApi = (rfqId: number) => requestClient.get<RfqDetail>(`${base}/${rfqId}`);

export const getRfqComparisonApi = (rfqId: number) =>
  requestClient.get<RfqComparisonMatrix>(`${base}/${rfqId}/comparison`);

export const createRfqApi = (data: Record<string, unknown>) =>
  requestClient.post<RfqDetail>(base, data);

export const publishRfqApi = (rfqId: number) =>
  requestClient.post<RfqDetail>(`${base}/${rfqId}/publish`);

export const closeRfqApi = (rfqId: number) =>
  requestClient.post<RfqDetail>(`${base}/${rfqId}/close`);

export const cancelRfqApi = (rfqId: number) =>
  requestClient.post<RfqDetail>(`${base}/${rfqId}/cancel`);

export const submitQuotationApi = (rfqId: number, data: Record<string, unknown>) =>
  requestClient.post<SupplierQuotation>(`${base}/${rfqId}/quotations`, data);

export const awardRfqQuoteApi = (rfqId: number, data: Record<string, unknown>) =>
  requestClient.post<RfqAward>(`${base}/${rfqId}/awards`, data);

export const convertAwardToPoApi = (awardId: number, data: Record<string, unknown>) =>
  requestClient.post<RfqAward>(`${base}/awards/${awardId}/convert-po`, data);
