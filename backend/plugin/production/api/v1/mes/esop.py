from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.production.schema.esop import (
    ConfirmEsopInput,
    CreateEsopDocument,
    EsopConfirmationDetail,
    EsopDocumentDetail,
    ExecutionGateStatus,
    FaiDecisionInput,
    FaiDetail,
    FaiOverrideInput,
    SubmitFaiInput,
    UpdateEsopDocument,
    WorkOrderOperationEsopDetail,
)
from backend.plugin.production.service.esop_service import esop_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'mes:esop:{action}')), DependsRBAC]


@router.get('/documents', dependencies=_perm('view'))
async def list_documents(
    db: CurrentSession,
    operation_id: Annotated[int | None, Query(ge=1)] = None,
    material_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> ResponseSchemaModel[list[EsopDocumentDetail]]:
    return response_base.success(data=await service.list_documents(db, operation_id, material_id, status))


@router.get('/documents/{doc_id}', dependencies=_perm('view'))
async def get_document(
    db: CurrentSession, doc_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[EsopDocumentDetail]:
    return response_base.success(data=await service.get_document(db, doc_id))


@router.post('/documents', dependencies=_perm('manage'))
async def create_document(
    db: CurrentSessionTransaction, obj: CreateEsopDocument
) -> ResponseSchemaModel[EsopDocumentDetail]:
    return response_base.success(data=await service.create_document(db, obj))


@router.put('/documents/{doc_id}', dependencies=_perm('manage'))
async def update_document(
    db: CurrentSessionTransaction, doc_id: Annotated[int, Path(ge=1)], obj: UpdateEsopDocument
) -> ResponseSchemaModel[EsopDocumentDetail]:
    return response_base.success(data=await service.update_document(db, doc_id, obj))


@router.post('/documents/{doc_id}/publish', dependencies=_perm('manage'))
async def publish_document(
    db: CurrentSessionTransaction, doc_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[EsopDocumentDetail]:
    return response_base.success(data=await service.publish_document(db, doc_id))


@router.post('/documents/{doc_id}/obsolete', dependencies=_perm('manage'))
async def obsolete_document(
    db: CurrentSessionTransaction, doc_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[EsopDocumentDetail]:
    return response_base.success(data=await service.obsolete_document(db, doc_id))


@router.get('/work-orders/{order_id}/snapshots', dependencies=_perm('view'))
async def list_order_snapshots(
    db: CurrentSession, order_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[list[WorkOrderOperationEsopDetail]]:
    return response_base.success(data=await service.list_order_snapshots(db, order_id))


@router.get('/work-orders/{order_id}/operations/{operation_id}/gate', dependencies=_perm('view'))
async def gate_status(
    db: CurrentSession,
    order_id: Annotated[int, Path(ge=1)],
    operation_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[ExecutionGateStatus]:
    return response_base.success(data=await service.gate_status(db, order_id, operation_id))


@router.post('/work-orders/{order_id}/operations/{operation_id}/confirm', dependencies=_perm('confirm'))
async def confirm_esop(
    db: CurrentSessionTransaction,
    order_id: Annotated[int, Path(ge=1)],
    operation_id: Annotated[int, Path(ge=1)],
    obj: ConfirmEsopInput,
) -> ResponseSchemaModel[EsopConfirmationDetail]:
    return response_base.success(data=await service.confirm_esop(db, order_id, operation_id, obj))


@router.get('/fai', dependencies=_perm('view'))
async def list_fai(
    db: CurrentSession,
    work_order_id: Annotated[int | None, Query(ge=1)] = None,
    work_order_operation_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> ResponseSchemaModel[list[FaiDetail]]:
    return response_base.success(data=await service.list_fai(db, work_order_id, work_order_operation_id, status))


@router.post('/work-orders/{order_id}/operations/{operation_id}/fai', dependencies=_perm('fai_submit'))
async def submit_fai(
    db: CurrentSessionTransaction,
    order_id: Annotated[int, Path(ge=1)],
    operation_id: Annotated[int, Path(ge=1)],
    obj: SubmitFaiInput,
) -> ResponseSchemaModel[FaiDetail]:
    return response_base.success(data=await service.submit_fai(db, order_id, operation_id, obj))


@router.post('/fai/{fai_id}/approve', dependencies=_perm('fai_approve'))
async def approve_fai(
    db: CurrentSessionTransaction,
    fai_id: Annotated[int, Path(ge=1)],
    obj: FaiDecisionInput,
) -> ResponseSchemaModel[FaiDetail]:
    return response_base.success(data=await service.approve_fai(db, fai_id, obj))


@router.post('/fai/{fai_id}/reject', dependencies=_perm('fai_approve'))
async def reject_fai(
    db: CurrentSessionTransaction,
    fai_id: Annotated[int, Path(ge=1)],
    obj: FaiDecisionInput,
) -> ResponseSchemaModel[FaiDetail]:
    return response_base.success(data=await service.reject_fai(db, fai_id, obj))


@router.post('/fai/{fai_id}/override', dependencies=_perm('fai_override'))
async def override_fai(
    db: CurrentSessionTransaction,
    fai_id: Annotated[int, Path(ge=1)],
    obj: FaiOverrideInput,
) -> ResponseSchemaModel[FaiDetail]:
    return response_base.success(data=await service.override_fai(db, fai_id, obj))
