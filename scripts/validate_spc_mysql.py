"""Validate IPQC control plan, honest insufficient-sample gate, Xbar-R Cp/Cpk, and OOC Andon alert on MySQL 8 (rolled back)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import uuid4

from backend.database.db import async_db_session
from backend.plugin.material.model import Material, MaterialCategory, UnitOfMeasure
from backend.plugin.quality.schema.spc import (
    CreateSpcControlPlanInput,
    RecordSpcSubgroupInput,
    ResolveSpcAlertInput,
)
from backend.plugin.quality.service.spc_service import spc_service


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    suf = uuid4().hex[:6].upper()
    async with async_db_session() as db:
        try:
            async with db.begin():
                unit = UnitOfMeasure(unit_code=f'Q{suf}', unit_name='件')
                cat = MaterialCategory(category_code=f'QC{suf}', category_name='结构件')
                db.add_all([unit, cat])
                await db.flush()
                mat = Material(
                    material_code=f'SPC-{suf}',
                    material_name='壳体平面度件',
                    material_type='FINISHED_PRODUCT',
                    category_id=cat.id,
                    base_unit_id=unit.id,
                    purchasable=False,
                    producible=True,
                    sellable=True,
                )
                db.add(mat)
                await db.flush()

                plan = await spc_service.create_plan(
                    db,
                    CreateSpcControlPlanInput(
                        plan_name=f'MySQL SPC 验收 {suf}',
                        material_id=mat.id,
                        characteristic_name='厚度',
                        unit='mm',
                        chart_type='XBAR_R',
                        subgroup_size=5,
                        min_subgroups_for_capability=5,
                        usl=Decimal('10.20'),
                        lsl=Decimal('9.80'),
                        target_value=Decimal('10.00'),
                        auto_trigger_andon=True,
                    ),
                )
                for _ in range(3):
                    await spc_service.record_subgroup(
                        db,
                        plan.id,
                        RecordSpcSubgroupInput(
                            readings=[Decimal('10.01'), Decimal('10.00'), Decimal('9.99'), Decimal('10.02'), Decimal('9.98')]
                        ),
                    )
                early = await spc_service.analyze_plan(db, plan.id)
                assert early.capability_status == 'INSUFFICIENT_SAMPLES' and early.cpk is None

                for _ in range(2):
                    await spc_service.record_subgroup(
                        db,
                        plan.id,
                        RecordSpcSubgroupInput(
                            readings=[Decimal('10.00'), Decimal('10.01'), Decimal('9.99'), Decimal('10.00'), Decimal('10.00')]
                        ),
                    )
                await spc_service.lock_control_limits(db, plan.id)
                good = await spc_service.analyze_plan(db, plan.id)
                assert good.capability_status == 'SUFFICIENT' and good.cpk is not None

                ooc = await spc_service.record_subgroup(
                    db,
                    plan.id,
                    RecordSpcSubgroupInput(
                        readings=[Decimal('10.25'), Decimal('10.24'), Decimal('10.22'), Decimal('10.23'), Decimal('10.26')]
                    ),
                )
                assert ooc.ooc_status == 'OUT_OF_CONTROL'
                after = await spc_service.analyze_plan(db, plan.id)
                assert len(after.alerts) == 1 and after.alerts[0].andon_event_id is not None
                await spc_service.resolve_alert(
                    db, after.alerts[0].id, ResolveSpcAlertInput(disposition_notes='MySQL 验收处置关闭')
                )
                print(
                    f'SPC_MYSQL_OK plan={plan.plan_code} cpk={good.cpk} '
                    f'ooc_rules={ooc.violated_rules} andon_id={after.alerts[0].andon_event_id}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('SPC_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
