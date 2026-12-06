"""Seller listing image uploads (E-02): stored bytes plus screened facts for the agent."""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('seller_images',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('listing_id', sa.Integer(), nullable=False),
    sa.Column('listing_version', sa.Integer(), nullable=False),
    sa.Column('seller_id', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('mime', sa.String(length=20), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('data', sa.LargeBinary(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('flags', sa.JSON(), nullable=False),
    sa.Column('facts', sa.JSON(), nullable=True),
    sa.Column('facts_hash', sa.String(length=64), nullable=True),
    sa.Column('vision_model', sa.String(length=120), nullable=True),
    sa.Column('extractor', sa.String(length=120), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['seller_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['listing_id'], ['listings.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('seller_images', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_seller_images_seller_id'), ['seller_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_seller_images_listing_id'), ['listing_id'], unique=False)


def downgrade():
    with op.batch_alter_table('seller_images', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_seller_images_listing_id'))
        batch_op.drop_index(batch_op.f('ix_seller_images_seller_id'))
    op.drop_table('seller_images')
