import { requestClient } from '#/api/request';

const base = '/api/v1/erp/subcontract';

export interface SubcontractReq {
  id: number;
  subcontract_order_id: number;
  line_no: number;
  material_id: number;
  unit_id: number;
  material_code_snapshot: string;
  material_name_snapshot: string;
  required_quantity: number | string;
  issued_quantity: number | string;
  consumed_quantity: number | string;
  returned_quantity: number | string;
  scrap_quantity: number | string;
  vendor_held_quantity: number | string;
}

export interface SubcontractOrder {
  id: number;
  order_no: string;
  supplier_id: number;
  supplier_code_snapshot: string;
  supplier_name_snapshot: string;
  product_material_id: number;
  product_code_snapshot: string;
  product_name_snapshot: string;
  process_name: string;
  planned_quantity: number | string;
  received_quantity: number | string;
  scrap_output_quantity: number | string;
  processing_unit_fee: number | string;
  total_processing_fee: number | string;
  currency: string;
  status: 'CANCELLED' | 'COMPLETED' | 'CONFIRMED' | 'DRAFT' | 'IN_PROGRESS';
  created_time: string;
  requirements: SubcontractReq[];
}

export interface VendorHeldStockRow {
  subcontract_order_id: number;
  order_no: string;
  supplier_id: number;
  supplier_code: string;
  supplier_name: string;
  material_code: string;
  material_name: string;
  issued_quantity: number | string;
  consumed_quantity: number | string;
  returned_quantity: number | string;
  scrap_quantity: number | string;
  vendor_held_quantity: number | string;
}

export const getSubcontractOrdersApi = (params?: { status?: string; supplier_id?: number }) =>
  requestClient.get<SubcontractOrder[]>(`${base}/orders`, { params });

export const getSubcontractOrderApi = (orderId: number) =>
  requestClient.get<SubcontractOrder>(`${base}/orders/${orderId}`);

export const getVendorStockApi = (supplier_id?: number) =>
  requestClient.get<VendorHeldStockRow[]>(`${base}/vendor-stock`, { params: { supplier_id } });

export const createSubcontractOrderApi = (data: Record<string, unknown>) =>
  requestClient.post<SubcontractOrder>(`${base}/orders`, data);

export const confirmSubcontractOrderApi = (orderId: number) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/confirm`);

export const cancelSubcontractOrderApi = (orderId: number) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/cancel`);

export const issueSubcontractMaterialApi = (orderId: number, data: Record<string, unknown>) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/issue`, data);

export const receiveSubcontractGoodsApi = (orderId: number, data: Record<string, unknown>) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/receive`, data);

export const returnSubcontractMaterialApi = (orderId: number, data: Record<string, unknown>) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/return-material`, data);

export const recordSubcontractScrapApi = (orderId: number, data: Record<string, unknown>) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/record-scrap`, data);

export const closeSubcontractOrderApi = (orderId: number) =>
  requestClient.post<SubcontractOrder>(`${base}/orders/${orderId}/close`);
