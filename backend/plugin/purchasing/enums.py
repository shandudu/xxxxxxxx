from enum import StrEnum


class PurchaseOrderStatus(StrEnum):
    DRAFT = 'DRAFT'
    CONFIRMED = 'CONFIRMED'
    PARTIALLY_RECEIVED = 'PARTIALLY_RECEIVED'
    RECEIVED = 'RECEIVED'
    CANCELLED = 'CANCELLED'


class SupplierReceiptStatus(StrEnum):
    POSTED = 'POSTED'


class SupplierReturnStatus(StrEnum):
    POSTED = 'POSTED'


class PurchaseDeliveryPerformanceStatus(StrEnum):
    OPEN = 'OPEN'
    OTIF = 'OTIF'
    LATE = 'LATE'
    LATE_AND_NOT_IN_FULL = 'LATE_AND_NOT_IN_FULL'


class PurchaseDelayReason(StrEnum):
    SHORTAGE_IMPACT = 'SHORTAGE_IMPACT'
    SUPPLIER = 'SUPPLIER'


class SubcontractOrderStatus(StrEnum):
    DRAFT = 'DRAFT'
    CONFIRMED = 'CONFIRMED'
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class SubcontractReturnScrapType(StrEnum):
    RETURN = 'RETURN'
    SCRAP = 'SCRAP'


class RfqStatus(StrEnum):
    DRAFT = 'DRAFT'
    OPEN = 'OPEN'
    EVALUATING = 'EVALUATING'
    AWARDED = 'AWARDED'
    CONVERTED = 'CONVERTED'
    CLOSED = 'CLOSED'
    CANCELLED = 'CANCELLED'


class RfqSourceType(StrEnum):
    MANUAL = 'MANUAL'
    MRP_SUGGESTION = 'MRP_SUGGESTION'
    PURCHASE_REQUEST = 'PURCHASE_REQUEST'


class SupplierQuotationStatus(StrEnum):
    SUBMITTED = 'SUBMITTED'
    SUPERSEDED = 'SUPERSEDED'
    WITHDRAWN = 'WITHDRAWN'


class RfqAwardStatus(StrEnum):
    AWARDED = 'AWARDED'
    PARTIALLY_CONVERTED = 'PARTIALLY_CONVERTED'
    CONVERTED = 'CONVERTED'
    CANCELLED = 'CANCELLED'
