import { requestClient } from '#/api/request';

const base = '/api/v1/erp/sales';
export interface HuPickLine {
  id: number; hu_id: number; hu_code: string; quantity: string | number;
  warehouse_id: number; location_id: number; lot_id: number | null;
  verified_at: string | null; shipment_line_id: number | null;
  pallet_id: number | null; pallet_code: string | null;
}
export interface HuPick {
  id: number; pick_no: string; sales_order_id: number; sales_order_line_id: number;
  status: 'OPEN' | 'CANCELLED' | 'POSTED'; shipment_id: number | null;
  cancel_reason: string | null; created_time: string; lines: HuPickLine[];
  source_codes: string[] | null;
}
export interface CreatePick {
  sales_order_id: number; sales_order_line_id: number; hu_codes: string[]; idempotency_key: string;
}
export interface PickPage { items: HuPick[]; total: number; page: number; size: number }
export interface HuPolicy { material_id: number; required: boolean }
export interface TraceItem {
  hu_code: string; pallet_code: string | null;
  pick_id: number; pick_no: string; pick_status: string; sales_order_no: string; customer_name: string;
  quantity: string | number; verified_at: string | null; shipment_no: string | null;
  shipment_status: string | null; delivered_at: string | null;
}
export interface HuTrace { hu_code: string; hu_status: string; items: TraceItem[] }
export const getHuPolicy = (id: number) => requestClient.get<HuPolicy>(`${base}/hu-shipping/policies/${id}`);
export const saveHuPolicy = (id: number, required: boolean) => requestClient.put<HuPolicy>(`${base}/hu-shipping/policies/${id}`, { required });
export const getHuPicks = (page: number, size: number) => requestClient.get<PickPage>(`${base}/hu-picks`, { params: { page, size } });
export const getHuPick = (id: number) => requestClient.get<HuPick>(`${base}/hu-picks/${id}`);
export const createHuPick = (data: CreatePick) => requestClient.post<HuPick>(`${base}/hu-picks`, data);
export const scanHuPick = (id: number, hu_code: string) => requestClient.post<HuPick>(`${base}/hu-picks/${id}/scan`, { hu_code });
export const cancelHuPick = (id: number, reason: string) => requestClient.post<HuPick>(`${base}/hu-picks/${id}/cancel`, { reason });
export const postHuPick = (id: number, idempotency_key: string) => requestClient.post<HuPick>(`${base}/hu-picks/${id}/post`, { idempotency_key });
export const traceHu = (code: string) => requestClient.get<HuTrace>(`${base}/hu-shipping/by-code/${encodeURIComponent(code)}`);
