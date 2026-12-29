"""Shared current-read and product-lock gates for ECO and existing engineering APIs.

Callers own their transaction.  All engineering writers acquire the product lock
before version headers, so a submitted ECO cannot race a stale draft edit.
"""

from datetime import datetime
from functools import wraps

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import OperationalError

from backend.common.exception import errors
from backend.plugin.bom.enums import BomStatus
from backend.plugin.bom.model import Bom
from backend.plugin.material.enums import MaterialStatus
from backend.plugin.material.model import Material
from backend.plugin.operation_material.model import OperationMaterialPlan
from backend.plugin.production.model.engineering import EngineeringChange, EngineeringImpact, EngineeringPolicy
from backend.plugin.routing.enums import RoutingStatus, RoutingType
from backend.plugin.routing.model import Routing
from backend.utils.timezone import timezone


def engineering_conflicts(function):
    @wraps(function)
    async def wrapped(*args, **kwargs):
        try:
            return await function(*args, **kwargs)
        except OperationalError as exc:
            orig = getattr(exc, 'orig', None)
            arguments = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (arguments and arguments[0] in {1205, 1213, 3572}) or sqlstate in {'40P01', '55P03', '40001'}:
                raise errors.ConflictError(msg='ECO_CONCURRENT_RETRY') from exc
            raise
    return wrapped


class EngineeringGuard:
    @staticmethod
    @engineering_conflicts
    async def lock_material(db: AsyncSession, material_id: int) -> Material:
        material = await db.scalar(
            select(Material).where(Material.id == material_id, Material.deleted == 0)
            .with_for_update().execution_options(populate_existing=True)
        )
        if not material:
            raise errors.NotFoundError(msg='ECO_PRODUCT_NOT_FOUND')
        return material

    @staticmethod
    @engineering_conflicts
    async def enabled(db: AsyncSession, material_id: int) -> bool:
        policy = await db.scalar(
            select(EngineeringPolicy).where(
                EngineeringPolicy.material_id == material_id, EngineeringPolicy.deleted == 0,
            ).with_for_update().execution_options(populate_existing=True)
        )
        return bool(policy and policy.required)

    @staticmethod
    @engineering_conflicts
    async def _targets(db: AsyncSession, *, bom_id: int | None = None, routing_id: int | None = None):
        conditions = []
        if bom_id is not None:
            conditions.append(EngineeringChange.target_bom_id == bom_id)
        if routing_id is not None:
            conditions.append(EngineeringChange.target_routing_id == routing_id)
        if not conditions:
            return []
        from sqlalchemy import or_

        return list((await db.scalars(
            select(EngineeringChange).where(or_(*conditions), EngineeringChange.deleted == 0)
            .order_by(EngineeringChange.id).with_for_update().execution_options(populate_existing=True)
        )).all())

    @staticmethod
    async def ensure_editable(
        db: AsyncSession, *, bom_id: int | None = None, routing_id: int | None = None,
        new_product_id: int | None = None,
    ) -> None:
        for change in await EngineeringGuard._targets(db, bom_id=bom_id, routing_id=routing_id):
            if new_product_id is not None and new_product_id != change.product_material_id:
                raise errors.ConflictError(msg='ECO_PRODUCT_CHANGE_FORBIDDEN')
            if change.status != 'DRAFT':
                raise errors.ConflictError(msg='ECO_TARGET_FROZEN')

    @staticmethod
    async def ensure_publication_allowed(
        db: AsyncSession, material_id: int, *, bom_id: int | None = None, routing_id: int | None = None,
    ) -> None:
        if await EngineeringGuard.enabled(db, material_id) or await EngineeringGuard._targets(
            db, bom_id=bom_id, routing_id=routing_id,
        ):
            raise errors.ConflictError(msg='ECO_PUBLICATION_REQUIRED')

    @staticmethod
    @engineering_conflicts
    async def _lock_header(
        db: AsyncSession, model, header_id: int, *, for_edit: bool = False,
        publication: bool = False, new_product_id: int | None = None,
    ):
        # Metadata is only a lock-order hint; the locked header below is authoritative.
        product_id = await db.scalar(select(model.product_material_id).where(model.id == header_id, model.deleted == 0))
        if product_id is None:
            raise errors.NotFoundError(msg='BOM_NOT_FOUND' if model is Bom else 'ROUTING_NOT_FOUND')
        for material_id in sorted({product_id, new_product_id} - {None}):
            await EngineeringGuard.lock_material(db, material_id)
        header = await db.scalar(
            select(model).where(model.id == header_id, model.deleted == 0)
            .with_for_update().execution_options(populate_existing=True)
        )
        if not header:
            raise errors.NotFoundError(msg='BOM_NOT_FOUND' if model is Bom else 'ROUTING_NOT_FOUND')
        if header.product_material_id != product_id:
            raise errors.ConflictError(msg='ECO_CONCURRENT_RETRY')
        identifiers = {'bom_id': header.id} if model is Bom else {'routing_id': header.id}
        if for_edit:
            await EngineeringGuard.ensure_editable(db, **identifiers, new_product_id=new_product_id)
        if publication:
            await EngineeringGuard.ensure_publication_allowed(db, product_id, **identifiers)
        return header

    @staticmethod
    async def lock_bom(db: AsyncSession, bom_id: int, **options) -> Bom:
        return await EngineeringGuard._lock_header(db, Bom, bom_id, **options)

    @staticmethod
    async def lock_routing(db: AsyncSession, routing_id: int, **options) -> Routing:
        return await EngineeringGuard._lock_header(db, Routing, routing_id, **options)

    @staticmethod
    @engineering_conflicts
    async def lock_plan(db: AsyncSession, plan_id: int) -> OperationMaterialPlan:
        product_id = await db.scalar(
            select(Bom.product_material_id).join(OperationMaterialPlan, OperationMaterialPlan.bom_id == Bom.id)
            .where(OperationMaterialPlan.id == plan_id, OperationMaterialPlan.deleted == 0, Bom.deleted == 0)
        )
        if product_id is None:
            raise errors.NotFoundError(msg='OPERATION_MATERIAL_PLAN_NOT_FOUND')
        await EngineeringGuard.lock_material(db, product_id)
        plan = await db.scalar(
            select(OperationMaterialPlan).where(OperationMaterialPlan.id == plan_id, OperationMaterialPlan.deleted == 0)
            .with_for_update().execution_options(populate_existing=True)
        )
        if not plan:
            raise errors.NotFoundError(msg='OPERATION_MATERIAL_PLAN_NOT_FOUND')
        current_product_id = await db.scalar(select(Bom.product_material_id).where(
            Bom.id == plan.bom_id, Bom.deleted == 0,
        ).with_for_update())
        if current_product_id != product_id:
            raise errors.ConflictError(msg='ECO_CONCURRENT_RETRY')
        return plan

    @staticmethod
    def normalized_date(value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.tz_info)

    @staticmethod
    def ensure_effective(header, at: datetime, error_code: str) -> None:
        effective_at = EngineeringGuard.normalized_date(at)
        if (header.effective_from and effective_at < EngineeringGuard.normalized_date(header.effective_from)) or (
            header.effective_to and effective_at > EngineeringGuard.normalized_date(header.effective_to)
        ):
            raise errors.ConflictError(msg=error_code)

    @staticmethod
    @engineering_conflicts
    async def check_new_order(db: AsyncSession, obj) -> tuple[Material, Bom, Routing]:
        product = await EngineeringGuard.lock_material(db, obj.product_material_id)
        if not product.producible or product.status != MaterialStatus.ACTIVE:
            raise errors.ConflictError(msg='PRODUCT_NOT_PRODUCIBLE')
        # We already own the common product lock: do not lock an unrelated product
        # merely because a caller supplied a foreign BOM/routing identifier.
        bom = await db.scalar(select(Bom).where(
            Bom.id == obj.bom_id, Bom.deleted == 0, Bom.product_material_id == product.id,
        )
                              .with_for_update().execution_options(populate_existing=True))
        routing = await db.scalar(select(Routing).where(
            Routing.id == obj.routing_id, Routing.deleted == 0, Routing.product_material_id == product.id,
        )
                                  .with_for_update().execution_options(populate_existing=True))
        if not bom or bom.status != BomStatus.ACTIVE or bom.product_material_id != product.id:
            raise errors.ConflictError(msg='BOM_NOT_ACTIVE_FOR_PRODUCT')
        if not routing or routing.status != RoutingStatus.ACTIVE or routing.product_material_id != product.id:
            raise errors.ConflictError(msg='ROUTING_NOT_ACTIVE_FOR_PRODUCT')
        start = EngineeringGuard.normalized_date(obj.planned_start_at or timezone.now())
        if obj.planned_end_at and EngineeringGuard.normalized_date(obj.planned_end_at) < start:
            raise errors.ConflictError(msg='WORK_ORDER_INVALID_DATES')
        EngineeringGuard.ensure_effective(bom, start, 'BOM_NOT_EFFECTIVE')
        EngineeringGuard.ensure_effective(routing, start, 'ROUTING_NOT_EFFECTIVE')
        if await EngineeringGuard.enabled(db, product.id):
            bom_ids = list((await db.scalars(select(Bom.id).where(
                Bom.product_material_id == product.id, Bom.deleted == 0,
                Bom.status == BomStatus.ACTIVE, Bom.is_default.is_(True),
            ).with_for_update())).all())
            if bom_ids != [bom.id]:
                raise errors.ConflictError(msg='ECO_CURRENT_BOM_REQUIRED')
            if routing.routing_type == RoutingType.STANDARD:
                routing_ids = list((await db.scalars(select(Routing.id).where(
                    Routing.product_material_id == product.id, Routing.deleted == 0,
                    Routing.routing_type == RoutingType.STANDARD,
                    Routing.status == RoutingStatus.ACTIVE, Routing.is_default.is_(True),
                ).with_for_update())).all())
                if routing_ids != [routing.id]:
                    raise errors.ConflictError(msg='ECO_CURRENT_ROUTING_REQUIRED')
        return product, bom, routing

    @staticmethod
    @engineering_conflicts
    async def check_release(db: AsyncSession, order_id: int) -> None:
        pending = await db.scalar(select(EngineeringImpact.id).where(
            EngineeringImpact.entity_type == 'WORK_ORDER', EngineeringImpact.entity_id == order_id,
            EngineeringImpact.decision == 'PENDING', EngineeringImpact.deleted == 0,
        ).with_for_update().limit(1))
        if pending is not None:
            raise errors.ConflictError(msg='ECO_IMPACT_REVIEW_REQUIRED')
