from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.production.schema.engineering import (
    ConfirmEcoImpact, CreateEco, EcoActionInput, EcoDetail, EcoImpactDetail, EcoImpactPage,
    EcoPage, EcoPolicy, EcoPolicyInput, EcoPreviewPage, EcoStatus,
)
from backend.plugin.production.service.engineering_service import engineering_service as service

router = APIRouter()


def permission(name):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:eco:{name}')), DependsRBAC]


@router.get('/policies/{material_id}', dependencies=permission('view'))
async def policy(db: CurrentSession, material_id: Annotated[int, Path(ge=1)]) -> ResponseSchemaModel[EcoPolicy]:
    return response_base.success(data=await service.policy(db, material_id))


@router.put('/policies/{material_id}', dependencies=permission('policy'))
async def set_policy(db: CurrentSessionTransaction, material_id: Annotated[int, Path(ge=1)], obj: EcoPolicyInput) -> ResponseSchemaModel[EcoPolicy]:
    return response_base.success(data=await service.set_policy(db, material_id, obj))


@router.get('/changes', dependencies=permission('view'))
async def changes(db: CurrentSession, page: Annotated[int, Query(ge=1)] = 1,
                  size: Annotated[int, Query(ge=1, le=100)] = 20,
                  status: EcoStatus | None = None, material_id: Annotated[int | None, Query(ge=1)] = None) -> ResponseSchemaModel[EcoPage]:
    return response_base.success(data=await service.list(db, page, size, status, material_id))


@router.post('/changes', dependencies=permission('create'))
async def create(db: CurrentSessionTransaction, obj: CreateEco) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.create(db, obj))


@router.get('/changes/{change_id}', dependencies=permission('view'))
async def get(db: CurrentSession, change_id: Annotated[int, Path(ge=1)]) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.get(db, change_id))


@router.post('/changes/{change_id}/submit', dependencies=permission('submit'))
async def submit(db: CurrentSessionTransaction, change_id: Annotated[int, Path(ge=1)], obj: EcoActionInput) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.action(db, change_id, 'submit', obj))


@router.post('/changes/{change_id}/approve', dependencies=permission('approve'))
async def approve(db: CurrentSessionTransaction, change_id: Annotated[int, Path(ge=1)], obj: EcoActionInput) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.action(db, change_id, 'approve', obj))


@router.post('/changes/{change_id}/reject', dependencies=permission('approve'))
async def reject(db: CurrentSessionTransaction, change_id: Annotated[int, Path(ge=1)], obj: EcoActionInput) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.action(db, change_id, 'reject', obj))


@router.post('/changes/{change_id}/cancel', dependencies=permission('submit'))
async def cancel(db: CurrentSessionTransaction, change_id: Annotated[int, Path(ge=1)], obj: EcoActionInput) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.action(db, change_id, 'cancel', obj))


@router.post('/changes/{change_id}/apply', dependencies=permission('apply'))
async def apply(db: CurrentSessionTransaction, change_id: Annotated[int, Path(ge=1)], obj: EcoActionInput) -> ResponseSchemaModel[EcoDetail]:
    return response_base.success(data=await service.action(db, change_id, 'apply', obj))


@router.get('/changes/{change_id}/impacts', dependencies=permission('view'))
async def impacts(db: CurrentSession, change_id: Annotated[int, Path(ge=1)], page: Annotated[int, Query(ge=1)] = 1,
                  size: Annotated[int, Query(ge=1, le=100)] = 20) -> ResponseSchemaModel[EcoImpactPage]:
    return response_base.success(data=await service.impacts(db, change_id, page, size))


@router.get('/changes/{change_id}/impact-preview', dependencies=permission('view'))
async def preview(db: CurrentSession, change_id: Annotated[int, Path(ge=1)], page: Annotated[int, Query(ge=1)] = 1,
                  size: Annotated[int, Query(ge=1, le=100)] = 20) -> ResponseSchemaModel[EcoPreviewPage]:
    return response_base.success(data=await service.preview(db, change_id, page, size))


@router.post('/changes/{change_id}/impacts/{impact_id}/confirm', dependencies=permission('impact'))
async def confirm(db: CurrentSessionTransaction, change_id: Annotated[int, Path(ge=1)], impact_id: Annotated[int, Path(ge=1)],
                  obj: ConfirmEcoImpact) -> ResponseSchemaModel[EcoImpactDetail]:
    return response_base.success(data=await service.confirm(db, change_id, impact_id, obj))
