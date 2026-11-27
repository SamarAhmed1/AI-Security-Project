"""Phase 1 schema; safely adopt an unchanged pre-migration database."""
from alembic import op
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
import sqlalchemy as sa

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def baseline_metadata():
    metadata = sa.MetaData()
    sa.Table('events', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('kind', sa.String(length=80), primary_key=False, nullable=False),
        sa.Column('details', sa.JSON(), primary_key=False, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), primary_key=False, nullable=False),
    )
    sa.Table('settings', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('agent_paused', sa.Boolean(), primary_key=False, nullable=False),
    )
    sa.Table('users', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('name', sa.String(length=100), primary_key=False, nullable=False),
        sa.Column('role', sa.String(length=30), primary_key=False, nullable=False),
    )
    sa.Table('listings', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('seller_id', sa.Integer(), sa.ForeignKey('users.id'), primary_key=False, nullable=False),
        sa.Column('title', sa.String(length=150), primary_key=False, nullable=False),
        sa.Column('description', sa.Text(), primary_key=False, nullable=False),
        sa.Column('price_cents', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('stock', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('status', sa.String(length=30), primary_key=False, nullable=False),
    )
    sa.Table('negotiations', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('buyer_id', sa.Integer(), sa.ForeignKey('users.id'), primary_key=False, nullable=False),
        sa.Column('seller_id', sa.Integer(), sa.ForeignKey('users.id'), primary_key=False, nullable=False),
        sa.Column('listing_id', sa.Integer(), sa.ForeignKey('listings.id'), primary_key=False, nullable=False),
        sa.Column('state', sa.String(length=30), primary_key=False, nullable=False),
    )
    sa.Table('seller_rules', metadata,
        sa.Column('listing_id', sa.Integer(), sa.ForeignKey('listings.id'), primary_key=True, nullable=False),
        sa.Column('reserve_cents', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('max_discount_percent', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('free_shipping', sa.Boolean(), primary_key=False, nullable=False),
        sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    )
    sa.Table('messages', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('negotiation_id', sa.Integer(), sa.ForeignKey('negotiations.id'), primary_key=False, nullable=False),
        sa.Column('author', sa.String(length=30), primary_key=False, nullable=False),
        sa.Column('content', sa.Text(), primary_key=False, nullable=False),
    )
    sa.Table('offers', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('negotiation_id', sa.Integer(), sa.ForeignKey('negotiations.id'), primary_key=False, nullable=False),
        sa.Column('listing_ids', sa.JSON(), primary_key=False, nullable=False),
        sa.Column('price_cents', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('shipping', sa.String(length=30), primary_key=False, nullable=False),
        sa.Column('status', sa.String(length=30), primary_key=False, nullable=False),
        sa.Column('listing_versions', sa.JSON(), primary_key=False, nullable=False),
    )
    sa.Table('deals', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('offer_id', sa.Integer(), sa.ForeignKey('offers.id'), primary_key=False, nullable=False, unique=True),
        sa.Column('price_cents', sa.Integer(), primary_key=False, nullable=False),
        sa.Column('status', sa.String(length=30), primary_key=False, nullable=False),
        sa.Column('payment_status', sa.String(length=30), primary_key=False, nullable=False),
    )
    sa.Table('holds', metadata,
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('offer_id', sa.Integer(), sa.ForeignKey('offers.id'), primary_key=False, nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), primary_key=False, nullable=False),
    )
    return metadata


def upgrade():
    bind = op.get_bind()
    metadata = baseline_metadata()
    names = set(metadata.tables)
    existing = set(sa.inspect(bind).get_table_names())
    if names & existing:
        if not names.issubset(existing):
            raise RuntimeError('Incomplete unversioned schema; restore the Phase 1 schema before migrating.')
        migration_context = MigrationContext.configure(bind, opts={
            'compare_type': True, 'compare_server_default': True,
            'include_object': lambda obj, name, type_, reflected, compare_to: type_ != 'table' or name in names,
        })
        differences = compare_metadata(migration_context, metadata)
        if differences:
            raise RuntimeError('Unversioned schema differs from Phase 1; refusing automatic adoption: ' + repr(differences))
    else:
        metadata.create_all(bind)


def downgrade():
    baseline_metadata().drop_all(op.get_bind())
