from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.jwt import DependsJwtAuth
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.database.db import CurrentSession, CurrentSessionTransaction
from backend.plugin.sales.schema.quotation import (
    ApproveQuotationInput,
    ConvertQuotationToSoInput,
    CreateManufacturingQuotationInput,
    ManufacturingQuotationDetail,
    QuotationMarginLookbackReport,
)
from backend.plugin.sales.service.quotation_service import manufacturing_quotation_service as service

router = APIRouter()


def _perm(action: str):
    return [DependsJwtAuth, Depends(RequestPermission(f'erp:quotation:{action}')), DependsRBAC]


@router.get('', dependencies=_perm('view'))
async def list_quotations(
    db: CurrentSession,
    customer_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> ResponseSchemaModel[list[ManufacturingQuotationDetail]]:
    return response_base.success(data=await service.list_quotations(db, customer_id, status))


@router.get('/{quote_id}', dependencies=_perm('view'))
async def get_quotation(
    db: CurrentSession, quote_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[ManufacturingQuotationDetail]:
    return response_base.success(data=await service.get_quotation(db, quote_id))


@router.post('', dependencies=_perm('create'))
async def create_quotation(
    db: CurrentSessionTransaction, obj: CreateManufacturingQuotationInput
) -> ResponseSchemaModel[ManufacturingQuotationDetail]:
    return response_base.success(data=await service.create_quotation(db, obj))


@router.post('/{quote_id}/submit', dependencies=_perm('create'))
async def submit_quotation(
    db: CurrentSessionTransaction, quote_id: Annotated[int, Path(ge=1)]
) -> ResponseSchemaModel[ManufacturingQuotationDetail]:
    return response_base.success(data=await service.submit_quotation(db, quote_id))


@router.post('/{quote_id}/approve', dependencies=_perm('approve'))
async def approve_quotation(
    db: CurrentSessionTransaction,
    quote_id: Annotated[int, Path(ge=1)],
    obj: ApproveQuotationInput,
) -> ResponseSchemaModel[ManufacturingQuotationDetail]:
    return response_base.success(data=await service.approve_quotation(db, quote_id, obj))


@router.post('/{quote_id}/convert-so', dependencies=_perm('convert'))
async def convert_to_sales_order(
    db: CurrentSessionTransaction,
    quote_id: Annotated[int, Path(ge=1)],
    obj: ConvertQuotationToSoInput,
) -> ResponseSchemaModel[ManufacturingQuotationDetail]:
    return response_base.success(data=await service.convert_to_sales_order(db, quote_id, obj))


@router.get('/{quote_id}/margin-lookback', dependencies=_perm('lookback'))
async def margin_lookback(
    db: CurrentSession,
    quote_id: Annotated[int, Path(ge=1)],
    actual_work_order_id: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseSchemaModel[QuotationMarginLookbackReport]:
    return response_base.success(data=await service.margin_lookback(db, quote_id, actual_work_order_id))
