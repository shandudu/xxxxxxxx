from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field

from backend.common.schema import SchemaBase
from backend.plugin.production.enums import (
    FeederSlotStatus,
    FeedingShortagePolicy,
    FeedingSourceMode,
    FeedingTxType,
    SpliceResidualAction,
    StationFeedingStatus,
)


class CreateFeederSlotInput(SchemaBase):
    workstation_id: int = Field(ge=1)
    slot_code: str = Field(min_length=1, max_length=80)
    slot_name: str = Field(min_length=1, max_length=150)
    equipment_id: int | None = Field(default=None, ge=1)
    allowed_material_id: int | None = Field(default=None, ge=1)
    allow_multiple_lots: bool = True
    shortage_policy: FeedingShortagePolicy = FeedingShortagePolicy.STRICT
    low_stock_threshold: Decimal = Field(default=Decimal('0'), ge=0, max_digits=18, decimal_places=6)
    remark: str | None = Field(default=None, max_length=2000)


class UpdateFeederSlotInput(SchemaBase):
    slot_name: str | None = Field(default=None, min_length=1, max_length=150)
    equipment_id: int | None = Field(default=None, ge=1)
    allowed_material_id: int | None = Field(default=None, ge=1)
    allow_multiple_lots: bool | None = None
    shortage_policy: FeedingShortagePolicy | None = None
    low_stock_threshold: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    status: FeederSlotStatus | None = None
    remark: str | None = Field(default=None, max_length=2000)


class FeederSlotDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    workstation_id: int
    slot_code: str
    slot_name: str
    equipment_id: int | None
    allowed_material_id: int | None
    allow_multiple_lots: bool
    shortage_policy: FeedingShortagePolicy
    low_stock_threshold: Decimal
    status: FeederSlotStatus
    remark: str | None
    workstation_code: str = ''
    workstation_name: str = ''
    allowed_material_code: str | None = None
    allowed_material_name: str | None = None
    active_remaining_total: Decimal = Decimal('0')
    queued_count: int = 0


class FeedingPrecheckInput(SchemaBase):
    workstation_id: int = Field(ge=1)
    feeder_slot_id: int = Field(ge=1)
    work_order_id: int = Field(ge=1)
    work_order_operation_id: int = Field(ge=1)
    requirement_id: int = Field(ge=1)
    material_id: int = Field(ge=1)
    source_mode: FeedingSourceMode
    loaded_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    issue_line_id: int | None = Field(default=None, ge=1)
    line_side_location_id: int | None = Field(default=None, ge=1)
    lot_id: int | None = Field(default=None, ge=1)
    lot_no: str | None = Field(default=None, max_length=100)
    substitute_approval_id: int | None = Field(default=None, ge=1)
    carrier_barcode: str | None = Field(default=None, max_length=120)


class FeedingPrecheckResult(SchemaBase):
    passed: bool
    error_code: str | None = None
    message: str = ''
    available_source_quantity: Decimal = Decimal('0')
    is_substitute: bool = False
    conversion_ratio: Decimal = Decimal('1')
    resolved_lot_id: int | None = None
    resolved_substitute_approval_id: int | None = None
    will_queue: bool = False


class LoadFeedingInput(FeedingPrecheckInput):
    feeding_no: str | None = Field(default=None, max_length=100)
    idempotency_key: str | None = Field(default=None, max_length=180)
    remark: str | None = Field(default=None, max_length=2000)


class SpliceFeedingInput(SchemaBase):
    residual_action: SpliceResidualAction = SpliceResidualAction.ZERO
    reason_code: str | None = Field(default=None, max_length=60)
    create_return_doc: bool = False
    new_material_id: int = Field(ge=1)
    new_source_mode: FeedingSourceMode
    new_loaded_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    new_issue_line_id: int | None = Field(default=None, ge=1)
    new_line_side_location_id: int | None = Field(default=None, ge=1)
    new_lot_id: int | None = Field(default=None, ge=1)
    new_lot_no: str | None = Field(default=None, max_length=100)
    new_substitute_approval_id: int | None = Field(default=None, ge=1)
    new_carrier_barcode: str | None = Field(default=None, max_length=120)
    idempotency_key: str | None = Field(default=None, max_length=180)
    remark: str | None = Field(default=None, max_length=2000)


class UnloadFeedingInput(SchemaBase):
    unload_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    create_return_doc: bool = False
    reason_code: str | None = Field(default='MANUAL_UNLOAD', max_length=60)
    idempotency_key: str | None = Field(default=None, max_length=180)
    remark: str | None = Field(default=None, max_length=2000)


class AdjustFeedingInput(SchemaBase):
    quantity_delta: Decimal = Field(max_digits=18, decimal_places=6)
    reason_code: str = Field(min_length=3, max_length=60)
    idempotency_key: str | None = Field(default=None, max_length=180)
    remark: str | None = Field(default=None, max_length=2000)


class TransferFeedingInput(SchemaBase):
    target_workstation_id: int = Field(ge=1)
    target_feeder_slot_id: int = Field(ge=1)
    target_work_order_id: int = Field(ge=1)
    target_work_order_operation_id: int = Field(ge=1)
    target_requirement_id: int = Field(ge=1)
    transfer_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    target_substitute_approval_id: int | None = Field(default=None, ge=1)
    source_warehouse_id: int | None = Field(default=None, ge=1)
    source_location_id: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = Field(default=None, max_length=180)
    remark: str | None = Field(default=None, max_length=2000)


class StationFeedingDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    feeding_no: str
    workstation_id: int
    feeder_slot_id: int
    work_order_id: int
    work_order_operation_id: int
    requirement_id: int
    material_id: int
    source_mode: FeedingSourceMode
    loaded_quantity: Decimal
    consumed_quantity: Decimal
    unloaded_quantity: Decimal
    remaining_quantity: Decimal
    fifo_seq: int
    status: StationFeedingStatus
    loaded_at: datetime
    issue_line_id: int | None
    line_side_location_id: int | None
    lot_id: int | None
    substitute_approval_id: int | None
    carrier_barcode: str | None
    loaded_by: int | None
    depleted_at: datetime | None
    unloaded_at: datetime | None
    remark: str | None
    slot_code: str = ''
    slot_name: str = ''
    work_order_no: str = ''
    operation_code: str = ''
    material_code: str = ''
    material_name: str = ''
    lot_no: str | None = None
    estimated_producible_qty: Decimal | None = None
    is_low_stock: bool = False


class FeedingTransactionDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tx_no: str
    feeding_id: int
    tx_type: FeedingTxType
    quantity_delta: Decimal
    before_remaining: Decimal
    after_remaining: Decimal
    idempotency_key: str
    occurred_at: datetime
    execution_id: int | None
    consumption_id: int | None
    stock_transaction_id: int | None
    related_feeding_id: int | None
    reason_code: str | None
    operator_id: int | None
    remark: str | None
    feeding_no: str = ''
    material_code: str = ''
    lot_no: str | None = None


class WorkstationSlotBoardItem(SchemaBase):
    slot: FeederSlotDetail
    active_feeding: StationFeedingDetail | None = None
    queued_feedings: list[StationFeedingDetail] = Field(default_factory=list)
    total_remaining: Decimal = Decimal('0')
    estimated_producible_qty: Decimal | None = None
    is_low_stock: bool = False


class WorkstationFeedingBoard(SchemaBase):
    workstation_id: int
    workstation_code: str
    workstation_name: str
    slots: list[WorkstationSlotBoardItem] = Field(default_factory=list)


class TransferFeedingResult(SchemaBase):
    source_feeding: StationFeedingDetail
    target_feeding: StationFeedingDetail
    return_no: str | None = None
    issue_no: str | None = None


class OverrideFeedingShortageInput(SchemaBase):
    reason_code: str = Field(min_length=3, max_length=60)
    temporary_policy: FeedingShortagePolicy = FeedingShortagePolicy.BACKLOG
    remark: str | None = Field(default=None, max_length=2000)
