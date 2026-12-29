from enum import StrEnum


class WorkOrderStatus(StrEnum):
    DRAFT = 'DRAFT'
    RELEASED = 'RELEASED'
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class WorkOrderOperationStatus(StrEnum):
    PENDING = 'PENDING'
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    SKIPPED = 'SKIPPED'


class MaterialDocumentStatus(StrEnum):
    POSTED = 'POSTED'


class ProductionExecutionStatus(StrEnum):
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class AndonEventType(StrEnum):
    STOPPAGE = 'STOPPAGE'
    MATERIAL_SHORTAGE = 'MATERIAL_SHORTAGE'
    QUALITY = 'QUALITY'


class AndonPriority(StrEnum):
    LOW = 'LOW'
    MEDIUM = 'MEDIUM'
    HIGH = 'HIGH'
    CRITICAL = 'CRITICAL'


class AndonStatus(StrEnum):
    OPEN = 'OPEN'
    ACKNOWLEDGED = 'ACKNOWLEDGED'
    IN_PROGRESS = 'IN_PROGRESS'
    BLOCKED = 'BLOCKED'
    RESOLVED = 'RESOLVED'
    CANCELLED = 'CANCELLED'


class EsopContentType(StrEnum):
    PDF = 'PDF'
    IMAGE = 'IMAGE'
    STEP_GUIDE = 'STEP_GUIDE'


class EsopDocumentStatus(StrEnum):
    DRAFT = 'DRAFT'
    ACTIVE = 'ACTIVE'
    OBSOLETE = 'OBSOLETE'


class FaiStatus(StrEnum):
    PENDING = 'PENDING'
    APPROVED = 'APPROVED'
    REJECTED = 'REJECTED'
    OVERRIDDEN = 'OVERRIDDEN'


class FeederSlotStatus(StrEnum):
    ACTIVE = 'ACTIVE'
    DISABLED = 'DISABLED'


class FeedingShortagePolicy(StrEnum):
    STRICT = 'STRICT'
    BACKLOG = 'BACKLOG'


class FeedingSourceMode(StrEnum):
    ISSUE_LINE = 'ISSUE_LINE'
    LINE_SIDE_STOCK = 'LINE_SIDE_STOCK'


class StationFeedingStatus(StrEnum):
    QUEUED = 'QUEUED'
    ACTIVE = 'ACTIVE'
    DEPLETED = 'DEPLETED'
    UNLOADED = 'UNLOADED'


class FeedingTxType(StrEnum):
    LOAD = 'LOAD'
    AUTO_CONSUME = 'AUTO_CONSUME'
    MANUAL_ADJUST = 'MANUAL_ADJUST'
    UNLOAD = 'UNLOAD'
    SPLICE = 'SPLICE'
    TRANSFER_OUT = 'TRANSFER_OUT'
    TRANSFER_IN = 'TRANSFER_IN'


class SpliceResidualAction(StrEnum):
    ZERO = 'ZERO'
    SCRAP = 'SCRAP'
    UNLOAD = 'UNLOAD'
