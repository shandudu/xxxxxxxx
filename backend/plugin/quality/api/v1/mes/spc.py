from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.quality.schema.spc import (
    CreateSpcControlPlanInput,
    RecordSpcSubgroupInput,
    ResolveSpcAlertInput,
    SpcAlertDetail,
    SpcAnalysisReport,
    SpcControlPlanDetail,
    SpcSubgroupDetail,
)
from backend.plugin.quality.service.spc_service import spc_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:spc:{action}')), DependsRBAC]


@router.get('/plans', dependencies=_perm('view'))
async def list_plans(
    db: CurrentSession,
    material_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[list[SpcControlPlanDetail]]:
    return response_base.success(data=await service.list_plans(db, material_id))


@router.post('/plans', dependencies=_perm('plan'))
async def create_plan(
    db: CurrentSessionTransaction, obj: CreateSpcControlPlanInput
) -> ResponseSchemaModel[SpcControlPlanDetail]:
    return response_base.success(data=await service.create_plan(db, obj))


@router.post('/plans/{plan_id}/subgroups', dependencies=_perm('sample'))
async def record_subgroup(
    db: CurrentSessionTransaction,
    plan_id: Annotated[int, Path(ge=1)],
    obj: RecordSpcSubgroupInput,
) -> ResponseSchemaModel[SpcSubgroupDetail]:
    return response_base.success(data=await service.record_subgroup(db, plan_id, obj))


@router.post('/plans/{plan_id}/lock-limits', dependencies=_perm('calculate'))
async def lock_control_limits(
    db: CurrentSessionTransaction, plan_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SpcControlPlanDetail]:
    return response_base.success(data=await service.lock_control_limits(db, plan_id))


@router.get('/plans/{plan_id}/analysis', dependencies=_perm('view'))
async def analyze_plan(
    db: CurrentSession, plan_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SpcAnalysisReport]:
    return response_base.success(data=await service.analyze_plan(db, plan_id))


@router.get('/alerts', dependencies=_perm('view'))
async def list_alerts(
    db: CurrentSession, status: Annotated[str | None, Query(max_length=20)] = None
) -> ResponseSchemaModel[list[SpcAlertDetail]]:
    return response_base.success(data=await service.list_alerts(db, status))


@router.post('/alerts/{alert_id}/resolve', dependencies=_perm('alert'))
async def resolve_alert(
    db: CurrentSessionTransaction,
    alert_id: Annotated[int, Path(ge=1)],
    obj: ResolveSpcAlertInput,
) -> ResponseSchemaModel[SpcAlertDetail]:
    return response_base.success(data=await service.resolve_alert(db, alert_id, obj))
