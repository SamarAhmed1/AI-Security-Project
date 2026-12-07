"""Track the listing revision relevant to screened photo facts."""
import sqlalchemy as sa
from alembic import op

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade():
    # NULL uses the current listing version, preserving the existing validity
    # of all photo receipts without guessing what pre-migration edits changed.
    op.add_column('listings', sa.Column('photo_context_version', sa.Integer(), nullable=True))


def downgrade():
    op.drop_column('listings', 'photo_context_version')
