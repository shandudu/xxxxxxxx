import { requestClient } from '#/api/request';

const base = '/api/v1/mes/feeding';

export type FeederSlotStatus = 'ACTIVE' | 'DISABLED';
export type FeedingShortagePolicy = 'BACKLOG' | 'STRICT';
export type FeedingSourceMode = 'ISSUE_LINE' | 'LINE_SIDE_STOCK';
export type StationFeedingStatus = 'ACTIVE' | 'DEPLETED' | 'QUEUED' | 'UNLOADED';
export type SpliceResidualAction = 'SCRAP' | 'UNLOAD' | 'ZERO';

export interface FeederSlot {
  id: number;
  workstation_id: number;
  slot_code: string;
  slot_name: string;
  equipment_id: number | null;
  allowed_material_id: number | null;
  allow_multiple_lots: boolean;
  shortage_policy: FeedingShortagePolicy;
  low_stock_threshold: number | string;
  status: FeederSlotStatus;
  remark: string | null;
  workstation_code: string;
  workstation_name: string;
  allowed_material_code: string | null;
  allowed_material_name: string | null;
  active_remaining_total: number | string;
  queued_count: number;
}

export interface FeedingPrecheckResult {
  passed: boolean;
  error_code: string | null;
  message: string;
  available_source_quantity: number | string;
  is_substitute: boolean;
  conversion_ratio: number | string;
  resolved_lot_id: number | null;
  resolved_substitute_approval_id: number | null;
  will_queue: boolean;
}

export interface StationFeeding {
  id: number;
  feeding_no: string;
  workstation_id: number;
  feeder_slot_id: number;
  work_order_id: number;
  work_order_operation_id: number;
  requirement_id: number;
  material_id: number;
  source_mode: FeedingSourceMode;
  loaded_quantity: number | string;
  consumed_quantity: number | string;
  unloaded_quantity: number | string;
  remaining_quantity: number | string;
  fifo_seq: number;
  status: StationFeedingStatus;
  loaded_at: string;
  issue_line_id: number | null;
  line_side_location_id: number | null;
  lot_id: number | null;
  substitute_approval_id: number | null;
  carrier_barcode: string | null;
  loaded_by: number | null;
  depleted_at: string | null;
  unloaded_at: string | null;
  remark: string | null;
  slot_code: string;
  slot_name: string;
  work_order_no: string;
  operation_code: string;
  material_code: string;
  material_name: string;
  lot_no: string | null;
  estimated_producible_qty: number | string | null;
  is_low_stock: boolean;
}

export interface FeedingTransaction {
  id: number;
  tx_no: string;
  feeding_id: number;
  tx_type: string;
  quantity_delta: number | string;
  before_remaining: number | string;
  after_remaining: number | string;
  idempotency_key: string;
  occurred_at: string;
  execution_id: number | null;
  consumption_id: number | null;
  stock_transaction_id: number | null;
  related_feeding_id: number | null;
  reason_code: string | null;
  operator_id: number | null;
  remark: string | null;
  feeding_no: string;
  material_code: string;
  lot_no: string | null;
}

export interface WorkstationSlotBoardItem {
  slot: FeederSlot;
  active_feeding: StationFeeding | null;
  queued_feedings: StationFeeding[];
  total_remaining: number | string;
  estimated_producible_qty: number | string | null;
  is_low_stock: boolean;
}

export interface WorkstationFeedingBoard {
  workstation_id: number;
  workstation_code: string;
  workstation_name: string;
  slots: WorkstationSlotBoardItem[];
}

export interface TransferFeedingResult {
  source_feeding: StationFeeding;
  target_feeding: StationFeeding;
  return_no: string | null;
  issue_no: string | null;
}

export const getFeederSlotsApi = (workstationId?: number) =>
  requestClient.get<FeederSlot[]>(`${base}/slots`, {
    params: workstationId ? { workstation_id: workstationId } : {},
  });

export const createFeederSlotApi = (data: Record<string, any>) =>
  requestClient.post<FeederSlot>(`${base}/slots`, data);

export const updateFeederSlotApi = (slotId: number, data: Record<string, any>) =>
  requestClient.put<FeederSlot>(`${base}/slots/${slotId}`, data);

export const precheckFeedingApi = (data: Record<string, any>) =>
  requestClient.post<FeedingPrecheckResult>(`${base}/precheck`, data);

export const loadFeedingApi = (data: Record<string, any>) =>
  requestClient.post<StationFeeding>(`${base}/load`, data);

export const spliceFeedingApi = (feedingId: number, data: Record<string, any>) =>
  requestClient.post<StationFeeding>(`${base}/${feedingId}/splice`, data);

export const unloadFeedingApi = (feedingId: number, data: Record<string, any>) =>
  requestClient.post<StationFeeding>(`${base}/${feedingId}/unload`, data);

export const adjustFeedingApi = (feedingId: number, data: Record<string, any>) =>
  requestClient.post<StationFeeding>(`${base}/${feedingId}/adjust`, data);

export const transferFeedingApi = (feedingId: number, data: Record<string, any>) =>
  requestClient.post<TransferFeedingResult>(`${base}/${feedingId}/transfer`, data);

export const getStationFeedingsApi = (params: Record<string, any> = {}) =>
  requestClient.get<StationFeeding[]>(`${base}/feedings`, { params });

export const getWorkstationFeedingBoardApi = (workstationId: number) =>
  requestClient.get<WorkstationFeedingBoard>(`${base}/workstations/${workstationId}/board`);

export const getFeedingTransactionsApi = (params: Record<string, any> = {}) =>
  requestClient.get<FeedingTransaction[]>(`${base}/transactions`, { params });
