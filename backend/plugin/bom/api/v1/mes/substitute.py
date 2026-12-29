from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.bom.schema.substitute import (
    ApproveSubstituteRuleInput,
    CreateSubstituteRuleInput,
    FreezeWorkOrderSubstituteInput,
    MrpReliefLineDetail,
    MrpReliefSummary,
    SimulateMrpReliefInput,
    SubstituteRuleDetail,
    WorkOrderSubstituteApprovalDetail,
    WorkOrderSubstituteTraceReport,
)
from backend.plugin.bom.service.substitute_service import substitute_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:substitute:{action}')), DependsRBAC]


@router.get('/rules', dependencies=_perm('view'))
async def list_rules(
    db: CurrentSession,
    original_material_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[SubstituteRuleDetail]]:
    return response_base.success(data=await service.list_rules(db, original_material_id, status))


@router.get('/rules/{rule_id}', dependencies=_perm('view'))
async def get_rule(
    db: CurrentSession, rule_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubstituteRuleDetail]:
    return response_base.success(data=await service.get_rule(db, rule_id))


@router.post('/rules', dependencies=_perm('create'))
async def create_rule(
    db: CurrentSessionTransaction, obj: CreateSubstituteRuleInput
) -> ResponseSchemaModel[SubstituteRuleDetail]:
    return response_base.success(data=await service.create_rule(db, obj))


@router.post('/rules/{rule_id}/submit', dependencies=_perm('create'))
async def submit_rule(
    db: CurrentSessionTransaction, rule_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubstituteRuleDetail]:
    return response_base.success(data=await service.submit_rule(db, rule_id))


@router.post('/rules/{rule_id}/approve', dependencies=_perm('approve'))
async def approve_rule(
    db: CurrentSessionTransaction,
    rule_id: Annotated[int, Path(ge=1)],
    obj: ApproveSubstituteRuleInput,
) -> ResponseSchemaModel[SubstituteRuleDetail]:
    return response_base.success(data=await service.approve_rule(db, rule_id, obj))


@router.post('/rules/{rule_id}/disable', dependencies=_perm('approve'))
async def disable_rule(
    db: CurrentSessionTransaction, rule_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[SubstituteRuleDetail]:
    return response_base.success(data=await service.disable_rule(db, rule_id))


@router.post('/mrp-runs/{mrp_run_id}/simulate-relief', dependencies=_perm('mrp'))
async def simulate_mrp_relief(
    db: CurrentSessionTransaction,
    mrp_run_id: Annotated[int, Path(ge=1)],
    obj: SimulateMrpReliefInput | None = None,
) -> ResponseSchemaModel[MrpReliefSummary]:
    return response_base.success(data=await service.simulate_mrp_relief(db, mrp_run_id, obj))


@router.get('/mrp-runs/{mrp_run_id}/relief', dependencies=_perm('view'))
async def list_mrp_relief(
    db: CurrentSession, mrp_run_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[list[MrpReliefLineDetail]]:
    return response_base.success(data=await service.list_mrp_relief(db, mrp_run_id))


@router.get('/work-orders/{work_order_id}/approvals', dependencies=_perm('view'))
async def list_work_order_approvals(
    db: CurrentSession, work_order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[list[WorkOrderSubstituteApprovalDetail]]:
    return response_base.success(data=await service.list_work_order_approvals(db, work_order_id))


@router.post('/work-orders/{work_order_id}/approve', dependencies=_perm('freeze'))
async def freeze_for_work_order(
    db: CurrentSessionTransaction,
    work_order_id: Annotated[int, Path(ge=1)],
    obj: FreezeWorkOrderSubstituteInput,
) -> ResponseSchemaModel[WorkOrderSubstituteApprovalDetail]:
    return response_base.success(data=await service.freeze_for_work_order(db, work_order_id, obj))


@router.get('/work-orders/{work_order_id}/trace', dependencies=_perm('trace'))
async def work_order_substitute_trace(
    db: CurrentSession, work_order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[WorkOrderSubstituteTraceReport]:
    return response_base.success(data=await service.work_order_substitute_trace(db, work_order_id))
