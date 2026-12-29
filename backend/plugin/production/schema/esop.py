import re
from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field, field_validator, model_validator

from backend.common.schema import SchemaBase
from backend.plugin.production.enums import EsopContentType, EsopDocumentStatus, FaiStatus

DOC_CODE_RE = re.compile(r'^[A-Z0-9][A-Z0-9_.\-]{1,79}$')


class EsopStepItem(SchemaBase):
    step_no: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=150)
    instruction: str = Field(min_length=1, max_length=2000)
    media_url: str | None = Field(default=None, max_length=500)
    key_param: str | None = Field(default=None, max_length=200)


class EsopDocumentBase(SchemaBase):
    doc_code: str = Field(min_length=2, max_length=80)
    doc_title: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=30)
    operation_id: int = Field(ge=1)
    material_id: int | None = Field(default=None, ge=1)
    content_type: EsopContentType = EsopContentType.STEP_GUIDE
    attachment_url: str | None = Field(default=None, max_length=500)
    steps: list[EsopStepItem] = Field(default_factory=list)
    require_confirmation: bool = True
    require_fai: bool = True
    remark: str | None = Field(default=None, max_length=1000)

    @field_validator('doc_code')
    @classmethod
    def _norm_code(cls, value: str) -> str:
        code = value.strip().upper()
        if not DOC_CODE_RE.match(code):
            raise ValueError('INVALID_DOC_CODE')
        return code

    @field_validator('version', 'doc_title')
    @classmethod
    def _strip_required(cls, value: str) -> str:
        s = value.strip()
        if not s:
            raise ValueError('VALUE_REQUIRED')
        return s

    @model_validator(mode='after')
    def _validate_content(self) -> 'EsopDocumentBase':
        ctype = getattr(self.content_type, 'value', str(self.content_type))
        url = (self.attachment_url or '').strip()
        self.attachment_url = url or None
        if ctype in ('PDF', 'IMAGE') and not self.attachment_url:
            raise ValueError('ATTACHMENT_URL_REQUIRED')
        if ctype == 'STEP_GUIDE' and not self.steps and not self.attachment_url:
            raise ValueError('STEP_GUIDE_CONTENT_REQUIRED')
        return self


class CreateEsopDocument(EsopDocumentBase):
    pass


class UpdateEsopDocument(EsopDocumentBase):
    pass


class EsopDocumentDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doc_code: str
    doc_title: str
    version: str
    operation_id: int
    material_id: int | None
    content_type: str
    attachment_url: str | None
    steps: list[EsopStepItem] = Field(default_factory=list)
    require_confirmation: bool
    require_fai: bool
    status: str
    published_at: datetime | None
    published_by: int | None
    remark: str | None
    created_time: datetime
    operation_code: str = ''
    operation_name: str = ''
    material_code: str | None = None
    material_name: str | None = None


class ConfirmEsopInput(SchemaBase):
    step_ack_count: int = Field(default=0, ge=0)
    remark: str | None = Field(default=None, max_length=500)


class EsopConfirmationDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    work_order_id: int
    work_order_operation_id: int
    wo_operation_esop_id: int
    operator_id: int
    confirmed_at: datetime
    step_ack_count: int
    remark: str | None


class FaiMeasurementItem(SchemaBase):
    param_name: str = Field(min_length=1, max_length=120)
    spec: str = Field(min_length=1, max_length=120)
    measured_value: str = Field(min_length=1, max_length=120)
    passed: bool = True


class SubmitFaiInput(SchemaBase):
    sample_quantity: Decimal = Field(gt=0)
    measurements: list[FaiMeasurementItem] = Field(default_factory=list)
    result_summary: str | None = Field(default=None, max_length=1000)


class FaiDecisionInput(SchemaBase):
    reason: str | None = Field(default=None, max_length=500)


class FaiOverrideInput(SchemaBase):
    reason: str = Field(min_length=3, max_length=500)

    @field_validator('reason')
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        s = value.strip()
        if len(s) < 3:
            raise ValueError('REASON_TOO_SHORT')
        return s


class FaiDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    fai_no: str
    work_order_id: int
    work_order_operation_id: int
    wo_operation_esop_id: int | None
    attempt_no: int
    sample_quantity: Decimal
    status: str
    measurements: list[FaiMeasurementItem] = Field(default_factory=list)
    result_summary: str | None
    submitted_by: int
    submitted_at: datetime
    decided_by: int | None
    decided_at: datetime | None
    decision_reason: str | None
    override_by: int | None
    override_at: datetime | None
    override_reason: str | None
    work_order_no: str = ''
    operation_name: str = ''


class WorkOrderOperationEsopDetail(SchemaBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    work_order_id: int
    work_order_operation_id: int
    esop_document_id: int
    doc_code_snapshot: str
    doc_title_snapshot: str
    version_snapshot: str
    content_type_snapshot: str
    attachment_url_snapshot: str | None
    steps: list[EsopStepItem] = Field(default_factory=list)
    require_confirmation_snapshot: bool
    require_fai_snapshot: bool
    frozen_at: datetime
    sequence_no: int = 0
    operation_code: str = ''
    operation_name: str = ''
    confirmed_by_current_operator: bool = False
    latest_fai_status: str | None = None
    latest_fai_id: int | None = None
    gate_passed: bool = False
    blocking_reason: str | None = None


class ExecutionGateStatus(SchemaBase):
    work_order_id: int
    work_order_operation_id: int
    has_esop: bool
    esop_snapshot_id: int | None = None
    esop_version: str | None = None
    require_confirmation: bool = False
    confirmed: bool = False
    require_fai: bool = False
    fai_status: str | None = None
    fai_id: int | None = None
    can_start: bool = True
    blocking_reasons: list[str] = Field(default_factory=list)


__all__ = [
    'ConfirmEsopInput',
    'CreateEsopDocument',
    'EsopConfirmationDetail',
    'EsopContentType',
    'EsopDocumentDetail',
    'EsopDocumentStatus',
    'EsopStepItem',
    'ExecutionGateStatus',
    'FaiDecisionInput',
    'FaiDetail',
    'FaiMeasurementItem',
    'FaiOverrideInput',
    'FaiStatus',
    'SubmitFaiInput',
    'UpdateEsopDocument',
    'WorkOrderOperationEsopDetail',
]
