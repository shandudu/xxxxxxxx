from enum import StrEnum


class LocationKind(StrEnum):
    STORAGE = 'STORAGE'
    LINE_SIDE = 'LINE_SIDE'
    WIP_ORDER = 'WIP_ORDER'
    SCRAP = 'SCRAP'
    OFFCUT = 'OFFCUT'
    PRODUCTION_TRANSFORM = 'PRODUCTION_TRANSFORM'
    SUPPLIER_EXTERNAL = 'SUPPLIER_EXTERNAL'
    CUSTOMER_EXTERNAL = 'CUSTOMER_EXTERNAL'


class AccountCategory(StrEnum):
    ASSET = 'ASSET'
    LIABILITY = 'LIABILITY'
    EQUITY = 'EQUITY'
    COST = 'COST'
    PROFIT_LOSS = 'PROFIT_LOSS'


class BalanceDirection(StrEnum):
    DEBIT = 'DEBIT'
    CREDIT = 'CREDIT'


class IssueMode(StrEnum):
    DIRECT = 'DIRECT'
    BACKFLUSH_OP = 'BACKFLUSH_OP'
    BACKFLUSH_COMPLETE = 'BACKFLUSH_COMPLETE'
    OVERHEAD_EXPENSE = 'OVERHEAD_EXPENSE'


class ShortagePolicy(StrEnum):
    BACKLOG = 'BACKLOG'
    STRICT = 'STRICT'


class PeriodStatus(StrEnum):
    OPEN = 'OPEN'
    CLOSED = 'CLOSED'


class BackflushStatus(StrEnum):
    POSTED = 'POSTED'
    PARTIAL_BACKLOG = 'PARTIAL_BACKLOG'
    CLEARED = 'CLEARED'
    REVERSED = 'REVERSED'


class SettlementStatus(StrEnum):
    OPEN = 'OPEN'
    SETTLED = 'SETTLED'


class PartyType(StrEnum):
    SUPPLIER = 'SUPPLIER'
    CUSTOMER = 'CUSTOMER'


class StatementStatus(StrEnum):
    DRAFT = 'DRAFT'
    CONFIRMED = 'CONFIRMED'
    INVOICED = 'INVOICED'
    CANCELLED = 'CANCELLED'


class InvoiceDirection(StrEnum):
    AP = 'AP'
    AR = 'AR'


class InvoiceStatus(StrEnum):
    OPEN = 'OPEN'
    PARTIALLY_SETTLED = 'PARTIALLY_SETTLED'
    SETTLED = 'SETTLED'
    VOIDED = 'VOIDED'


class ThreeWayStatus(StrEnum):
    MATCHED = 'MATCHED'
    PRICE_VARIANCE = 'PRICE_VARIANCE'
    QTY_VARIANCE = 'QTY_VARIANCE'
    NOT_APPLICABLE = 'NOT_APPLICABLE'


class PaymentDirection(StrEnum):
    AP_PAYMENT = 'AP_PAYMENT'
    AR_RECEIPT = 'AR_RECEIPT'


class PaymentStatus(StrEnum):
    OPEN = 'OPEN'
    PARTIALLY_ALLOCATED = 'PARTIALLY_ALLOCATED'
    ALLOCATED = 'ALLOCATED'


class AllocationStatus(StrEnum):
    ACTIVE = 'ACTIVE'
    REVERSED = 'REVERSED'
