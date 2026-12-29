"""Add subcontracting order, material requirement, issue, receipt, and return/scrap tables."""

import sqlalchemy as sa
from alembic import op

revision = 'b8s3u5b7c9n1'
down_revision = 'a7e9s2o4p6f8'
branch_labels = None
depends_on = None


def _audit_columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column('created_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('deleted_time', sa.DateTime(timezone=True), nullable=True),
    )


def _has_table(name: str) -> bool:
    if op.get_context().as_sql:
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table('erp_subcontract_order'):
        op.create_table(
            'erp_subcontract_order',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('order_no', sa.String(100), nullable=False),
            sa.Column('supplier_id', sa.BigInteger(), nullable=False),
            sa.Column('supplier_code_snapshot', sa.String(80), nullable=False),
            sa.Column('supplier_name_snapshot', sa.String(200), nullable=False),
            sa.Column('product_material_id', sa.BigInteger(), nullable=False),
            sa.Column('product_code_snapshot', sa.String(80), nullable=False),
            sa.Column('product_name_snapshot', sa.String(200), nullable=False),
            sa.Column('unit_id', sa.BigInteger(), nullable=False),
            sa.Column('process_name', sa.String(150), nullable=False),
            sa.Column('planned_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('received_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('scrap_output_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('processing_unit_fee', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('total_processing_fee', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('currency', sa.String(10), nullable=False, server_default='CNY'),
            sa.Column('status', sa.String(30), nullable=False, server_default='DRAFT'),
            sa.Column('requested_delivery_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['supplier_id'], ['erp_supplier.id'], name='fk_subcontract_supplier'),
            sa.ForeignKeyConstraint(['product_material_id'], ['mes_material.id'], name='fk_subcontract_product'),
            sa.ForeignKeyConstraint(['unit_id'], ['mes_unit.id'], name='fk_subcontract_unit'),
            sa.UniqueConstraint('order_no', 'deleted', name='uk_erp_subcontract_order_no'),
            comment='ERP subcontracting orders',
        )
        op.create_index('idx_erp_subcontract_supplier_status', 'erp_subcontract_order', ['supplier_id', 'status'])

    if not _has_table('erp_subcontract_material_req'):
        op.create_table(
            'erp_subcontract_material_req',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('subcontract_order_id', sa.BigInteger(), nullable=False),
            sa.Column('line_no', sa.Integer(), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('unit_id', sa.BigInteger(), nullable=False),
            sa.Column('material_code_snapshot', sa.String(80), nullable=False),
            sa.Column('material_name_snapshot', sa.String(200), nullable=False),
            sa.Column('required_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('issued_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('consumed_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('returned_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('scrap_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_req_order'
            ),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_subcontract_req_material'),
            sa.ForeignKeyConstraint(['unit_id'], ['mes_unit.id'], name='fk_subcontract_req_unit'),
            sa.UniqueConstraint('subcontract_order_id', 'line_no', 'deleted', name='uk_erp_subcontract_req_line'),
            comment='ERP subcontracting material requirements and vendor balances',
        )

    if not _has_table('erp_subcontract_issue'):
        op.create_table(
            'erp_subcontract_issue',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('issue_no', sa.String(100), nullable=False),
            sa.Column('subcontract_order_id', sa.BigInteger(), nullable=False),
            sa.Column('req_id', sa.BigInteger(), nullable=False),
            sa.Column('material_id', sa.BigInteger(), nullable=False),
            sa.Column('warehouse_id', sa.BigInteger(), nullable=False),
            sa.Column('location_id', sa.BigInteger(), nullable=False),
            sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('stock_transaction_id', sa.BigInteger(), nullable=False),
            sa.Column('lot_id', sa.BigInteger(), nullable=True),
            sa.Column('lot_no_snapshot', sa.String(100), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('operator_id', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_issue_order'
            ),
            sa.ForeignKeyConstraint(['req_id'], ['erp_subcontract_material_req.id'], name='fk_subcontract_issue_req'),
            sa.ForeignKeyConstraint(['material_id'], ['mes_material.id'], name='fk_subcontract_issue_material'),
            sa.ForeignKeyConstraint(['warehouse_id'], ['mes_warehouse.id'], name='fk_subcontract_issue_warehouse'),
            sa.ForeignKeyConstraint(['location_id'], ['mes_location.id'], name='fk_subcontract_issue_location'),
            sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_subcontract_issue_lot'),
            sa.ForeignKeyConstraint(
                ['stock_transaction_id'], ['mes_stock_transaction.id'], name='fk_subcontract_issue_tx'
            ),
            sa.UniqueConstraint('issue_no', 'deleted', name='uk_erp_subcontract_issue_no'),
            comment='ERP subcontracting material issues',
        )

    if not _has_table('erp_subcontract_receipt'):
        op.create_table(
            'erp_subcontract_receipt',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('receipt_no', sa.String(100), nullable=False),
            sa.Column('subcontract_order_id', sa.BigInteger(), nullable=False),
            sa.Column('warehouse_id', sa.BigInteger(), nullable=False),
            sa.Column('location_id', sa.BigInteger(), nullable=False),
            sa.Column('good_quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('stock_transaction_id', sa.BigInteger(), nullable=False),
            sa.Column('scrap_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('processing_fee_amount', sa.Numeric(18, 6), nullable=False, server_default='0'),
            sa.Column('lot_id', sa.BigInteger(), nullable=True),
            sa.Column('lot_no_snapshot', sa.String(100), nullable=True),
            sa.Column('remark', sa.Text(), nullable=True),
            sa.Column('operator_id', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_receipt_order'
            ),
            sa.ForeignKeyConstraint(['warehouse_id'], ['mes_warehouse.id'], name='fk_subcontract_receipt_warehouse'),
            sa.ForeignKeyConstraint(['location_id'], ['mes_location.id'], name='fk_subcontract_receipt_location'),
            sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_subcontract_receipt_lot'),
            sa.ForeignKeyConstraint(
                ['stock_transaction_id'], ['mes_stock_transaction.id'], name='fk_subcontract_receipt_tx'
            ),
            sa.UniqueConstraint('receipt_no', 'deleted', name='uk_erp_subcontract_receipt_no'),
            comment='ERP subcontracting receipts',
        )

    if not _has_table('erp_subcontract_return_scrap'):
        op.create_table(
            'erp_subcontract_return_scrap',
            sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column('doc_no', sa.String(100), nullable=False),
            sa.Column('subcontract_order_id', sa.BigInteger(), nullable=False),
            sa.Column('req_id', sa.BigInteger(), nullable=False),
            sa.Column('action_type', sa.String(20), nullable=False),
            sa.Column('quantity', sa.Numeric(18, 6), nullable=False),
            sa.Column('reason', sa.Text(), nullable=True),
            sa.Column('warehouse_id', sa.BigInteger(), nullable=True),
            sa.Column('location_id', sa.BigInteger(), nullable=True),
            sa.Column('lot_id', sa.BigInteger(), nullable=True),
            sa.Column('lot_no_snapshot', sa.String(100), nullable=True),
            sa.Column('stock_transaction_id', sa.BigInteger(), nullable=True),
            sa.Column('operator_id', sa.BigInteger(), nullable=True),
            *_audit_columns(),
            sa.ForeignKeyConstraint(
                ['subcontract_order_id'], ['erp_subcontract_order.id'], name='fk_subcontract_rs_order'
            ),
            sa.ForeignKeyConstraint(['req_id'], ['erp_subcontract_material_req.id'], name='fk_subcontract_rs_req'),
            sa.ForeignKeyConstraint(['warehouse_id'], ['mes_warehouse.id'], name='fk_subcontract_rs_warehouse'),
            sa.ForeignKeyConstraint(['location_id'], ['mes_location.id'], name='fk_subcontract_rs_location'),
            sa.ForeignKeyConstraint(['lot_id'], ['mes_material_lot.id'], name='fk_subcontract_rs_lot'),
            sa.ForeignKeyConstraint(['stock_transaction_id'], ['mes_stock_transaction.id'], name='fk_subcontract_rs_tx'),
            sa.UniqueConstraint('doc_no', 'deleted', name='uk_erp_subcontract_ret_scrap_no'),
            comment='ERP subcontracting returns and scrap write-offs',
        )


def downgrade() -> None:
    for name in (
        'erp_subcontract_return_scrap',
        'erp_subcontract_receipt',
        'erp_subcontract_issue',
        'erp_subcontract_material_req',
        'erp_subcontract_order',
    ):
        if op.get_context().as_sql or _has_table(name):
            op.drop_table(name)
