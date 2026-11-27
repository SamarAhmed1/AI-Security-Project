"""Add UTC creation timestamps without deleting existing marketplace records."""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

TABLES = ('listings', 'negotiations', 'messages', 'offers', 'deals')


def upgrade():
    for table in TABLES:
        # SQLite cannot ADD a nonconstant CURRENT_TIMESTAMP default to populated
        # tables. Batch mode copies existing rows into the revised table.
        recreate = 'always' if op.get_bind().dialect.name == 'sqlite' else 'auto'
        with op.batch_alter_table(table, recreate=recreate) as batch:
            batch.add_column(sa.Column('created_at', sa.DateTime(timezone=True),
                                       nullable=False, server_default=sa.func.current_timestamp()))


def downgrade():
    for table in reversed(TABLES):
        with op.batch_alter_table(table) as batch:
            batch.drop_column('created_at')
