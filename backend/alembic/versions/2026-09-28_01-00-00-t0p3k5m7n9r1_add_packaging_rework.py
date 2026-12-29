"""Add auditable packaging rework; preserve existing inspection records."""
import sqlalchemy as sa
from alembic import op

revision = 't0p3k5m7n9r1'
down_revision = 's9n2i4j6k8l0'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table('mes_packaging_rework'):
        # The project's CLI may create ORM tables before invoking Alembic.
        columns = {column['name'] for column in inspector.get_columns('mes_packaging_rework')}
        unique = {tuple(item['column_names']) for item in inspector.get_unique_constraints('mes_packaging_rework')}
        fks = {tuple(item['constrained_columns']): (item['referred_table'], tuple(item['referred_columns']))
               for item in inspector.get_foreign_keys('mes_packaging_rework')}
        required = {'id', 'hu_id', 'failed_inspection_id', 'reinspection_id', 'idempotency_key', 'reason',
                    'instructions', 'started_by', 'completed_at', 'created_time', 'updated_time', 'deleted', 'deleted_time'}
        if (columns != required or not {('failed_inspection_id',), ('idempotency_key',)} <= unique
            or fks.get(('hu_id',)) != ('mes_packaging_handling_unit', ('id',))
            or fks.get(('failed_inspection_id',)) != ('mes_packaging_inspection', ('id',))
            or fks.get(('reinspection_id',)) != ('mes_packaging_inspection', ('id',))):
            raise RuntimeError('Existing packaging rework schema differs; refusing to mark migration complete')
        return
    op.create_table(
        'mes_packaging_rework',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('hu_id', sa.BigInteger(), nullable=False),
        sa.Column('failed_inspection_id', sa.BigInteger(), nullable=False),
        sa.Column('reinspection_id', sa.BigInteger(), nullable=True),
        sa.Column('idempotency_key', sa.String(180), nullable=False),
        sa.Column('reason', sa.String(500), nullable=False),
        sa.Column('instructions', sa.String(2000), nullable=False),
        sa.Column('started_by', sa.BigInteger(), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('deleted_time', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['hu_id'], ['mes_packaging_handling_unit.id'], name='fk_packaging_rework_hu'),
        sa.ForeignKeyConstraint(['failed_inspection_id'], ['mes_packaging_inspection.id'], name='fk_packaging_rework_failed'),
        sa.ForeignKeyConstraint(['reinspection_id'], ['mes_packaging_inspection.id'], name='fk_packaging_rework_reinspection'),
        sa.UniqueConstraint('failed_inspection_id', name='uk_packaging_rework_failed'),
        sa.UniqueConstraint('idempotency_key', name='uk_packaging_rework_key'),
    )


def downgrade():
    # Refuse to discard business history. Operators must explicitly preserve data first.
    if op.get_bind().scalar(sa.text('SELECT COUNT(*) FROM mes_packaging_rework')):
        raise RuntimeError('Refusing to drop non-empty packaging rework history')
    op.drop_table('mes_packaging_rework')
