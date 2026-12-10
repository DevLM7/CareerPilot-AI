from alembic import context
from app import automation, integrations, models, security  # noqa: F401
from app.db import Base, engine


def run():
    if context.is_offline_mode():
        context.configure(url=engine.url, target_metadata=Base.metadata, literal_binds=True,
                          dialect_opts={"paramstyle": "named"})
        with context.begin_transaction():
            context.run_migrations()
    else:
        with engine.begin() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata,
                              render_as_batch=engine.dialect.name == "sqlite")
            with context.begin_transaction():
                context.run_migrations()


run()

