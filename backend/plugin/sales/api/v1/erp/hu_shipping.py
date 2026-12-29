from typing import Annotated
from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.sales.schema.hu_shipping import (
    CancelHuPick, CreateHuPick, HuDeliveryTrace, HuPickDetail, HuPickPage, HuPolicyDetail,
    HuPolicyInput, PostHuPick, ScanHuPick,
)
from backend.plugin.sales.service.hu_shipping_service import hu_shipping_service as service
from backend.plugin.sales.schema.pallet import GroupPallet, UngroupPallet, PalletDetail, PalletPage
from backend.plugin.sales.service.pallet_service import pallet_service

router = APIRouter()
view = [DependsJwtAuth, Depends(RequestPermission('erp:sales:view')), DependsRBAC]
ship = [Depends(RequestPermission('erp:sales:shipment')), DependsRBAC]


@router.get('/pallets', dependencies=view)
async def pallets(db: CurrentSession, page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=100)] = 20) -> ResponseSchemaModel[PalletPage]:
    return response_base.success(data=await pallet_service.list(db, page, size))


@router.get('/pallets/by-code/{code}', dependencies=view)
async def get_pallet(db: CurrentSession, code: Annotated[str, Path(min_length=1, max_length=120)]) -> ResponseSchemaModel[PalletDetail]:
    return response_base.success(data=await pallet_service.get(db, code))


@router.post('/pallets/group', dependencies=ship)
async def group_pallet(db: CurrentSessionTransaction, obj: GroupPallet) -> ResponseSchemaModel[PalletDetail]:
    return response_base.success(data=await pallet_service.group(db, obj))


@router.post('/pallets/{pallet_id}/ungroup', dependencies=ship)
async def ungroup_pallet(db: CurrentSessionTransaction, pallet_id: Annotated[int, Path(ge=1)], obj: UngroupPallet) -> ResponseSchemaModel[PalletDetail]:
    return response_base.success(data=await pallet_service.ungroup(db, pallet_id, obj))


@router.get('/hu-shipping/policies/{material_id}', dependencies=view)
async def policy(db: CurrentSession, material_id: Annotated[int, Path(ge=1)]) -> ResponseSchemaModel[HuPolicyDetail]:
    return response_base.success(data=await service.policy(db, material_id))


@router.put('/hu-shipping/policies/{material_id}', dependencies=[Depends(RequestPermission('erp:sales:confirm')), DependsRBAC])
async def set_policy(db: CurrentSessionTransaction, material_id: Annotated[int, Path(ge=1)], obj: HuPolicyInput) -> ResponseSchemaModel[HuPolicyDetail]:
    return response_base.success(data=await service.set_policy(db, material_id, obj))


@router.get('/hu-picks', dependencies=view)
async def picks(db: CurrentSession, page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=100)] = 20) -> ResponseSchemaModel[HuPickPage]:
    return response_base.success(data=await service.list(db, page, size))


@router.post('/hu-picks', dependencies=ship)
async def create_pick(db: CurrentSessionTransaction, obj: CreateHuPick) -> ResponseSchemaModel[HuPickDetail]:
    return response_base.success(data=await service.create(db, obj))


@router.get('/hu-picks/{pick_id}', dependencies=view)
async def get_pick(db: CurrentSession, pick_id: Annotated[int, Path(ge=1)]) -> ResponseSchemaModel[HuPickDetail]:
    return response_base.success(data=await service.get(db, pick_id))


@router.post('/hu-picks/{pick_id}/scan', dependencies=ship)
async def scan(db: CurrentSessionTransaction, pick_id: Annotated[int, Path(ge=1)], obj: ScanHuPick) -> ResponseSchemaModel[HuPickDetail]:
    return response_base.success(data=await service.scan(db, pick_id, obj))


@router.post('/hu-picks/{pick_id}/cancel', dependencies=ship)
async def cancel(db: CurrentSessionTransaction, pick_id: Annotated[int, Path(ge=1)], obj: CancelHuPick) -> ResponseSchemaModel[HuPickDetail]:
    return response_base.success(data=await service.cancel(db, pick_id, obj))


@router.post('/hu-picks/{pick_id}/post', dependencies=ship)
async def post(db: CurrentSessionTransaction, pick_id: Annotated[int, Path(ge=1)], obj: PostHuPick) -> ResponseSchemaModel[HuPickDetail]:
    return response_base.success(data=await service.post(db, pick_id, obj))


@router.get('/hu-shipping/by-code/{hu_code}', dependencies=view)
async def trace(db: CurrentSession, hu_code: Annotated[str, Path(min_length=1, max_length=120)]) -> ResponseSchemaModel[HuDeliveryTrace]:
    return response_base.success(data=await service.trace(db, hu_code))
