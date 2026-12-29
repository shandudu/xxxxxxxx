"""Validate ERP+MOM kernel (erp_kernel) against real MySQL inside a rolled-back transaction."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

from backend.database.db import async_db_session
from backend.plugin.erp_kernel.schema.erp_kernel import (
    BootstrapDiscreteDemoRequest,
    ClearBacklogRequest,
    PostMovementRequest,
    RecoverOffcutRequest,
    ReportBackflushRequest,
    SettleWorkOrderRequest,
)
from backend.plugin.erp_kernel.enums import InvoiceDirection, PartyType, PaymentDirection
from backend.plugin.erp_kernel.schema.reconciliation import (
    CreateInvoiceLineInput,
    CreateInvoiceRequest,
    GenerateStatementRequest,
    RecordPaymentAllocationInput,
    RecordPaymentRequest,
)
from backend.plugin.erp_kernel.service import erp_kernel_service as svc, kernel_recon_service as recon_svc


class _RollbackValidation(Exception):
    pass


async def main() -> None:
    today = date.today()
    async with async_db_session() as db:
        try:
            async with db.begin():
                boot = await svc.bootstrap_discrete_demo(
                    db,
                    BootstrapDiscreteDemoRequest(
                        company_code='RB-COMP',
                        plant_code='RB-PLANT',
                        seed_initial_stock=True,
                    ),
                )
                org_id = boot.org.id
                locs = {l.code: l for l in await svc.list_locations(db, org_id)}
                wip_loc = await svc.ensure_wip_location(db, org_id, 'WO-RB-001')

                await svc.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=org_id,
                        business_date=today,
                        movement_type_code='311',
                        material_code='CMP-SEAL-RING',
                        material_name='密封圈',
                        valuation_class='RAW',
                        from_location_id=locs['WH-RAW'].id,
                        to_location_id=locs['LS-STAMP-01'].id,
                        quantity=Decimal('200'),
                        idempotency_key='RB-311-RING-001',
                    ),
                )
                await svc.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=org_id,
                        business_date=today,
                        movement_type_code='311',
                        material_code='PKG-TRAY',
                        material_name='吸塑盘(包材)',
                        valuation_class='RAW',
                        from_location_id=locs['WH-RAW'].id,
                        to_location_id=locs['LS-STAMP-01'].id,
                        quantity=Decimal('100'),
                        idempotency_key='RB-311-TRAY-001',
                    ),
                )
                await svc.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=org_id,
                        business_date=today,
                        movement_type_code='261',
                        material_code='RM-ALU-COIL',
                        material_name='铝卷主材(kg)',
                        valuation_class='RAW',
                        from_location_id=locs['WH-RAW'].id,
                        to_location_id=wip_loc.id,
                        quantity=Decimal('21'),
                        lot_no='LOT-ALU-2026A',
                        work_order_no='WO-RB-001',
                        idempotency_key='RB-261-ALU-001',
                    ),
                )
                res = await svc.report_and_backflush(
                    db,
                    ReportBackflushRequest(
                        org_id=org_id,
                        business_date=today,
                        report_no='RPT-RB-001',
                        work_order_no='WO-RB-001',
                        product_code='FG-TOPCOVER',
                        product_name='电池顶盖',
                        good_qty=Decimal('100'),
                        scrap_qty=Decimal('2'),
                        idempotency_key='RB-BF-001',
                    ),
                )
                ring_log = next(l for l in res.logs if l.component_code == 'CMP-SEAL-RING')
                await svc.post_movement(
                    db,
                    PostMovementRequest(
                        org_id=org_id,
                        business_date=today,
                        movement_type_code='311',
                        material_code='CMP-SEAL-RING',
                        material_name='密封圈',
                        valuation_class='RAW',
                        from_location_id=locs['WH-RAW'].id,
                        to_location_id=locs['LS-STAMP-01'].id,
                        quantity=Decimal('50'),
                        idempotency_key='RB-311-RING-002',
                    ),
                )
                await svc.clear_backflush_backlog(
                    db,
                    ring_log.id,
                    ClearBacklogRequest(business_date=today, idempotency_key='RB-CLR-001'),
                )
                await svc.recover_offcut(
                    db,
                    RecoverOffcutRequest(
                        org_id=org_id,
                        business_date=today,
                        work_order_no='WO-RB-001',
                        material_code='RM-ALU-COIL',
                        material_name='铝材冲压边角料(kg)',
                        offcut_location_id=locs['WH-OFFCUT'].id,
                        quantity=Decimal('3'),
                        unit_cost=Decimal('12'),
                        lot_no='LOT-ALU-2026A',
                        idempotency_key='RB-531-001',
                    ),
                )
                wip_items = (await svc.list_wip_summary(db, org_id))[0].items
                for idx, item in enumerate(wip_items):
                    await svc.consume_wip_for_completion(
                        db,
                        PostMovementRequest(
                            org_id=org_id,
                            business_date=today,
                            movement_type_code='109',
                            material_code=item.material_code,
                            material_name=item.material_name,
                            valuation_class='RAW',
                            from_location_id=wip_loc.id,
                            to_location_id=locs['VIRT-TRANSFORM'].id,
                            quantity=item.quantity,
                            lot_no=item.lot_no,
                            work_order_no='WO-RB-001',
                            idempotency_key=f'RB-109-{idx}',
                        ),
                    )
                settled = await svc.settle_work_order(
                    db,
                    SettleWorkOrderRequest(
                        org_id=org_id,
                        business_date=today,
                        work_order_no='WO-RB-001',
                        product_code='FG-TOPCOVER',
                        planned_qty=Decimal('100'),
                        good_qty=Decimal('100'),
                        scrap_qty=Decimal('2'),
                        labor_overhead_cost=Decimal('350'),
                        idempotency_key='RB-STL-001',
                    ),
                )
                # Phase 2 P2P reconciliation on real MySQL
                interim = await recon_svc.stock_interim_report(db, org_id)
                first_rcv = interim.items[0]
                stmt = await recon_svc.generate_statement(
                    db,
                    GenerateStatementRequest(
                        org_id=org_id,
                        party_type=PartyType.SUPPLIER,
                        party_code='RB-SUP',
                        party_name='回滚测试供应商',
                        period_start=date(today.year, today.month, 1),
                        period_end=today,
                        ledger_ids=[first_rcv.ledger_id],
                    ),
                )
                await recon_svc.confirm_statement(db, stmt.id)
                inv = await recon_svc.create_invoice(
                    db,
                    CreateInvoiceRequest(
                        org_id=org_id,
                        direction=InvoiceDirection.AP,
                        party_code='RB-SUP',
                        party_name='回滚测试供应商',
                        invoice_date=today,
                        due_date=today,
                        tax_rate=Decimal('0.13'),
                        statement_id=stmt.id,
                        lines=[
                            CreateInvoiceLineInput(
                                material_code=first_rcv.material_code,
                                material_name=first_rcv.material_name,
                                quantity=first_rcv.open_qty,
                                invoice_unit_price=first_rcv.unit_cost + Decimal('1'),
                                source_ledger_id=first_rcv.ledger_id,
                            )
                        ],
                        idempotency_key='RB-INV-AP-001',
                    ),
                )
                pay = await recon_svc.record_payment(
                    db,
                    RecordPaymentRequest(
                        org_id=org_id,
                        direction=PaymentDirection.AP_PAYMENT,
                        party_code='RB-SUP',
                        party_name='回滚测试供应商',
                        payment_date=today,
                        amount=inv.gross_amount,
                        allocations=[
                            RecordPaymentAllocationInput(invoice_id=inv.id, allocated_amount=inv.gross_amount)
                        ],
                        idempotency_key='RB-PAY-001',
                    ),
                )
                assert pay.status == 'ALLOCATED'
                tb = await svc.trial_balance(db, org_id, boot.period.id)
                assert tb.balanced and tb.difference == Decimal('0')
                assert settled.wip_remaining_qty == Decimal('0')
                # Phase 4: Financial statements, WO variance, 5-point close check & 4103 carry-forward
                inc = await svc.income_statement(db, org_id, boot.period.id)
                bs_before = await svc.balance_sheet(db, org_id, boot.period.id)
                assert bs_before.balanced and bs_before.difference == Decimal('0')
                assert bs_before.unclosed_net_profit == inc.net_profit
                wov = await svc.work_order_variance_report(db, org_id, boot.period.id)
                assert wov.settled_count == 1
                chk = await svc.period_close_check(db, boot.period.id)
                assert chk.can_close and chk.blocking_count == 0 and len(chk.items) == 5
                closed = await svc.close_period(db, boot.period.id, carry_forward_pnl=True)
                assert closed.status == 'CLOSED'
                bs_after = await svc.balance_sheet(db, org_id, boot.period.id)
                assert bs_after.balanced and bs_after.difference == Decimal('0')
                assert bs_after.unclosed_net_profit == Decimal('0')
                assert bs_after.posted_equity == inc.net_profit
                print(
                    f'ERP_KERNEL_MYSQL_OK wo={settled.work_order_no} '
                    f'offcut_credit={settled.offcut_credit_amount} '
                    f'usage_variance={settled.usage_variance} '
                    f'inv_pvar={inv.price_variance_amount} '
                    f'net_profit={inc.net_profit} bs_balanced={bs_after.balanced} '
                    f'balanced={tb.balanced}'
                )
                raise _RollbackValidation
        except _RollbackValidation:
            print('ERP_KERNEL_MYSQL_ROLLBACK_OK')


if __name__ == '__main__':
    asyncio.run(main())
