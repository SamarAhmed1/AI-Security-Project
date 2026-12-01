"""Track session lifetime/step-up and deliver private security change notices."""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    # Old sessions have no reliable creation/idle/fresh-MFA timestamps. Require
    # a new login; passwords, MFA factors and all marketplace records stay intact.
    op.execute(sa.text('DELETE FROM auth_sessions'))
    recreate = 'always' if op.get_bind().dialect.name == 'sqlite' else 'auto'
    with op.batch_alter_table('auth_sessions', recreate=recreate) as batch:
        for column in ('created_at', 'last_seen_at', 'rotated_at'):
            batch.add_column(sa.Column(column, sa.DateTime(timezone=True), nullable=False,
                                       server_default=sa.func.current_timestamp()))
        batch.add_column(sa.Column('step_up_at', sa.DateTime(timezone=True), nullable=True))
    op.execute(sa.text('DELETE FROM login_throttles'))
    with op.batch_alter_table('login_throttles', recreate=recreate) as batch:
        batch.add_column(sa.Column('window_started_at', sa.DateTime(timezone=True), nullable=False,
                                   server_default=sa.func.current_timestamp()))
    op.create_table('security_notices',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('message', sa.String(250), nullable=False),
        sa.Column('listing_id', sa.Integer(), sa.ForeignKey('listings.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.current_timestamp()),
    )
    op.create_index('ix_security_notices_user_id', 'security_notices', ['user_id'])


def downgrade():
    op.drop_index('ix_security_notices_user_id', table_name='security_notices')
    op.drop_table('security_notices')
    with op.batch_alter_table('login_throttles') as batch:
        batch.drop_column('window_started_at')
    op.execute(sa.text('DELETE FROM auth_sessions'))
    with op.batch_alter_table('auth_sessions') as batch:
        for column in ('step_up_at', 'rotated_at', 'last_seen_at', 'created_at'):
            batch.drop_column(column)
