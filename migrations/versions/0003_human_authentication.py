"""Add human credentials, revocable sessions and authentication throttles."""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('username', sa.String(100), nullable=True))
        batch.add_column(sa.Column('password_hash', sa.Text(), nullable=True))
        batch.add_column(sa.Column('totp_secret', sa.Text(), nullable=True))
        batch.add_column(sa.Column('totp_last_counter', sa.Integer(), nullable=True))
        batch.create_unique_constraint('uq_users_username', ['username'])
    op.create_table('auth_sessions',
        sa.Column('token_hash', sa.String(64), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('csrf_token', sa.String(64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('mfa_verified', sa.Boolean(), nullable=False),
        sa.Column('pending_totp_secret', sa.Text(), nullable=True),
        sa.Column('mfa_failures', sa.Integer(), nullable=False),
    )
    op.create_index('ix_auth_sessions_user_id', 'auth_sessions', ['user_id'])
    op.create_table('login_throttles',
        sa.Column('key', sa.String(64), primary_key=True),
        sa.Column('failures', sa.Integer(), nullable=False),
        sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_table('login_throttles')
    op.drop_index('ix_auth_sessions_user_id', table_name='auth_sessions')
    op.drop_table('auth_sessions')
    with op.batch_alter_table('users') as batch:
        batch.drop_constraint('uq_users_username', type_='unique')
        for column in ('totp_last_counter', 'totp_secret', 'password_hash', 'username'):
            batch.drop_column(column)
