"""Agent runs: freeze the offer-verdict count served to the agent (buyer-price decision)."""
from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('served_verdicts', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.drop_column('served_verdicts')