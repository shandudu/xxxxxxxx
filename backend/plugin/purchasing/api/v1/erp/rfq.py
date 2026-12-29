from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.purchasing.schema.rfq import (
    ConvertAwardToPoInput,
    CreateQuotationInput,
    CreateRfqAwardInput,
    CreateRfqInput,
    RfqAwardDetail,
    RfqComparisonMatrix,
    RfqDetail,
    SupplierQuotationDetail,
)
from backend.plugin.purchasing.service.rfq_service import rfq_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'erp:rfq:{action}')), DependsRBAC]


@router.get('', dependencies=_perm('view'))
async def list_rfqs(
    db: CurrentSession,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> ResponseSchemaModel[list[RfqDetail]]:
    return response_base.success(data=await service.list_rfqs(db, status))


@router.get('/{rfq_id}', dependencies=_perm('view'))
async def get_rfq(
    db: CurrentSession,
    rfq_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[RfqDetail]:
    return response_base.success(data=await service.get_rfq(db, rfq_id))


@router.get('/{rfq_id}/comparison', dependencies=_perm('view'))
async def compare_rfq(
    db: CurrentSession,
    rfq_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[RfqComparisonMatrix]:
    return response_base.success(data=await service.compare_rfq(db, rfq_id))


@router.post('', dependencies=_perm('create'))
async def create_rfq(
    db: CurrentSessionTransaction,
    obj: CreateRfqInput,
) -> ResponseSchemaModel[RfqDetail]:
    return response_base.success(data=await service.create_rfq(db, obj))


@router.post('/{rfq_id}/publish', dependencies=_perm('publish'))
async def publish_rfq(
    db: CurrentSessionTransaction,
    rfq_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[RfqDetail]:
    return response_base.success(data=await service.publish_rfq(db, rfq_id))


@router.post('/{rfq_id}/close', dependencies=_perm('publish'))
async def close_rfq(
    db: CurrentSessionTransaction,
    rfq_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[RfqDetail]:
    return response_base.success(data=await service.close_rfq(db, rfq_id))


@router.post('/{rfq_id}/cancel', dependencies=_perm('publish'))
async def cancel_rfq(
    db: CurrentSessionTransaction,
    rfq_id: Annotated[int, Path(ge=1)],
) -> ResponseSchemaModel[RfqDetail]:
    return response_base.success(data=await service.cancel_rfq(db, rfq_id))


@router.post('/{rfq_id}/quotations', dependencies=_perm('quote'))
async def submit_quotation(
    db: CurrentSessionTransaction,
    rfq_id: Annotated[int, Path(ge=1)],
    obj: CreateQuotationInput,
) -> ResponseSchemaModel[SupplierQuotationDetail]:
    return response_base.success(data=await service.submit_quotation(db, rfq_id, obj))


@router.post('/{rfq_id}/awards', dependencies=_perm('award'))
async def award_quote(
    db: CurrentSessionTransaction,
    rfq_id: Annotated[int, Path(ge=1)],
    obj: CreateRfqAwardInput,
) -> ResponseSchemaModel[RfqAwardDetail]:
    return response_base.success(data=await service.award_quote(db, rfq_id, obj))


@router.post('/awards/{award_id}/convert-po', dependencies=_perm('convert'))
async def convert_award_to_po(
    db: CurrentSessionTransaction,
    award_id: Annotated[int, Path(ge=1)],
    obj: ConvertAwardToPoInput,
) -> ResponseSchemaModel[RfqAwardDetail]:
    return response_base.success(data=await service.convert_award_to_po(db, award_id, obj))
