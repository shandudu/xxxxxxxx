import { requestClient } from '#/api/request';

const base = '/api/v1/erp/sales/pallets';
export interface PalletHeader {
  id: number; hu_code: string; task_id: number; quantity: string | number;
  status: string; version: number; created_time: string;
}
export interface PalletMember { id: number; hu_code: string; quantity: string | number; status: string; version: number }
export interface PalletOperation {
  id: number; operation: string; reason: string | null; operated_by: number | null;
  created_time: string; members: { id: number; hu_code: string; quantity: string; version: number }[];
}
export interface Pallet extends PalletHeader { members: PalletMember[]; history: PalletOperation[] }
export interface PalletPage { items: PalletHeader[]; total: number; page: number; size: number }
export interface GroupPallet { hu_codes: string[]; pallet_code?: string; idempotency_key: string }
export interface UngroupPallet { expected_version: number; reason: string; idempotency_key: string }
export const listPallets = (page: number, size: number) => requestClient.get<PalletPage>(base, { params: { page, size } });
export const getPallet = (code: string) => requestClient.get<Pallet>(`${base}/by-code/${encodeURIComponent(code)}`);
export const groupPallet = (payload: GroupPallet) => requestClient.post<Pallet>(`${base}/group`, payload);
export const ungroupPallet = (id: number, payload: UngroupPallet) => requestClient.post<Pallet>(`${base}/${id}/ungroup`, payload);
