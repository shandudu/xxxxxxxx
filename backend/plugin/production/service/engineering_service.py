"""Reviewed engineering releases; existing work-order snapshots are never rewritten."""
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.common.exception import errors
from backend.plugin.bom.model import Bom, BomItem
from backend.plugin.bom.schema.bom import CopyBomParam
from backend.plugin.bom.service.bom_service import BomService
from backend.plugin.material.model import Material
from backend.plugin.operation_material.model import OperationMaterialPlan, OperationMaterialRequirement
from backend.plugin.planning.model import PlannedOrder
from backend.plugin.production.model import WorkOrder
from backend.plugin.production.model.engineering import EngineeringAction, EngineeringChange, EngineeringImpact, EngineeringPolicy
from backend.plugin.production.schema.engineering import (
    EcoActionDetail, EcoDetail, EcoHeader, EcoImpactDetail, EcoImpactPage, EcoPage, EcoPolicy, EcoPreviewPage,
)
from backend.plugin.production.service.production_service import ProductionService
from backend.plugin.routing.model import Operation, Routing, RoutingOperation, WorkCenter
from backend.plugin.routing.schema.routing import CopyRoutingParam
from backend.plugin.routing.service.routing_service import RoutingService
from backend.utils.timezone import timezone


def engineering_conflicts(method):
    @wraps(method)
    async def wrapped(*args, **kwargs):
        try:
            return await method(*args, **kwargs)
        except IntegrityError as exc:
            orig = getattr(exc, 'orig', None)
            args_tuple = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (args_tuple and args_tuple[0] == 1062) or sqlstate == '23505':
                raise errors.ConflictError(msg='ECO_IDEMPOTENCY_OR_VERSION_CONFLICT') from exc
            raise
        except OperationalError as exc:
            orig = getattr(exc, 'orig', None)
            args_tuple = getattr(orig, 'args', ()) or ()
            sqlstate = getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)
            if (args_tuple and args_tuple[0] in (1205, 1213, 3572)) or sqlstate in ('40P01', '55P03', '40001'):
                raise errors.ConflictError(msg='ECO_CONCURRENT_RETRY') from exc
            raise
    return wrapped


class EngineeringService:
    @staticmethod
    def actor():
        actor = ProductionService._operator_id()
        if actor is None:
            raise errors.ForbiddenError(msg='ECO_IDENTITY_REQUIRED')
        return actor

    @staticmethod
    def encode(value):
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value.normalize(), 'f')
        raise TypeError(f'Unsupported engineering fact: {type(value).__name__}')

    @staticmethod
    def canonical(value):
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), default=EngineeringService.encode)

    @staticmethod
    def digest(value):
        return hashlib.sha256(EngineeringService.canonical(value).encode()).hexdigest()

    @staticmethod
    def facts(row):
        excluded = {'created_time', 'updated_time', 'deleted_time', 'deleted', 'created_by', 'updated_by'}
        values = {column.name: getattr(row, column.name) for column in row.__table__.columns if column.name not in excluded}
        return json.loads(EngineeringService.canonical(values))

    @staticmethod
    def differences(snapshot):
        if not snapshot:
            return []
        differences = []
        ignored = {'id', 'bom_id', 'routing_id', 'plan_id', 'status', 'is_default'}
        def compare(scope, path, before, after):
            if isinstance(before, dict) and isinstance(after, dict):
                for key in sorted(set(before) | set(after)):
                    if key not in ignored:
                        compare(scope, f'{path}.{key}' if path else key, before.get(key), after.get(key))
            elif isinstance(before, list) and isinstance(after, list):
                for index in range(max(len(before), len(after))):
                    compare(scope, f'{path}[{index}]', before[index] if index < len(before) else None,
                            after[index] if index < len(after) else None)
            elif before != after:
                differences.append(dict(scope=scope, path=path, before=before, after=after))
        for scope, key in [('BOM', 'bom'), ('ROUTING', 'routing'), ('PLAN', 'plan')]:
            compare(scope, '', snapshot['source'][key], snapshot['target'][key])
        return differences

    @staticmethod
    async def material(db, material_id):
        row = await db.scalar(select(Material).where(Material.id == material_id, Material.deleted == 0)
            .with_for_update().execution_options(populate_existing=True))
        if not row:
            raise errors.NotFoundError(msg='ECO_PRODUCT_NOT_FOUND')
        return row

    @staticmethod
    async def policy(db, material_id):
        row = await db.scalar(select(EngineeringPolicy).where(EngineeringPolicy.material_id == material_id))
        return EcoPolicy(material_id=material_id, required=bool(row and row.required))

    @staticmethod
    async def require_policy(db, material_id):
        row = await db.scalar(select(EngineeringPolicy).where(EngineeringPolicy.material_id == material_id)
            .with_for_update().execution_options(populate_existing=True))
        if not row or not row.required:
            raise errors.ConflictError(msg='ECO_POLICY_REQUIRED')

    @staticmethod
    @engineering_conflicts
    async def set_policy(db, material_id, obj):
        EngineeringService.actor()
        material = await EngineeringService.material(db, material_id)
        if obj.required and (material.status != 'ACTIVE' or not material.producible):
            raise errors.ConflictError(msg='ECO_PRODUCT_NOT_PRODUCIBLE')
        if not obj.required:
            active = await db.scalar(select(EngineeringChange.id).where(
                EngineeringChange.product_material_id == material_id, EngineeringChange.status != 'CANCELLED').with_for_update())
            if active:
                raise errors.ConflictError(msg='ECO_POLICY_HAS_HISTORY')
        row = await db.scalar(select(EngineeringPolicy).where(EngineeringPolicy.material_id == material_id)
            .with_for_update().execution_options(populate_existing=True))
        if not row:
            row = EngineeringPolicy(material_id=material_id, required=obj.required); db.add(row)
        else:
            row.required = obj.required
        await db.flush()
        return EcoPolicy(material_id=material_id, required=row.required)

    @staticmethod
    async def model(db, change_id, *, lock=False):
        statement = select(EngineeringChange).where(EngineeringChange.id == change_id, EngineeringChange.deleted == 0)
        if lock:
            initial = await db.scalar(statement)
            if not initial:
                raise errors.NotFoundError(msg='ECO_NOT_FOUND')
            # Lock product and all BOM component materials together in ascending ID order
            # to match HuStockGuard.lock_materials and prevent AB-BA deadlocks when product_id > component_id.
            comp_ids = (
                await db.scalars(
                    select(BomItem.component_material_id).where(
                        BomItem.bom_id.in_([initial.source_bom_id, initial.target_bom_id]),
                        BomItem.deleted == 0,
                    )
                )
            ).all()
            all_mat_ids = sorted({initial.product_material_id, *comp_ids})
            locked_mats = (
                await db.scalars(
                    select(Material)
                    .where(Material.id.in_(all_mat_ids), Material.deleted == 0)
                    .order_by(Material.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).all()
            if initial.product_material_id not in {m.id for m in locked_mats}:
                raise errors.NotFoundError(msg='ECO_PRODUCT_NOT_FOUND')
            statement = statement.with_for_update().execution_options(populate_existing=True)
        change = await db.scalar(statement)
        if not change:
            raise errors.NotFoundError(msg='ECO_NOT_FOUND')
        return change

    @staticmethod
    async def detail(db, change, *, current=False):
        result = EcoDetail.model_validate(change)
        query = select(EngineeringAction).where(EngineeringAction.change_id == change.id)
        query = query.order_by(EngineeringAction.id.desc()).limit(100)
        if current:
            query = query.with_for_update().execution_options(populate_existing=True)
        actions = (await db.scalars(query)).all()
        result.actions = [EcoActionDetail.model_validate(action) for action in reversed(actions)]
        result.differences = EngineeringService.differences(change.snapshot)
        return result

    @staticmethod
    async def get(db, change_id):
        return await EngineeringService.detail(db, await EngineeringService.model(db, change_id))

    @staticmethod
    async def list(db, page=1, size=20, status=None, material_id=None):
        conditions = [EngineeringChange.deleted == 0]
        if status:
            conditions.append(EngineeringChange.status == status)
        if material_id:
            conditions.append(EngineeringChange.product_material_id == material_id)
        total = await db.scalar(select(func.count()).select_from(EngineeringChange).where(*conditions))
        rows = (await db.scalars(select(EngineeringChange).where(*conditions).order_by(EngineeringChange.id.desc())
            .offset((page-1)*size).limit(size))).all()
        return EcoPage(items=[EcoHeader.model_validate(row) for row in rows], total=total or 0, page=page, size=size)

    @staticmethod
    async def replay(db, key, fingerprint):
        action = await db.scalar(select(EngineeringAction).where(EngineeringAction.idempotency_key == key)
            .with_for_update().execution_options(populate_existing=True))
        if action:
            if action.fingerprint != fingerprint:
                raise errors.ConflictError(msg='ECO_IDEMPOTENCY_CONFLICT')
            change = await db.scalar(select(EngineeringChange).where(EngineeringChange.id == action.change_id)
                .with_for_update().execution_options(populate_existing=True))
            return await EngineeringService.detail(db, change, current=True)
        return None

    @staticmethod
    def audit(db, change, action, key, fingerprint, payload, actor):
        db.add(EngineeringAction(change_id=change.id, action=action, idempotency_key=key,
            fingerprint=fingerprint, operated_by=actor, payload=payload))

    @staticmethod
    async def documents(db, change):
        boms = (await db.scalars(select(Bom).where(Bom.id.in_([change.source_bom_id, change.target_bom_id]), Bom.deleted == 0)
            .order_by(Bom.id).with_for_update().execution_options(populate_existing=True))).all()
        routes = (await db.scalars(select(Routing).where(Routing.id.in_([change.source_routing_id, change.target_routing_id]), Routing.deleted == 0)
            .order_by(Routing.id).with_for_update().execution_options(populate_existing=True))).all()
        if len(boms) != 2 or len(routes) != 2:
            raise errors.ConflictError(msg='ECO_DEFINITION_MISSING')
        by_bom, by_route = {row.id: row for row in boms}, {row.id: row for row in routes}
        values = (by_bom[change.source_bom_id], by_route[change.source_routing_id],
                  by_bom[change.target_bom_id], by_route[change.target_routing_id])
        if any(row.product_material_id != change.product_material_id for row in values):
            raise errors.ConflictError(msg='ECO_PRODUCT_MISMATCH')
        if any(route.routing_type != 'STANDARD' for route in routes):
            raise errors.ConflictError(msg='ECO_STANDARD_ROUTING_REQUIRED')
        return values

    @staticmethod
    async def current_source(db, material_id, source_bom, source_route):
        defaults = (await db.scalars(select(Bom.id).where(Bom.product_material_id == material_id,
            Bom.deleted == 0, Bom.is_default.is_(True)).order_by(Bom.id).with_for_update())).all()
        route_defaults = (await db.scalars(select(Routing.id).where(Routing.product_material_id == material_id,
            Routing.routing_type == 'STANDARD', Routing.deleted == 0, Routing.is_default.is_(True))
            .order_by(Routing.id).with_for_update())).all()
        if (defaults != [source_bom.id] or route_defaults != [source_route.id]
            or source_bom.status != 'ACTIVE' or source_route.status != 'ACTIVE'):
            raise errors.ConflictError(msg='ECO_SOURCE_DEFAULT_CHANGED')

    @staticmethod
    @engineering_conflicts
    async def create(db, obj):
        actor = EngineeringService.actor()
        fingerprint = EngineeringService.digest(dict(action='CREATE', **obj.model_dump(mode='json')))
        source = await db.scalar(select(Bom).where(Bom.id == obj.source_bom_id, Bom.deleted == 0))
        if not source:
            raise errors.NotFoundError(msg='BOM_NOT_FOUND')
        material = await EngineeringService.material(db, source.product_material_id)
        replay = await EngineeringService.replay(db, obj.idempotency_key, fingerprint)
        if replay:
            return replay
        if material.status != 'ACTIVE' or not material.producible:
            raise errors.ConflictError(msg='ECO_PRODUCT_NOT_PRODUCIBLE')
        await EngineeringService.require_policy(db, material.id)
        source = await db.scalar(select(Bom).where(Bom.id == obj.source_bom_id).with_for_update()
            .execution_options(populate_existing=True))
        route = await db.scalar(select(Routing).where(Routing.id == obj.source_routing_id, Routing.deleted == 0)
            .with_for_update().execution_options(populate_existing=True))
        if not route or route.product_material_id != material.id or route.routing_type != 'STANDARD':
            raise errors.ConflictError(msg='ECO_PRODUCT_MISMATCH')
        await EngineeringService.current_source(db, material.id, source, route)
        copied_bom = await BomService.copy_bom(db, source.id, CopyBomParam(
            new_bom_code=obj.new_bom_code, new_version=obj.new_bom_version,
            effective_from=obj.effective_at, effective_to=obj.effective_at))
        copied_route = await RoutingService.copy_routing(db, route.id, CopyRoutingParam(
            new_routing_code=obj.new_routing_code, new_version=obj.new_routing_version,
            effective_from=obj.effective_at, effective_to=obj.effective_at))
        # Copy APIs inherit old end dates. A reviewed new release must not inherit an obsolete expiry.
        # Supply a valid temporary boundary to the copy DTO, then clear it inside this transaction.
        target_bom = await db.get(Bom, copied_bom.id); target_bom.effective_to = None
        target_route = await db.get(Routing, copied_route.id); target_route.effective_to = None
        change = EngineeringChange(change_no=f'ECO-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:8]}',
            product_material_id=material.id, source_bom_id=source.id, source_routing_id=route.id,
            target_bom_id=copied_bom.id, target_routing_id=copied_route.id,
            reason=obj.reason, effective_at=obj.effective_at, created_by=actor)
        db.add(change); await db.flush()
        EngineeringService.audit(db, change, 'CREATE', obj.idempotency_key, fingerprint, obj.model_dump(mode='json'), actor)
        await db.flush()
        return await EngineeringService.detail(db, change, current=True)

    @staticmethod
    async def rows(db, model, condition, order):
        rows = (await db.scalars(select(model).where(condition, model.deleted == 0).order_by(order)
            .limit(1001).with_for_update().execution_options(populate_existing=True))).all()
        if len(rows) > 1000:
            raise errors.ConflictError(msg='ECO_DEFINITION_LIMIT')
        return rows

    @staticmethod
    async def capture(db, bom, route):
        items = await EngineeringService.rows(db, BomItem, BomItem.bom_id == bom.id, BomItem.line_no)
        operations = await EngineeringService.rows(db, RoutingOperation, RoutingOperation.routing_id == route.id, RoutingOperation.sequence_no)
        plan = await db.scalar(select(OperationMaterialPlan).where(OperationMaterialPlan.bom_id == bom.id,
            OperationMaterialPlan.routing_id == route.id, OperationMaterialPlan.deleted == 0)
            .with_for_update().execution_options(populate_existing=True))
        requirements = await EngineeringService.rows(db, OperationMaterialRequirement,
            OperationMaterialRequirement.plan_id == plan.id, OperationMaterialRequirement.id) if plan else []
        masters = await EngineeringService.rows(db, Operation,
            Operation.id.in_({row.operation_id for row in operations}), Operation.id)
        centers = await EngineeringService.rows(db, WorkCenter,
            WorkCenter.id.in_({row.work_center_id for row in operations if row.work_center_id}), WorkCenter.id)
        materials = await EngineeringService.rows(db, Material,
            Material.id.in_({row.component_material_id for row in items}), Material.id)
        return dict(
            bom=dict(header=EngineeringService.facts(bom), rows=[EngineeringService.facts(row) for row in items],
                materials=[{key: getattr(row, key) for key in ('id', 'material_code', 'material_name', 'status', 'base_unit_id')} for row in materials]),
            routing=dict(header=EngineeringService.facts(route), rows=[EngineeringService.facts(row) for row in operations],
                operations=[EngineeringService.facts(row) for row in masters], work_centers=[EngineeringService.facts(row) for row in centers]),
            plan=dict(header=EngineeringService.facts(plan), rows=[EngineeringService.facts(row) for row in requirements]) if plan else None,
        )

    @staticmethod
    async def snapshot(db, documents):
        source_bom, source_route, target_bom, target_route = documents
        return dict(source=await EngineeringService.capture(db, source_bom, source_route),
                    target=await EngineeringService.capture(db, target_bom, target_route))

    @staticmethod
    async def validate_targets(db, documents, snapshot):
        _, _, bom, route = documents
        if bom.status != 'DRAFT' or route.status != 'DRAFT' or bom.is_default or route.is_default:
            raise errors.ConflictError(msg='ECO_TARGET_NOT_DRAFT')
        bom_errors = await BomService._validate_bom(db, bom)
        route_errors = await RoutingService._validate_routing(db, route)
        if bom_errors or route_errors:
            raise errors.ConflictError(msg='ECO_VALIDATION_FAILED', data=dict(
                bom=bom_errors, routing=[issue.model_dump() for issue in route_errors]))
        source_plan, target_plan = snapshot['source']['plan'], snapshot['target']['plan']
        if source_plan and source_plan['header']['status'] == 'ACTIVE' and not target_plan:
            raise errors.ConflictError(msg='ECO_ALLOCATION_PLAN_REQUIRED')
        if target_plan:
            if target_plan['header']['status'] != 'DRAFT':
                raise errors.ConflictError(msg='ECO_ALLOCATION_PLAN_INVALID')
            items = {row['id']: row for row in snapshot['target']['bom']['rows']}
            routes = {row['id'] for row in snapshot['target']['routing']['rows']}
            totals = {}
            for row in target_plan['rows']:
                if row['bom_item_id'] not in items or row['routing_operation_id'] not in routes or Decimal(row['quantity']) <= 0:
                    raise errors.ConflictError(msg='ECO_ALLOCATION_PLAN_INVALID')
                totals[row['bom_item_id']] = totals.get(row['bom_item_id'], Decimal('0')) + Decimal(row['quantity'])
            if any((not row['is_optional'] or key in totals) and totals.get(key, Decimal('0')) != Decimal(row['quantity'])
                   for key, row in items.items()):
                raise errors.ConflictError(msg='ECO_ALLOCATION_PLAN_INVALID')

    @staticmethod
    def impact_fact(kind, row):
        if kind == 'WORK_ORDER':
            snapshot = {key: getattr(row, key) for key in ('work_order_no', 'status', 'bom_id', 'routing_id',
                'bom_version_snapshot', 'routing_version_snapshot', 'planned_quantity', 'completed_quantity', 'scrap_quantity')}
        else:
            snapshot = {key: getattr(row, key) for key in ('planned_order_no', 'status', 'bom_id', 'quantity', 'release_date', 'due_date')}
        return dict(entity_type=kind, entity_id=row.id, snapshot=json.loads(EngineeringService.canonical(snapshot)))

    @staticmethod
    async def live_impacts(db, change, *, lock=False):
        wo_query = select(WorkOrder).where(WorkOrder.product_material_id == change.product_material_id,
            WorkOrder.deleted == 0, WorkOrder.status.in_(['DRAFT', 'RELEASED', 'IN_PROGRESS']),
            or_(WorkOrder.bom_id == change.source_bom_id, WorkOrder.routing_id == change.source_routing_id))
        plan_query = select(PlannedOrder).where(PlannedOrder.material_id == change.product_material_id,
            PlannedOrder.deleted == 0, PlannedOrder.status.in_(['PLANNED', 'FIRM']),
            PlannedOrder.order_type == 'PRODUCTION', PlannedOrder.bom_id == change.source_bom_id)
        wo_query, plan_query = wo_query.order_by(WorkOrder.id).limit(1001), plan_query.order_by(PlannedOrder.id).limit(1001)
        if lock:
            wo_query = wo_query.with_for_update(nowait=True).execution_options(populate_existing=True)
            plan_query = plan_query.with_for_update(nowait=True).execution_options(populate_existing=True)
        orders, plans = (await db.scalars(wo_query)).all(), (await db.scalars(plan_query)).all()
        if len(orders) + len(plans) > 1000:
            raise errors.ConflictError(msg='ECO_IMPACT_LIMIT')
        return [EngineeringService.impact_fact('WORK_ORDER', row) for row in orders] + [
            EngineeringService.impact_fact('PLANNED_ORDER', row) for row in plans]

    @staticmethod
    @engineering_conflicts
    async def action(db, change_id, action, obj):
        actor = EngineeringService.actor()
        if action not in ('submit', 'approve', 'reject', 'cancel', 'apply'):
            raise errors.RequestError(msg='ECO_INVALID_ACTION')
        fingerprint = EngineeringService.digest(dict(change_id=change_id, action=action, **obj.model_dump(mode='json')))
        change = await EngineeringService.model(db, change_id, lock=True)
        replay = await EngineeringService.replay(db, obj.idempotency_key, fingerprint)
        if replay:
            return replay
        if change.version != obj.expected_version:
            raise errors.ConflictError(msg='ECO_VERSION_CHANGED')
        allowed = dict(submit=['DRAFT'], approve=['SUBMITTED'], reject=['SUBMITTED'],
                       cancel=['DRAFT', 'SUBMITTED', 'APPROVED'], apply=['APPROVED'])
        if change.status not in allowed[action]:
            raise errors.ConflictError(msg='ECO_STATE_CONFLICT')
        await EngineeringService.require_policy(db, change.product_material_id)
        documents = await EngineeringService.documents(db, change)
        before = change.status
        payload = dict(reason=obj.reason, before=before)
        if action in ('submit', 'approve', 'apply'):
            await EngineeringService.current_source(db, change.product_material_id, documents[0], documents[1])
            snapshot = await EngineeringService.snapshot(db, documents)
            digest = EngineeringService.digest(snapshot)
            if action != 'submit' and digest != change.snapshot_hash:
                raise errors.ConflictError(msg='ECO_SNAPSHOT_CHANGED')
            await EngineeringService.validate_targets(db, documents, snapshot)
        if action == 'submit':
            change.snapshot, change.snapshot_hash = snapshot, digest
            change.status, change.submitted_by, change.submitted_at = 'SUBMITTED', actor, timezone.now()
            change.approved_by, change.approved_at = None, None
            payload.update(snapshot=snapshot, snapshot_hash=digest)
        elif action == 'approve':
            if actor in (change.submitted_by, change.created_by):
                raise errors.ForbiddenError(msg='ECO_SELF_APPROVAL_FORBIDDEN')
            change.status, change.approved_by, change.approved_at = 'APPROVED', actor, timezone.now()
            payload['snapshot_hash'] = change.snapshot_hash
        elif action == 'reject':
            change.status, change.snapshot, change.snapshot_hash = 'DRAFT', None, None
            change.submitted_by, change.submitted_at = None, None
            change.approved_by, change.approved_at = None, None
        elif action == 'cancel':
            for target in documents[2:]:
                target.status, target.is_default = 'INACTIVE', False
            target_plan = await db.scalar(
                select(OperationMaterialPlan).where(
                    OperationMaterialPlan.bom_id == documents[2].id,
                    OperationMaterialPlan.routing_id == documents[3].id,
                    OperationMaterialPlan.deleted == 0,
                ).with_for_update().execution_options(populate_existing=True)
            )
            if target_plan and target_plan.status != 'INACTIVE':
                target_plan.status = 'INACTIVE'
            change.status = 'CANCELLED'
        else:
            if timezone.now() < change.effective_at:
                raise errors.ConflictError(msg='ECO_NOT_DUE')
            impacts = await EngineeringService.live_impacts(db, change, lock=True)
            applied_at = timezone.now().replace(microsecond=0)
            for source in documents[:2]:
                source.is_default = False
            for target in documents[2:]:
                target.status, target.is_default, target.effective_from, target.effective_to = 'ACTIVE', True, applied_at, None
            target_plan = snapshot['target']['plan']
            if target_plan:
                plan = await db.get(OperationMaterialPlan, target_plan['header']['id']); plan.status = 'ACTIVE'
            change.status, change.applied_at = 'APPLIED', applied_at
            for fact in impacts:
                db.add(EngineeringImpact(change_id=change.id, **fact))
            payload.update(snapshot_hash=change.snapshot_hash, impact_count=len(impacts), applied_at=applied_at.isoformat())
        change.version += 1
        payload.update(after=change.status, version=change.version)
        EngineeringService.audit(db, change, action.upper(), obj.idempotency_key, fingerprint, payload, actor)
        await db.flush()
        return await EngineeringService.detail(db, change, current=True)

    @staticmethod
    async def impacts(db, change_id, page=1, size=20):
        await EngineeringService.model(db, change_id)
        condition = EngineeringImpact.change_id == change_id
        total = await db.scalar(select(func.count()).select_from(EngineeringImpact).where(condition))
        pending = await db.scalar(select(func.count()).select_from(EngineeringImpact).where(condition, EngineeringImpact.decision == 'PENDING'))
        rows = (await db.scalars(select(EngineeringImpact).where(condition).order_by(EngineeringImpact.id)
            .offset((page-1)*size).limit(size))).all()
        return EcoImpactPage(items=[EcoImpactDetail.model_validate(row) for row in rows], total=total or 0,
                             pending=pending or 0, page=page, size=size)

    @staticmethod
    async def preview(db, change_id, page=1, size=20):
        change = await EngineeringService.model(db, change_id)
        rows = await EngineeringService.live_impacts(db, change)
        return EcoPreviewPage(items=rows[(page-1)*size:page*size], total=len(rows), page=page, size=size)

    @staticmethod
    @engineering_conflicts
    async def confirm(db, change_id, impact_id, obj):
        actor = EngineeringService.actor()
        fingerprint = EngineeringService.digest(dict(action='CONFIRM', change_id=change_id, impact_id=impact_id,
            **obj.model_dump(mode='json')))
        change = await EngineeringService.model(db, change_id, lock=True)
        replay = await EngineeringService.replay(db, obj.idempotency_key, fingerprint)
        row = await db.scalar(select(EngineeringImpact).where(EngineeringImpact.id == impact_id,
            EngineeringImpact.change_id == change_id).with_for_update().execution_options(populate_existing=True))
        if not row:
            raise errors.NotFoundError(msg='ECO_IMPACT_NOT_FOUND')
        if replay:
            return EcoImpactDetail.model_validate(row)
        if change.status != 'APPLIED' or row.decision != 'PENDING':
            raise errors.ConflictError(msg='ECO_IMPACT_ALREADY_CONFIRMED')
        expected = 'KEEP_OLD' if row.entity_type == 'WORK_ORDER' else 'REPLAN_ACK'
        if obj.decision != expected:
            raise errors.RequestError(msg='ECO_IMPACT_DECISION_INVALID')
        row.decision, row.reason, row.confirmed_by, row.confirmed_at = obj.decision, obj.reason, actor, timezone.now()
        EngineeringService.audit(db, change, 'CONFIRM', obj.idempotency_key, fingerprint,
            dict(impact_id=row.id, decision=obj.decision, reason=obj.reason), actor)
        await db.flush()
        return EcoImpactDetail.model_validate(row)


engineering_service = EngineeringService()
