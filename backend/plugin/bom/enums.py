from backend.common.enums import StrEnum


class BomStatus(StrEnum):
    DRAFT = 'DRAFT'
    ACTIVE = 'ACTIVE'
    INACTIVE = 'INACTIVE'


class SubstituteRuleStatus(StrEnum):
    DRAFT = 'DRAFT'
    PENDING_APPROVAL = 'PENDING_APPROVAL'
    APPROVED = 'APPROVED'
    REJECTED = 'REJECTED'
    DISABLED = 'DISABLED'


class CustomerRestrictionMode(StrEnum):
    ANY = 'ANY'
    ALLOW_ONLY = 'ALLOW_ONLY'
    FORBID = 'FORBID'


class WorkOrderSubstituteStatus(StrEnum):
    ACTIVE = 'ACTIVE'
    CANCELLED = 'CANCELLED'
