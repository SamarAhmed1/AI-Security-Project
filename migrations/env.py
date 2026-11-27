"""Use the configured application engine, or a connection supplied by tests."""
from alembic import context

from app import models  # Register every table in Base.metadata.
from app.database import Base, engine


def run(connection):
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        compare_type=True,
        compare_server_default=True,
        # Teammates may add unrelated tables to a shared database. Autogenerate
        # must only manage the tables owned by this backend.
        include_object=lambda obj, name, type_, reflected, compare_to: (
            type_ != 'table' or name in Base.metadata.tables
        ),
        render_as_batch=connection.dialect.name == 'sqlite',
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError('Use online migrations; adoption of Phase 1 requires schema inspection.')

connection = context.config.attributes.get('connection')
if connection is not None:
    run(connection)
else:
    with engine.begin() as connection:
        run(connection)
