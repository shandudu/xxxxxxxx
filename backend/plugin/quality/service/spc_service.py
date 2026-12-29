"""IPQC control plans, time-series subgroup sampling, Shewhart Xbar-R / I-MR SPC calculations, and Andon linkage."""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette_context.errors import ContextDoesNotExistError

from backend.common.context import ctx
from backend.common.exception import errors
from backend.plugin.material.model import Material
from backend.plugin.quality.model.spc import (
    SpcAlert,
    SpcControlPlan,
    SpcSampleReading,
    SpcSubgroup,
)
from backend.plugin.quality.schema.spc import (
    CreateSpcControlPlanInput,
    RecordSpcSubgroupInput,
    ResolveSpcAlertInput,
    SpcAlertDetail,
    SpcAnalysisReport,
    SpcControlPlanDetail,
    SpcSampleReadingDetail,
    SpcSubgroupDetail,
)
from backend.utils.timezone import timezone

Q6 = Decimal('0.000001')
Q4 = Decimal('0.0001')

# Standard Shewhart control chart constants for subgroup size n = 2..10
_A2 = {
    2: Decimal('1.880'),
    3: Decimal('1.023'),
    4: Decimal('0.729'),
    5: Decimal('0.577'),
    6: Decimal('0.483'),
    7: Decimal('0.419'),
    8: Decimal('0.373'),
    9: Decimal('0.337'),
    10: Decimal('0.308'),
}
_D3 = {
    2: Decimal('0'),
    3: Decimal('0'),
    4: Decimal('0'),
    5: Decimal('0'),
    6: Decimal('0'),
    7: Decimal('0.076'),
    8: Decimal('0.136'),
    9: Decimal('0.184'),
    10: Decimal('0.223'),
}
_D4 = {
    2: Decimal('3.267'),
    3: Decimal('2.574'),
    4: Decimal('2.282'),
    5: Decimal('2.114'),
    6: Decimal('2.004'),
    7: Decimal('1.924'),
    8: Decimal('1.864'),
    9: Decimal('1.816'),
    10: Decimal('1.777'),
}
_d2 = {
    1: Decimal('1.128'),
    2: Decimal('1.128'),
    3: Decimal('1.693'),
    4: Decimal('2.059'),
    5: Decimal('2.326'),
    6: Decimal('2.534'),
    7: Decimal('2.704'),
    8: Decimal('2.847'),
    9: Decimal('2.970'),
    10: Decimal('3.078'),
}
_E2_IMR = Decimal('2.660')
_D4_IMR = Decimal('3.267')


def _q6(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q6, rounding=ROUND_HALF_UP)


def _q4(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q4, rounding=ROUND_HALF_UP)


class SpcService:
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
    async def _require_plan(db: AsyncSession, plan_id: int, *, lock: bool = False) -> SpcControlPlan:
        stmt = select(SpcControlPlan).where(SpcControlPlan.id == plan_id, SpcControlPlan.deleted == 0)
        if lock:
            stmt = stmt.with_for_update()
        plan = await db.scalar(stmt)
        if not plan:
            raise errors.NotFoundError(msg='SPC_CONTROL_PLAN_NOT_FOUND')
        return plan

    @staticmethod
    async def list_plans(db: AsyncSession, material_id: int | None = None) -> list[SpcControlPlanDetail]:
        stmt = select(SpcControlPlan).where(SpcControlPlan.deleted == 0)
        if material_id is not None:
            stmt = stmt.where(SpcControlPlan.material_id == material_id)
        rows = (await db.scalars(stmt.order_by(SpcControlPlan.id.desc()))).all()
        return [SpcControlPlanDetail.model_validate(r) for r in rows]

    @staticmethod
    async def create_plan(db: AsyncSession, obj: CreateSpcControlPlanInput) -> SpcControlPlanDetail:
        mat = await db.scalar(select(Material).where(Material.id == obj.material_id, Material.deleted == 0))
        if not mat:
            raise errors.NotFoundError(msg='MATERIAL_NOT_FOUND')
        if obj.chart_type == 'XBAR_R' and not (2 <= obj.subgroup_size <= 10):
            raise errors.RequestError(msg='SPC_XBAR_R_SUBGROUP_SIZE_RANGE_2_10')
        if obj.chart_type == 'I_MR' and obj.subgroup_size != 1:
            raise errors.RequestError(msg='SPC_IMR_SUBGROUP_SIZE_MUST_BE_1')
        if obj.usl is not None and obj.lsl is not None and obj.usl <= obj.lsl:
            raise errors.RequestError(msg='SPC_USL_MUST_EXCEED_LSL')

        code = (obj.plan_code or SpcService._doc_no('SPC')).upper()
        exists = await db.scalar(
            select(SpcControlPlan.id).where(SpcControlPlan.plan_code == code, SpcControlPlan.deleted == 0)
        )
        if exists:
            raise errors.ConflictError(msg='SPC_PLAN_CODE_EXISTS')

        plan = SpcControlPlan(
            plan_code=code,
            plan_name=obj.plan_name.strip(),
            material_id=mat.id,
            characteristic_name=obj.characteristic_name.strip(),
            unit=obj.unit.strip(),
            chart_type=obj.chart_type,
            subgroup_size=obj.subgroup_size,
            sampling_interval_minutes=obj.sampling_interval_minutes,
            min_subgroups_for_capability=obj.min_subgroups_for_capability,
            operation_id=obj.operation_id,
            equipment_id=obj.equipment_id,
            usl=_q6(obj.usl) if obj.usl is not None else None,
            lsl=_q6(obj.lsl) if obj.lsl is not None else None,
            target_value=_q6(obj.target_value) if obj.target_value is not None else None,
            auto_trigger_andon=obj.auto_trigger_andon,
            status='ACTIVE',
            remark=obj.remark,
        )
        plan.created_by = SpcService._operator_id()
        db.add(plan)
        await db.flush()
        return SpcControlPlanDetail.model_validate(plan)

    @staticmethod
    def _compute_stats(
        plan: SpcControlPlan,
        subgroups: list[SpcSubgroup],
        all_readings: list[Decimal],
    ) -> dict:
        k = len(subgroups)
        if k == 0:
            return {
                'x_double_bar': None,
                'r_bar': None,
                'ucl_x': plan.ucl_x,
                'cl_x': plan.cl_x,
                'lcl_x': plan.lcl_x,
                'ucl_r': plan.ucl_r,
                'cl_r': plan.cl_r,
                'lcl_r': plan.lcl_r,
                'sigma_within': None,
                'sigma_overall': None,
            }

        x_double_bar = _q6(sum((Decimal(str(sg.x_bar)) for sg in subgroups), Decimal('0')) / Decimal(k))
        if plan.chart_type == 'I_MR':
            mr_vals = [Decimal(str(sg.r_value)) for sg in subgroups[1:]]
            r_bar = _q6(sum(mr_vals, Decimal('0')) / Decimal(len(mr_vals))) if mr_vals else Decimal('0')
            calc_ucl_x = _q6(x_double_bar + _E2_IMR * r_bar)
            calc_lcl_x = _q6(x_double_bar - _E2_IMR * r_bar)
            calc_ucl_r = _q6(_D4_IMR * r_bar)
            calc_lcl_r = Decimal('0.000000')
            d2 = _d2[1]
        else:
            n = plan.subgroup_size
            r_bar = _q6(sum((Decimal(str(sg.r_value)) for sg in subgroups), Decimal('0')) / Decimal(k))
            calc_ucl_x = _q6(x_double_bar + _A2[n] * r_bar)
            calc_lcl_x = _q6(x_double_bar - _A2[n] * r_bar)
            calc_ucl_r = _q6(_D4[n] * r_bar)
            calc_lcl_r = _q6(_D3[n] * r_bar)
            d2 = _d2[n]

        sigma_within = _q6(r_bar / d2) if r_bar > Decimal('0') else Decimal('0.000000')
        sigma_overall = Decimal('0.000000')
        if len(all_readings) > 1:
            mean_all = sum(all_readings, Decimal('0')) / Decimal(len(all_readings))
            var_sum = sum(((v - mean_all) ** 2 for v in all_readings), Decimal('0'))
            sigma_overall = _q6(math.sqrt(float(var_sum / Decimal(len(all_readings) - 1))))

        if plan.limits_locked and plan.ucl_x is not None and plan.cl_x is not None and plan.lcl_x is not None:
            ucl_x, cl_x, lcl_x = plan.ucl_x, plan.cl_x, plan.lcl_x
            ucl_r, cl_r, lcl_r = plan.ucl_r, plan.cl_r, plan.lcl_r
        else:
            ucl_x, cl_x, lcl_x = calc_ucl_x, x_double_bar, calc_lcl_x
            ucl_r, cl_r, lcl_r = calc_ucl_r, r_bar, calc_lcl_r

        return {
            'x_double_bar': x_double_bar,
            'r_bar': r_bar,
            'ucl_x': ucl_x,
            'cl_x': cl_x,
            'lcl_x': lcl_x,
            'ucl_r': ucl_r,
            'cl_r': cl_r,
            'lcl_r': lcl_r,
            'sigma_within': sigma_within,
            'sigma_overall': sigma_overall,
        }

    @staticmethod
    def _evaluate_subgroup_rules(
        plan: SpcControlPlan,
        subgroups: list[SpcSubgroup],
        current: SpcSubgroup,
        stats: dict,
    ) -> list[str]:
        rules: list[str] = []
        if current.spec_violation:
            rules.append('SPEC_OUT_OF_TOLERANCE')

        has_limits = (
            plan.limits_locked
            or len(subgroups) >= plan.min_subgroups_for_capability
        ) and stats['ucl_x'] is not None
        if not has_limits:
            return rules

        xb = Decimal(str(current.x_bar))
        rv = Decimal(str(current.r_value))
        if xb > Decimal(str(stats['ucl_x'])):
            rules.append('WE1_BEYOND_UCL_X')
        if xb < Decimal(str(stats['lcl_x'])):
            rules.append('WE1_BEYOND_LCL_X')
        if stats['ucl_r'] is not None and rv > Decimal(str(stats['ucl_r'])):
            rules.append('WE1_BEYOND_UCL_R')
        if (
            stats.get('lcl_r') is not None
            and Decimal(str(stats['lcl_r'])) > Decimal('0')
            and rv < Decimal(str(stats['lcl_r']))
        ):
            rules.append('WE1_BEYOND_LCL_R')

        # Western Electric Rule 4: 8 consecutive points strictly on same side of CL
        if len(subgroups) >= 8 and stats['cl_x'] is not None:
            cl = Decimal(str(stats['cl_x']))
            last8 = [Decimal(str(sg.x_bar)) for sg in subgroups[-8:]]
            if all(v > cl for v in last8) or all(v < cl for v in last8):
                rules.append('WE4_RUN_8_SAME_SIDE')
        return rules

    @staticmethod
    async def record_subgroup(
        db: AsyncSession, plan_id: int, obj: RecordSpcSubgroupInput
    ) -> SpcSubgroupDetail:
        plan = await SpcService._require_plan(db, plan_id, lock=True)
        if plan.status != 'ACTIVE':
            raise errors.ConflictError(msg='SPC_CONTROL_PLAN_NOT_ACTIVE')
        if len(obj.readings) != plan.subgroup_size:
            raise errors.RequestError(msg='SPC_SUBGROUP_SIZE_MISMATCH')

        vals = [_q6(v) for v in obj.readings]
        prior = list(
            (
                await db.scalars(
                    select(SpcSubgroup)
                    .where(SpcSubgroup.control_plan_id == plan.id, SpcSubgroup.deleted == 0)
                    .order_by(SpcSubgroup.subgroup_no)
                )
            ).all()
        )
        next_no = (prior[-1].subgroup_no + 1) if prior else 1
        x_bar = _q6(sum(vals, Decimal('0')) / Decimal(len(vals)))
        if plan.chart_type == 'I_MR':
            r_value = _q6(abs(vals[0] - Decimal(str(prior[-1].x_bar)))) if prior else Decimal('0.000000')
            std_dev = Decimal('0.000000')
        else:
            r_value = _q6(max(vals) - min(vals))
            if len(vals) > 1:
                var = sum(((v - x_bar) ** 2 for v in vals), Decimal('0')) / Decimal(len(vals) - 1)
                std_dev = _q6(math.sqrt(float(var)))
            else:
                std_dev = Decimal('0.000000')

        oos_flags: list[bool] = []
        for v in vals:
            out = False
            if plan.usl is not None and v > Decimal(str(plan.usl)):
                out = True
            if plan.lsl is not None and v < Decimal(str(plan.lsl)):
                out = True
            oos_flags.append(out)
        spec_violation = any(oos_flags)

        sg = SpcSubgroup(
            control_plan_id=plan.id,
            subgroup_no=next_no,
            sampled_at=obj.sampled_at or timezone.now(),
            sample_size=len(vals),
            x_bar=x_bar,
            r_value=r_value,
            std_dev=std_dev,
            work_order_id=obj.work_order_id,
            equipment_id=obj.equipment_id or plan.equipment_id,
            spec_violation=spec_violation,
            inspector_id=SpcService._operator_id(),
            remark=obj.remark,
        )
        db.add(sg)
        await db.flush()

        reading_rows: list[SpcSampleReading] = []
        for idx, (v, oos) in enumerate(zip(vals, oos_flags), start=1):
            rrow = SpcSampleReading(subgroup_id=sg.id, sample_index=idx, measured_value=v, out_of_spec=oos)
            db.add(rrow)
            reading_rows.append(rrow)
        await db.flush()

        all_sgs = [*prior, sg]
        # Evaluate current subgroup against prior limits (when unlocked & enough prior subgroups exist)
        # so an extreme outlier spike cannot widen its own UCL and mask itself.
        eval_stats = None
        if not plan.limits_locked and len(prior) >= plan.min_subgroups_for_capability:
            prior_vals = list(
                (
                    await db.scalars(
                        select(SpcSampleReading.measured_value).where(
                            SpcSampleReading.subgroup_id.in_([s.id for s in prior]),
                            SpcSampleReading.deleted == 0,
                        )
                    )
                ).all()
            )
            eval_stats = SpcService._compute_stats(plan, prior, [Decimal(str(x)) for x in prior_vals])
        all_reading_vals = list(
            (
                await db.scalars(
                    select(SpcSampleReading.measured_value).where(
                        SpcSampleReading.subgroup_id.in_([s.id for s in all_sgs]),
                        SpcSampleReading.deleted == 0,
                    )
                )
            ).all()
        )
        stats = SpcService._compute_stats(plan, all_sgs, [Decimal(str(x)) for x in all_reading_vals])
        violated = SpcService._evaluate_subgroup_rules(plan, all_sgs, sg, eval_stats or stats)
        if not plan.limits_locked and len(all_sgs) >= plan.min_subgroups_for_capability:
            plan.ucl_x, plan.cl_x, plan.lcl_x = stats['ucl_x'], stats['cl_x'], stats['lcl_x']
            plan.ucl_r, plan.cl_r, plan.lcl_r = stats['ucl_r'], stats['cl_r'], stats['lcl_r']
            plan.sigma_within, plan.sigma_overall = stats['sigma_within'], stats['sigma_overall']
        if violated:
            sg.ooc_status = 'OUT_OF_CONTROL'
            sg.violated_rules = ','.join(violated)
            andon_id: int | None = None
            if plan.auto_trigger_andon:
                try:
                    from backend.plugin.production.enums import AndonEventType, AndonPriority, AndonStatus
                    from backend.plugin.production.model.andon import ProductionAndonEvent
                    from backend.plugin.production.schema.production import CreateAndonEvent
                    from backend.plugin.production.service.andon_service import andon_service

                    existing_andon_id = await db.scalar(
                        select(ProductionAndonEvent.id).where(
                            ProductionAndonEvent.event_type == AndonEventType.QUALITY,
                            ProductionAndonEvent.work_order_id == sg.work_order_id,
                            ProductionAndonEvent.equipment_id == sg.equipment_id,
                            ProductionAndonEvent.material_id == plan.material_id,
                            ProductionAndonEvent.status.in_(
                                [AndonStatus.OPEN, AndonStatus.ACKNOWLEDGED, AndonStatus.IN_PROGRESS]
                            ),
                            ProductionAndonEvent.deleted == 0,
                        )
                    )
                    if existing_andon_id:
                        andon_id = int(existing_andon_id)
                    elif hasattr(db, 'begin_nested'):
                        async with db.begin_nested():
                            andon = await andon_service.create(
                                db,
                                CreateAndonEvent(
                                    event_type=AndonEventType.QUALITY,
                                    title=f'SPC 异常告警: {plan.plan_code} #{sg.subgroup_no} ({sg.violated_rules})',
                                    description=f'特性 {plan.characteristic_name} 子组 #{sg.subgroup_no} Xbar={sg.x_bar}, R={sg.r_value}, 触发规则: {sg.violated_rules}',
                                    priority=AndonPriority.HIGH,
                                    work_order_id=sg.work_order_id,
                                    equipment_id=sg.equipment_id,
                                    material_id=plan.material_id,
                                ),
                            )
                            andon_id = andon.id
                    else:
                        andon = await andon_service.create(
                            db,
                            CreateAndonEvent(
                                event_type=AndonEventType.QUALITY,
                                title=f'SPC 异常告警: {plan.plan_code} #{sg.subgroup_no} ({sg.violated_rules})',
                                description=f'特性 {plan.characteristic_name} 子组 #{sg.subgroup_no} Xbar={sg.x_bar}, R={sg.r_value}, 触发规则: {sg.violated_rules}',
                                priority=AndonPriority.HIGH,
                                work_order_id=sg.work_order_id,
                                equipment_id=sg.equipment_id,
                                material_id=plan.material_id,
                            ),
                        )
                        andon_id = andon.id
                except Exception:
                    pass
            db.add(
                SpcAlert(
                    alert_no=SpcService._doc_no('SPCA'),
                    control_plan_id=plan.id,
                    subgroup_id=sg.id,
                    rule_code=sg.violated_rules,
                    severity='CRITICAL' if spec_violation else 'HIGH',
                    status='OPEN',
                    andon_event_id=andon_id,
                )
            )
        elif plan.limits_locked or len(all_sgs) >= plan.min_subgroups_for_capability:
            sg.ooc_status = 'IN_CONTROL'
        else:
            sg.ooc_status = 'INSUFFICIENT_DATA'

        await db.flush()
        detail = SpcSubgroupDetail.model_validate(sg)
        detail.readings = [SpcSampleReadingDetail.model_validate(r) for r in reading_rows]
        return detail

    @staticmethod
    async def lock_control_limits(db: AsyncSession, plan_id: int) -> SpcControlPlanDetail:
        plan = await SpcService._require_plan(db, plan_id, lock=True)
        subgroups = list(
            (
                await db.scalars(
                    select(SpcSubgroup)
                    .where(SpcSubgroup.control_plan_id == plan.id, SpcSubgroup.deleted == 0)
                    .order_by(SpcSubgroup.subgroup_no)
                )
            ).all()
        )
        if len(subgroups) < plan.min_subgroups_for_capability:
            raise errors.ConflictError(msg='SPC_INSUFFICIENT_SUBGROUPS_TO_LOCK')
        reading_vals = list(
            (
                await db.scalars(
                    select(SpcSampleReading.measured_value).where(
                        SpcSampleReading.subgroup_id.in_([s.id for s in subgroups]),
                        SpcSampleReading.deleted == 0,
                    )
                )
            ).all()
        )
        stats = SpcService._compute_stats(plan, subgroups, [Decimal(str(x)) for x in reading_vals])
        plan.ucl_x, plan.cl_x, plan.lcl_x = stats['ucl_x'], stats['cl_x'], stats['lcl_x']
        plan.ucl_r, plan.cl_r, plan.lcl_r = stats['ucl_r'], stats['cl_r'], stats['lcl_r']
        plan.sigma_within, plan.sigma_overall = stats['sigma_within'], stats['sigma_overall']
        plan.limits_locked = True
        await db.flush()
        return SpcControlPlanDetail.model_validate(plan)

    @staticmethod
    async def analyze_plan(db: AsyncSession, plan_id: int) -> SpcAnalysisReport:
        plan = await SpcService._require_plan(db, plan_id)
        subgroups = list(
            (
                await db.scalars(
                    select(SpcSubgroup)
                    .where(SpcSubgroup.control_plan_id == plan.id, SpcSubgroup.deleted == 0)
                    .order_by(SpcSubgroup.subgroup_no)
                )
            ).all()
        )
        sg_ids = [s.id for s in subgroups]
        readings_by_sg: dict[int, list[SpcSampleReading]] = {}
        all_reading_vals: list[Decimal] = []
        if sg_ids:
            for r in (
                await db.scalars(
                    select(SpcSampleReading)
                    .where(SpcSampleReading.subgroup_id.in_(sg_ids), SpcSampleReading.deleted == 0)
                    .order_by(SpcSampleReading.sample_index)
                )
            ).all():
                readings_by_sg.setdefault(r.subgroup_id, []).append(r)
                all_reading_vals.append(Decimal(str(r.measured_value)))

        alerts = list(
            (
                await db.scalars(
                    select(SpcAlert)
                    .where(SpcAlert.control_plan_id == plan.id, SpcAlert.deleted == 0)
                    .order_by(SpcAlert.id.desc())
                )
            ).all()
        )
        stats = SpcService._compute_stats(plan, subgroups, all_reading_vals)
        k = len(subgroups)

        cp = cpk = pp = ppk = None
        if k < plan.min_subgroups_for_capability:
            cap_status = 'INSUFFICIENT_SAMPLES'
            msg = f'统计样本不足（当前 {k} 组 / 至少需 {plan.min_subgroups_for_capability} 组），不生成虚假 Cp/Cpk'
        elif plan.usl is None or plan.lsl is None:
            cap_status = 'NO_SPEC_LIMITS'
            msg = '未同时配置 USL 与 LSL 规格限，仅计算统计控制限'
        elif stats['sigma_within'] is None or stats['sigma_within'] <= Decimal('0'):
            cap_status = 'ZERO_VARIATION'
            msg = '组内标准差为 0，无法计算过程能力指数'
        else:
            cap_status = 'SUFFICIENT'
            msg = '样本充足，已完成 Shewhart 控制限与过程能力指数测算'
            usl = Decimal(str(plan.usl))
            lsl = Decimal(str(plan.lsl))
            xbb = Decimal(str(stats['x_double_bar']))
            sw = Decimal(str(stats['sigma_within']))
            cp = _q4((usl - lsl) / (Decimal('6') * sw))
            cpk = _q4(min((usl - xbb) / (Decimal('3') * sw), (xbb - lsl) / (Decimal('3') * sw)))
            so = stats['sigma_overall']
            if so is not None and Decimal(str(so)) > Decimal('0'):
                so_d = Decimal(str(so))
                pp = _q4((usl - lsl) / (Decimal('6') * so_d))
                ppk = _q4(min((usl - xbb) / (Decimal('3') * so_d), (xbb - lsl) / (Decimal('3') * so_d)))

        sg_details: list[SpcSubgroupDetail] = []
        for s in subgroups:
            sd = SpcSubgroupDetail.model_validate(s)
            sd.readings = [SpcSampleReadingDetail.model_validate(r) for r in readings_by_sg.get(s.id, [])]
            sg_details.append(sd)

        return SpcAnalysisReport(
            plan=SpcControlPlanDetail.model_validate(plan),
            subgroup_count=k,
            total_sample_count=len(all_reading_vals),
            capability_status=cap_status,
            message=msg,
            x_double_bar=stats['x_double_bar'],
            r_bar=stats['r_bar'],
            ucl_x=stats['ucl_x'] if (plan.limits_locked or k >= plan.min_subgroups_for_capability) else None,
            cl_x=stats['cl_x'] if (plan.limits_locked or k >= plan.min_subgroups_for_capability) else None,
            lcl_x=stats['lcl_x'] if (plan.limits_locked or k >= plan.min_subgroups_for_capability) else None,
            ucl_r=stats['ucl_r'] if (plan.limits_locked or k >= plan.min_subgroups_for_capability) else None,
            cl_r=stats['cl_r'] if (plan.limits_locked or k >= plan.min_subgroups_for_capability) else None,
            lcl_r=stats['lcl_r'] if (plan.limits_locked or k >= plan.min_subgroups_for_capability) else None,
            sigma_within=stats['sigma_within'] if k >= plan.min_subgroups_for_capability else None,
            sigma_overall=stats['sigma_overall'] if k >= plan.min_subgroups_for_capability else None,
            cp=cp,
            cpk=cpk,
            pp=pp,
            ppk=ppk,
            out_of_control_count=sum(1 for s in subgroups if s.ooc_status == 'OUT_OF_CONTROL'),
            spec_violation_count=sum(1 for s in subgroups if s.spec_violation),
            subgroups=sg_details,
            alerts=[SpcAlertDetail.model_validate(a) for a in alerts],
        )

    @staticmethod
    async def list_alerts(db: AsyncSession, status: str | None = None) -> list[SpcAlertDetail]:
        stmt = select(SpcAlert).where(SpcAlert.deleted == 0)
        if status:
            stmt = stmt.where(SpcAlert.status == status)
        rows = (await db.scalars(stmt.order_by(SpcAlert.id.desc()))).all()
        return [SpcAlertDetail.model_validate(r) for r in rows]

    @staticmethod
    async def resolve_alert(db: AsyncSession, alert_id: int, obj: ResolveSpcAlertInput) -> SpcAlertDetail:
        alert = await db.scalar(
            select(SpcAlert).where(SpcAlert.id == alert_id, SpcAlert.deleted == 0).with_for_update()
        )
        if not alert:
            raise errors.NotFoundError(msg='SPC_ALERT_NOT_FOUND')
        if alert.status == 'RESOLVED':
            return SpcAlertDetail.model_validate(alert)
        alert.status = 'RESOLVED'
        alert.disposition_notes = obj.disposition_notes.strip()
        alert.ncr_id = obj.ncr_id
        alert.resolved_by = SpcService._operator_id()
        alert.resolved_at = timezone.now()
        await db.flush()
        return SpcAlertDetail.model_validate(alert)


spc_service = SpcService()
