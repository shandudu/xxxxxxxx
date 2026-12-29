from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.production.schema.serial_wip import (
    BindKeypartInput,
    PassWipStationInput,
    RegisterWipSerialsInput,
    ReworkReturnInput,
    SerialGenealogyDetail,
    UnbindKeypartInput,
    WipKeypartBindingDetail,
    WipSerialUnitDetail,
)
from backend.plugin.production.service.serial_wip_service import serial_wip_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:serial_wip:{action}')), DependsRBAC]


@router.get('/units', dependencies=_perm('view'))
async def list_units(
    db: CurrentSession,
    work_order_id: Annotated[int | None, Query(ge=1)] = None,
    wip_status: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[WipSerialUnitDetail]]:
    return response_base.success(data=await service.list_units(db, work_order_id=work_order_id, wip_status=wip_status))


@router.post('/register', dependencies=_perm('register'))
async def register_serials(
    db: CurrentSessionTransaction, obj: RegisterWipSerialsInput
) -> ResponseSchemaModel[list[WipSerialUnitDetail]]:
    return response_base.success(data=await service.register_serials(db, obj))


@router.post('/pass', dependencies=_perm('pass'))
async def pass_station(
    db: CurrentSessionTransaction, obj: PassWipStationInput
) -> ResponseSchemaModel[WipSerialUnitDetail]:
    return response_base.success(data=await service.pass_station(db, obj))


@router.post('/keyparts/bind', dependencies=_perm('bind'))
async def bind_keypart(
    db: CurrentSessionTransaction, obj: BindKeypartInput
) -> ResponseSchemaModel[WipKeypartBindingDetail]:
    return response_base.success(data=await service.bind_keypart(db, obj))


@router.post('/keyparts/{binding_id}/unbind', dependencies=_perm('rework'))
async def unbind_keypart(
    db: CurrentSessionTransaction,
    binding_id: Annotated[int, Path(ge=1)],
    obj: UnbindKeypartInput,
) -> ResponseSchemaModel[WipKeypartBindingDetail]:
    return response_base.success(data=await service.unbind_keypart(db, binding_id, obj))


@router.post('/rework-return', dependencies=_perm('rework'))
async def rework_return(
    db: CurrentSessionTransaction, obj: ReworkReturnInput
) -> ResponseSchemaModel[WipSerialUnitDetail]:
    return response_base.success(data=await service.rework_return(db, obj))


@router.get('/genealogy/{serial_no}', dependencies=_perm('view'))
async def get_genealogy(
    db: CurrentSession,
    serial_no: Annotated[str, Path(min_length=1, max_length=120)],
) -> ResponseSchemaModel[SerialGenealogyDetail]:
    return response_base.success(data=await service.get_genealogy(db, serial_no))
