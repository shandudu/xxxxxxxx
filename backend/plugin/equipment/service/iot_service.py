"""IoT device/scale ingestion adapter with idempotency, replay, counter-reset/out-of-order detection, and OEE reconciliation."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.equipment.model.equipment import Equipment
from backend.plugin.equipment.model.iot import IotDeviceEndpoint, IotOeeReconciliation, IotRawEvent
from backend.plugin.equipment.schema.iot import (
    ConfirmOeeReconciliationInput,
    CreateIotEndpointInput,
    CreateOeeReconciliationInput,
    IngestIotEventInput,
    IotEndpointDetail,
    IotOeeReconciliationDetail,
    IotRawEventDetail,
)
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')
ZERO = Decimal('0')


def _q6(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.now().tzinfo)
    return dt


class IotDeviceService:
    @staticmethod
    def _operator_id() -> int | None:
        try:
            uid = ctx.user_id
            return int(uid) if uid is not None else None
        except (AttributeError, ContextDoesNotExistError, LookupError, TypeError, ValueError):
            return None

    @staticmethod
    def _doc_no(prefix: str) -> str:
        return f'{prefix}-{timezone.now():%Y%m%d%H%M%S}-{uuid4().hex[:6].upper()}'

    @staticmethod
    def _extract_payload(
        endpoint: IotDeviceEndpoint, payload: dict, explicit_event_type: str | None
    ) -> tuple[str, Decimal, str]:
        mapping = endpoint.field_mapping or {}
        value_key = str(mapping.get('value_key') or 'value')
        event_type_key = str(mapping.get('event_type_key') or 'event_type')
        unit_key = str(mapping.get('unit_key') or 'unit')

        ev_type = (explicit_event_type or str(payload.get(event_type_key) or '')).upper()
        if not ev_type:
            ev_type = 'WEIGHT' if endpoint.device_type == 'ELECTRONIC_SCALE' else 'COUNT'

        raw_val = payload.get(value_key, 0)
        try:
            mapped_value = _q6(Decimal(str(raw_val)) * Decimal(str(endpoint.scale_factor)))
        except Exception as exc:
            raise errors.RequestError(msg=f'IOT_PAYLOAD_VALUE_INVALID: {exc}') from exc

        default_unit = 'kg' if ev_type == 'WEIGHT' else ('min' if ev_type == 'DOWNTIME' else 'PCS')
        unit = str(payload.get(unit_key) or default_unit)[:30]
        return ev_type, mapped_value, unit

    @staticmethod
    async def list_endpoints(db: AsyncSession, equipment_id: int | None = None) -> list[IotEndpointDetail]:
        stmt = select(IotDeviceEndpoint).where(IotDeviceEndpoint.deleted == 0)
        if equipment_id is not None:
            stmt = stmt.where(IotDeviceEndpoint.equipment_id == equipment_id)
        rows = (await db.scalars(stmt.order_by(IotDeviceEndpoint.id.desc()))).all()
        return [IotEndpointDetail.model_validate(r) for r in rows]

    @staticmethod
    async def create_endpoint(db: AsyncSession, obj: CreateIotEndpointInput) -> IotEndpointDetail:
        eq = await db.scalar(select(Equipment).where(Equipment.id == obj.equipment_id, Equipment.deleted == 0))
        if not eq:
            raise errors.NotFoundError(msg='EQUIPMENT_NOT_FOUND')
        code = (obj.endpoint_code or IotDeviceService._doc_no('IOT')).upper()
        exists = await db.scalar(
            select(IotDeviceEndpoint.id).where(
                IotDeviceEndpoint.endpoint_code == code, IotDeviceEndpoint.deleted == 0
            )
        )
        if exists:
            raise errors.ConflictError(msg='IOT_ENDPOINT_CODE_EXISTS')
        ep = IotDeviceEndpoint(
            endpoint_code=code,
            endpoint_name=obj.endpoint_name.strip(),
            equipment_id=eq.id,
            device_type=obj.device_type,
            protocol=obj.protocol,
            counter_mode=obj.counter_mode,
            scale_factor=_q6(obj.scale_factor),
            field_mapping=obj.field_mapping or {'value_key': 'value', 'event_type_key': 'event_type', 'unit_key': 'unit'},
            status='ACTIVE',
            remark=obj.remark,
        )
        db.add(ep)
        await db.flush()
        return IotEndpointDetail.model_validate(ep)

    @staticmethod
    async def ingest_event(db: AsyncSession, obj: IngestIotEventInput) -> IotRawEventDetail:
        ep = await db.scalar(
            select(IotDeviceEndpoint)
            .where(IotDeviceEndpoint.id == obj.endpoint_id, IotDeviceEndpoint.deleted == 0)
            .with_for_update()
        )
        if not ep:
            raise errors.NotFoundError(msg='IOT_ENDPOINT_NOT_FOUND')
        if ep.status != 'ACTIVE':
            raise errors.ConflictError(msg='IOT_ENDPOINT_DISABLED')

        src_id = obj.source_event_id.strip()
        existing = await db.scalar(
            select(IotRawEvent).where(
                IotRawEvent.endpoint_id == ep.id,
                IotRawEvent.source_event_id == src_id,
                IotRawEvent.deleted == 0,
            )
        )
        if existing:
            detail = IotRawEventDetail.model_validate(existing)
            detail.duplicate_ignored = True
            return detail

        received_time = timezone.now()
        device_time = _as_aware(obj.device_time) or received_time
        ev_type, mapped_value, unit = IotDeviceService._extract_payload(ep, obj.raw_payload, obj.event_type)

        # Out-of-order detection
        max_prev_time = await db.scalar(
            select(func.max(IotRawEvent.device_time)).where(
                IotRawEvent.endpoint_id == ep.id, IotRawEvent.deleted == 0
            )
        )
        max_prev_aware = _as_aware(max_prev_time)
        out_of_order = max_prev_aware is not None and device_time < max_prev_aware
        late_arrival = (received_time - device_time) > timedelta(seconds=60)

        # Cumulative counter delta & counter-reset handling
        counter_reset_detected = ev_type == 'COUNTER_RESET'
        delta_value = mapped_value
        if ev_type == 'COUNT' and ep.counter_mode == 'CUMULATIVE':
            prev_count_ev = await db.scalar(
                select(IotRawEvent)
                .where(
                    IotRawEvent.endpoint_id == ep.id,
                    IotRawEvent.event_type == 'COUNT',
                    IotRawEvent.device_time <= device_time,
                    IotRawEvent.deleted == 0,
                )
                .order_by(IotRawEvent.device_time.desc(), IotRawEvent.id.desc())
                .limit(1)
            )
            if prev_count_ev is not None:
                prev_val = Decimal(str(prev_count_ev.mapped_value))
                if mapped_value < prev_val:
                    counter_reset_detected = True
                    delta_value = mapped_value  # counter restarted from 0
                else:
                    delta_value = _q6(mapped_value - prev_val)

        ev = IotRawEvent(
            endpoint_id=ep.id,
            equipment_id=ep.equipment_id,
            source_event_id=src_id,
            event_type=ev_type,
            device_time=device_time,
            received_time=received_time,
            raw_payload=dict(obj.raw_payload),
            mapped_value=mapped_value,
            delta_value=delta_value,
            unit=unit,
            work_order_id=obj.work_order_id,
            out_of_order=out_of_order,
            late_arrival=late_arrival,
            counter_reset_detected=counter_reset_detected,
            replay_count=0,
            status='PROCESSED',
        )
        db.add(ev)
        await db.flush()
        if out_of_order and ep.counter_mode == 'CUMULATIVE' and ev_type == 'COUNT':
            await IotDeviceService._recompute_cumulative_deltas(db, ep)
        if ev_type == 'COUNT' and Decimal(str(ev.delta_value)) > 0:
            try:
                from backend.plugin.production.service.feeding_service import feeding_service

                if hasattr(db, 'begin_nested'):
                    async with db.begin_nested():
                        await feeding_service.on_iot_count_pulse(
                            db,
                            equipment_id=ep.equipment_id,
                            delta_value=Decimal(str(ev.delta_value)),
                            work_order_id=obj.work_order_id,
                        )
                else:
                    await feeding_service.on_iot_count_pulse(
                        db,
                        equipment_id=ep.equipment_id,
                        delta_value=Decimal(str(ev.delta_value)),
                        work_order_id=obj.work_order_id,
                    )
            except Exception:
                # Never let low-stock alerting crash or roll back raw IoT event ingestion.
                pass
        return IotRawEventDetail.model_validate(ev)

    @staticmethod
    async def _recompute_cumulative_deltas(db: AsyncSession, ep: IotDeviceEndpoint) -> None:
        rows = list(
            (
                await db.scalars(
                    select(IotRawEvent)
                    .where(
                        IotRawEvent.endpoint_id == ep.id,
                        IotRawEvent.event_type == 'COUNT',
                        IotRawEvent.deleted == 0,
                    )
                    .order_by(IotRawEvent.device_time.asc(), IotRawEvent.id.asc())
                    .with_for_update()
                )
            ).all()
        )
        prev_val: Decimal | None = None
        for r in rows:
            cur_val = _q6(Decimal(str(r.mapped_value)))
            if prev_val is None:
                r.delta_value = cur_val
                r.counter_reset_detected = False
            elif cur_val < prev_val:
                r.delta_value = cur_val
                r.counter_reset_detected = True
            else:
                r.delta_value = _q6(cur_val - prev_val)
                r.counter_reset_detected = False
            prev_val = cur_val
        await db.flush()

    @staticmethod
    async def replay_event(db: AsyncSession, event_id: int) -> IotRawEventDetail:
        ev = await db.scalar(
            select(IotRawEvent).where(IotRawEvent.id == event_id, IotRawEvent.deleted == 0).with_for_update()
        )
        if not ev:
            raise errors.NotFoundError(msg='IOT_EVENT_NOT_FOUND')
        ep = await db.scalar(
            select(IotDeviceEndpoint).where(IotDeviceEndpoint.id == ev.endpoint_id, IotDeviceEndpoint.deleted == 0)
        )
        if not ep:
            raise errors.NotFoundError(msg='IOT_ENDPOINT_NOT_FOUND')

        ev_type, mapped_value, unit = IotDeviceService._extract_payload(ep, ev.raw_payload, ev.event_type)
        ev.event_type = ev_type
        ev.mapped_value = mapped_value
        if ep.counter_mode != 'CUMULATIVE' or ev_type != 'COUNT':
            ev.delta_value = mapped_value
        ev.unit = unit
        ev.replay_count += 1
        ev.status = 'REPLAYED'
        await db.flush()
        if ep.counter_mode == 'CUMULATIVE' and ev_type == 'COUNT':
            await IotDeviceService._recompute_cumulative_deltas(db, ep)
        return IotRawEventDetail.model_validate(ev)

    @staticmethod
    async def list_events(
        db: AsyncSession, endpoint_id: int | None = None, work_order_id: int | None = None
    ) -> list[IotRawEventDetail]:
        stmt = select(IotRawEvent).where(IotRawEvent.deleted == 0)
        if endpoint_id is not None:
            stmt = stmt.where(IotRawEvent.endpoint_id == endpoint_id)
        if work_order_id is not None:
            stmt = stmt.where(IotRawEvent.work_order_id == work_order_id)
        rows = (await db.scalars(stmt.order_by(IotRawEvent.device_time.desc(), IotRawEvent.id.desc()))).all()
        return [IotRawEventDetail.model_validate(r) for r in rows]

    @staticmethod
    async def create_oee_reconciliation(
        db: AsyncSession, obj: CreateOeeReconciliationInput
    ) -> IotOeeReconciliationDetail:
        from backend.plugin.production.model.production import ProductionReport, WorkOrder

        eq = await db.scalar(select(Equipment).where(Equipment.id == obj.equipment_id, Equipment.deleted == 0))
        if not eq:
            raise errors.NotFoundError(msg='EQUIPMENT_NOT_FOUND')
        wo = await db.scalar(select(WorkOrder).where(WorkOrder.id == obj.work_order_id, WorkOrder.deleted == 0))
        if not wo:
            raise errors.NotFoundError(msg='WORK_ORDER_NOT_FOUND')
        p_start = _as_aware(obj.period_start)
        p_end = _as_aware(obj.period_end)
        if p_start >= p_end:
            raise errors.RequestError(msg='IOT_RECONCILE_PERIOD_INVALID')

        events = list(
            (
                await db.scalars(
                    select(IotRawEvent).where(
                        IotRawEvent.equipment_id == eq.id,
                        IotRawEvent.device_time >= p_start,
                        IotRawEvent.device_time <= p_end,
                        IotRawEvent.deleted == 0,
                    )
                )
            ).all()
        )
        # Filter to events either bound to this work order or unbound on this equipment in the time window
        scoped_events = [e for e in events if e.work_order_id in (None, wo.id)]
        device_count = _q6(sum((Decimal(str(e.delta_value)) for e in scoped_events if e.event_type == 'COUNT'), ZERO))
        device_weight = _q6(sum((Decimal(str(e.mapped_value)) for e in scoped_events if e.event_type == 'WEIGHT'), ZERO))
        device_downtime = _q6(
            sum((Decimal(str(e.mapped_value)) for e in scoped_events if e.event_type == 'DOWNTIME'), ZERO)
        )
        reset_cnt = sum(1 for e in scoped_events if e.counter_reset_detected)
        ooo_cnt = sum(1 for e in scoped_events if e.out_of_order)
        late_cnt = sum(1 for e in scoped_events if e.late_arrival)

        reports = list(
            (
                await db.scalars(
                    select(ProductionReport).where(
                        ProductionReport.work_order_id == wo.id,
                        ProductionReport.created_time >= p_start,
                        ProductionReport.created_time <= p_end,
                        ProductionReport.deleted == 0,
                    )
                )
            ).all()
        )
        manual_good = _q6(sum((Decimal(str(r.good_quantity)) for r in reports), ZERO))
        manual_scrap = _q6(sum((Decimal(str(r.scrap_quantity)) for r in reports), ZERO))
        variance = _q6(device_count - (manual_good + manual_scrap))

        rec = IotOeeReconciliation(
            reconcile_no=IotDeviceService._doc_no('IOTREC'),
            equipment_id=eq.id,
            work_order_id=wo.id,
            period_start=p_start,
            period_end=p_end,
            device_raw_count=device_count,
            device_weight_total=device_weight,
            device_downtime_minutes=device_downtime,
            counter_reset_count=reset_cnt,
            out_of_order_count=ooo_cnt,
            late_arrival_count=late_cnt,
            manual_good_quantity=manual_good,
            manual_scrap_quantity=manual_scrap,
            variance_quantity=variance,
            status='PENDING_REVIEW',
        )
        db.add(rec)
        await db.flush()
        return IotOeeReconciliationDetail.model_validate(rec)

    @staticmethod
    async def confirm_oee_reconciliation(
        db: AsyncSession, rec_id: int, obj: ConfirmOeeReconciliationInput
    ) -> IotOeeReconciliationDetail:
        rec = await db.scalar(
            select(IotOeeReconciliation)
            .where(IotOeeReconciliation.id == rec_id, IotOeeReconciliation.deleted == 0)
            .with_for_update()
        )
        if not rec:
            raise errors.NotFoundError(msg='IOT_RECONCILIATION_NOT_FOUND')
        reason = (obj.reconciliation_reason or '').strip()
        if Decimal(str(rec.variance_quantity)) != ZERO and len(reason) < 2:
            raise errors.RequestError(msg='IOT_RECONCILE_REASON_REQUIRED')
        rec.reconciliation_reason = reason or '设备计数与人工报工一致'
        rec.status = 'RECONCILED' if Decimal(str(rec.variance_quantity)) == ZERO else 'DISCREPANCY_EXPLAINED'
        rec.reconciled_by = IotDeviceService._operator_id()
        rec.reconciled_at = timezone.now()
        await db.flush()
        return IotOeeReconciliationDetail.model_validate(rec)

    @staticmethod
    async def list_reconciliations(db: AsyncSession) -> list[IotOeeReconciliationDetail]:
        rows = (
            await db.scalars(
                select(IotOeeReconciliation)
                .where(IotOeeReconciliation.deleted == 0)
                .order_by(IotOeeReconciliation.id.desc())
            )
        ).all()
        return [IotOeeReconciliationDetail.model_validate(r) for r in rows]


iot_device_service = IotDeviceService()
