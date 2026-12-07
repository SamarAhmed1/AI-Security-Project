"""Require explicit seller permission before including a listing in bundles."""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def sqlite_audit(include):
    # PostgreSQL hashes entire rows already. SQLite's original guards enumerate
    # fields, so extend those guards without rewriting the old migration.
    if op.get_bind().dialect.name != 'sqlite':
        return
    for action in ('insert', 'update', 'delete'):
        name = f'audit_seller_rules_{action}'
        ddl = op.get_bind().execute(sa.text("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=:name"), {'name': name}).scalar_one()
        for alias in ('OLD', 'NEW'):
            field = f"'free_shipping',{alias}.free_shipping"
            extended = field + f",'allow_bundles',{alias}.allow_bundles"
            ddl = ddl.replace(field, extended) if include else ddl.replace(extended, field)
        op.execute(f'DROP TRIGGER {name}')
        op.execute(ddl)


def upgrade():
    op.add_column('seller_rules', sa.Column('allow_bundles', sa.Boolean(), server_default=sa.false(), nullable=False))
    sqlite_audit(True)


def downgrade():
    sqlite_audit(False)
    op.drop_column('seller_rules', 'allow_bundles')
