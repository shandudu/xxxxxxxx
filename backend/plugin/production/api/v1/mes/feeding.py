from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.production.schema.feeding import (
    AdjustFeedingInput,
    CreateFeederSlotInput,
    FeederSlotDetail,
    FeedingPrecheckInput,
    FeedingPrecheckResult,
    FeedingTransactionDetail,
    LoadFeedingInput,
    OverrideFeedingShortageInput,
    SpliceFeedingInput,
    StationFeedingDetail,
    TransferFeedingInput,
    TransferFeedingResult,
    UnloadFeedingInput,
    UpdateFeederSlotInput,
    WorkstationFeedingBoard,
)
from backend.plugin.production.service.feeding_service import feeding_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:feeding:{action}')), DependsRBAC]


@router.get('/slots', dependencies=_perm('view'))
async def list_slots(
    db: CurrentSession,
    workstation_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[list[FeederSlotDetail]]:
    return response_base.success(data=await service.list_slots(db, workstation_id=workstation_id))


@router.post('/slots', dependencies=_perm('slot'))
async def create_slot(
    db: CurrentSessionTransaction, obj: CreateFeederSlotInput
) -> ResponseSchemaModel[FeederSlotDetail]:
    return response_base.success(data=await service.create_slot(db, obj))


@router.put('/slots/{slot_id}', dependencies=_perm('slot'))
async def update_slot(
    db: CurrentSessionTransaction,
    slot_id: Annotated[int, Path(ge=1)],
    obj: UpdateFeederSlotInput,
) -> ResponseSchemaModel[FeederSlotDetail]:
    return response_base.success(data=await service.update_slot(db, slot_id, obj))


@router.post('/precheck', dependencies=_perm('load'))
async def precheck_feeding(
    db: CurrentSession, obj: FeedingPrecheckInput
) -> ResponseSchemaModel[FeedingPrecheckResult]:
    return response_base.success(data=await service.precheck(db, obj))


@router.post('/load', dependencies=_perm('load'))
async def load_feeding(
    db: CurrentSessionTransaction, obj: LoadFeedingInput
) -> ResponseSchemaModel[StationFeedingDetail]:
    return response_base.success(data=await service.load(db, obj))


@router.post('/{feeding_id}/splice', dependencies=_perm('load'))
async def splice_feeding(
    db: CurrentSessionTransaction,
    feeding_id: Annotated[int, Path(ge=1)],
    obj: SpliceFeedingInput,
) -> ResponseSchemaModel[StationFeedingDetail]:
    return response_base.success(data=await service.splice(db, feeding_id, obj))


@router.post('/{feeding_id}/unload', dependencies=_perm('unload'))
async def unload_feeding(
    db: CurrentSessionTransaction,
    feeding_id: Annotated[int, Path(ge=1)],
    obj: UnloadFeedingInput,
) -> ResponseSchemaModel[StationFeedingDetail]:
    return response_base.success(data=await service.unload(db, feeding_id, obj))


@router.post('/{feeding_id}/adjust', dependencies=_perm('adjust'))
async def adjust_feeding(
    db: CurrentSessionTransaction,
    feeding_id: Annotated[int, Path(ge=1)],
    obj: AdjustFeedingInput,
) -> ResponseSchemaModel[StationFeedingDetail]:
    return response_base.success(data=await service.adjust(db, feeding_id, obj))


@router.post('/{feeding_id}/override-shortage', dependencies=_perm('override'))
async def override_feeding_shortage(
    db: CurrentSessionTransaction,
    feeding_id: Annotated[int, Path(ge=1)],
    obj: OverrideFeedingShortageInput,
) -> ResponseSchemaModel[StationFeedingDetail]:
    return response_base.success(data=await service.override_shortage(db, feeding_id, obj))


@router.post('/{feeding_id}/transfer', dependencies=_perm('unload'))
async def transfer_feeding(
    db: CurrentSessionTransaction,
    feeding_id: Annotated[int, Path(ge=1)],
    obj: TransferFeedingInput,
) -> ResponseSchemaModel[TransferFeedingResult]:
    return response_base.success(data=await service.transfer(db, feeding_id, obj))


@router.get('/feedings', dependencies=_perm('view'))
async def list_feedings(
    db: CurrentSession,
    workstation_id: Annotated[int | None, Query(ge=1)] = None,
    work_order_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> ResponseSchemaModel[list[StationFeedingDetail]]:
    return response_base.success(
        data=await service.list_feedings(db, workstation_id=workstation_id, work_order_id=work_order_id, status=status)
    )


@router.get('/workstations/{workstation_id}/board', dependencies=_perm('view'))
async def workstation_board(
    db: CurrentSession,
    workstation_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[WorkstationFeedingBoard]:
    return response_base.success(data=await service.workstation_board(db, workstation_id))


@router.get('/transactions', dependencies=_perm('view'))
async def list_transactions(
    db: CurrentSession,
    feeding_id: Annotated[int | None, Query(ge=1)] = None,
    work_order_id: Annotated[int | None, Query(ge=1)] = None,
    carrier_barcode: Annotated[str | None, Query(max_length=120)] = None,
    tx_type: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[FeedingTransactionDetail]]:
    return response_base.success(
        data=await service.list_transactions(
            db,
            feeding_id=feeding_id,
            work_order_id=work_order_id,
            carrier_barcode=carrier_barcode,
            tx_type=tx_type,
        )
    )
