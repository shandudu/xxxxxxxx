from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.purchasing.schema.subcontract import (
    CreateSubcontractOrder,
    SubcontractIssueInput,
    SubcontractOrderDetail,
    SubcontractReceiveInput,
    SubcontractReturnInput,
    SubcontractScrapInput,
    VendorHeldStockRow,
)
from backend.plugin.purchasing.service.subcontract_service import subcontract_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'erp:subcontract:{action}')), DependsRBAC]


@router.get('/orders', dependencies=_perm('view'))
async def list_orders(
    db: CurrentSession,
    supplier_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[SubcontractOrderDetail]]:
    return response_base.success(data=await service.list_orders(db, supplier_id, status))


@router.get('/orders/{order_id}', dependencies=_perm('view'))
async def get_order(
    db: CurrentSession, order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.get_order(db, order_id))


@router.get('/vendor-stock', dependencies=_perm('view'))
async def list_vendor_stock(
    db: CurrentSession, supplier_id: Annotated[int | None, Query(ge=1)] = None
) -> ResponseSchemaModel[list[VendorHeldStockRow]]:
    return response_base.success(data=await service.list_vendor_stock(db, supplier_id))


@router.post('/orders', dependencies=_perm('create'))
async def create_order(
    db: CurrentSessionTransaction, obj: CreateSubcontractOrder
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.create_order(db, obj))


@router.post('/orders/{order_id}/confirm', dependencies=_perm('confirm'))
async def confirm_order(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.confirm_order(db, order_id))


@router.post('/orders/{order_id}/cancel', dependencies=_perm('confirm'))
async def cancel_order(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.cancel_order(db, order_id))


@router.post('/orders/{order_id}/issue', dependencies=_perm('issue'))
async def issue_material(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)], obj: SubcontractIssueInput
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.issue_material(db, order_id, obj))


@router.post('/orders/{order_id}/receive', dependencies=_perm('receive'))
async def receive_goods(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)], obj: SubcontractReceiveInput
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.receive_goods(db, order_id, obj))


@router.post('/orders/{order_id}/return-material', dependencies=_perm('issue'))
async def return_material(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)], obj: SubcontractReturnInput
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.return_material(db, order_id, obj))


@router.post('/orders/{order_id}/record-scrap', dependencies=_perm('settle'))
async def record_scrap(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)], obj: SubcontractScrapInput
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.record_scrap(db, order_id, obj))


@router.post('/orders/{order_id}/close', dependencies=_perm('settle'))
async def close_order(
    db: CurrentSessionTransaction, order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubcontractOrderDetail]:
    return response_base.success(data=await service.close_order(db, order_id))
