from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.equipment.schema.iot import (
    ConfirmOeeReconciliationInput,
    CreateIotEndpointInput,
    CreateOeeReconciliationInput,
    IngestIotEventInput,
    IotEndpointDetail,
    IotOeeReconciliationDetail,
    IotRawEventDetail,
)
from backend.plugin.equipment.service.iot_service import iot_device_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:iot:{action}')), DependsRBAC]


@router.get('/endpoints', dependencies=_perm('view'))
async def list_endpoints(
    db: CurrentSession, equipment_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[IotEndpointDetail]]:
    return response_base.success(data=await service.list_endpoints(db, equipment_id))


@router.post('/endpoints', dependencies=_perm('endpoint'))
async def create_endpoint(
    db: CurrentSessionTransaction, obj: CreateIotEndpointInput
) -> ResponseSchemaModel[IotEndpointDetail]:
    return response_base.success(data=await service.create_endpoint(db, obj))


@router.get('/events', dependencies=_perm('view'))
async def list_events(
    db: CurrentSession,
    endpoint_id: Annotated[int | None, Query(ge=1)] = None,
    work_order_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[list[IotRawEventDetail]]:
    return response_base.success(data=await service.list_events(db, endpoint_id, work_order_id))


@router.post('/events/ingest', dependencies=_perm('ingest'))
async def ingest_event(
    db: CurrentSessionTransaction, obj: IngestIotEventInput
) -> ResponseSchemaModel[IotRawEventDetail]:
    return response_base.success(data=await service.ingest_event(db, obj))


@router.post('/events/{event_id}/replay', dependencies=_perm('replay'))
async def replay_event(
    db: CurrentSessionTransaction, event_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[IotRawEventDetail]:
    return response_base.success(data=await service.replay_event(db, event_id))


@router.get('/reconciliations', dependencies=_perm('view'))
async def list_reconciliations(
    db: CurrentSession,
) -> ResponseSchemaModel[list[IotOeeReconciliationDetail]]:
    return response_base.success(data=await service.list_reconciliations(db))


@router.post('/reconciliations', dependencies=_perm('reconcile'))
async def create_oee_reconciliation(
    db: CurrentSessionTransaction, obj: CreateOeeReconciliationInput
) -> ResponseSchemaModel[IotOeeReconciliationDetail]:
    return response_base.success(data=await service.create_oee_reconciliation(db, obj))


@router.post('/reconciliations/{rec_id}/confirm', dependencies=_perm('reconcile'))
async def confirm_oee_reconciliation(
    db: CurrentSessionTransaction,
    rec_id: Annotated[int, Path(ge=1)],
    obj: ConfirmOeeReconciliationInput,
) -> ResponseSchemaModel[IotOeeReconciliationDetail]:
    return response_base.success(data=await service.confirm_oee_reconciliation(db, rec_id, obj))
