"""Harness bridge: per-negotiation agent history (buyer turns and tool receipts)."""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('agent_history_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('negotiation_id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.String(length=36), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['negotiation_id'], ['negotiations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('agent_history_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_agent_history_events_negotiation_id'), ['negotiation_id'], unique=False)


def downgrade():
    with op.batch_alter_table('agent_history_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_history_events_negotiation_id'))
    op.drop_table('agent_history_events')
